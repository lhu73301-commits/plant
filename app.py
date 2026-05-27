import csv
import io
import os
import re
import sqlite3
import hashlib
import json
import uuid
import zipfile
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from flask import Flask, jsonify, render_template, request, abort, redirect, url_for, Response, session, send_file, stream_with_context
from openpyxl import load_workbook, Workbook

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "ubox.db"

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-secret-in-production")


def _session_lifetime_days() -> int:
    try:
        return max(1, int(os.getenv("SESSION_LIFETIME_DAYS", "31")))
    except ValueError:
        return 31


app.permanent_session_lifetime = timedelta(days=_session_lifetime_days())
app.config.setdefault("SESSION_COOKIE_HTTPONLY", True)
app.config.setdefault("SESSION_COOKIE_SAMESITE", "Lax")
if (os.getenv("SESSION_COOKIE_SECURE") or "").strip().lower() in ("1", "true", "yes"):
    app.config["SESSION_COOKIE_SECURE"] = True


def _safe_internal_path(next_val: str | None, fallback: str) -> str:
    """仅允许站内相对路径，避免开放重定向。"""
    if not next_val:
        return fallback
    n = next_val.strip()
    if n.startswith("/") and not n.startswith("//") and "\r" not in n and "\n" not in n:
        return n
    return fallback


ROLE_LEVEL = {"readonly": 1, "editor": 2, "admin": 3}
ENSEMBL_REST = "https://rest.ensembl.org"
ENSEMBL_SPECIES_MAP = {
    "Arabidopsis thaliana": "arabidopsis_thaliana",
    "Oryza sativa": "oryza_sativa",
    "Zea mays": "zea_mays",
    "Triticum aestivum": "triticum_aestivum",
    "Solanum lycopersicum": "solanum_lycopersicum",
    "Glycine max": "glycine_max",
    "Hordeum vulgare": "hordeum_vulgare",
    "Brassica napus": "brassica_napus",
    "Medicago truncatula": "medicago_truncatula",
    "Sorghum bicolor": "sorghum_bicolor",
    "Setaria italica": "setaria_italica",
    "Vitis vinifera": "vitis_vinifera",
    "Populus trichocarpa": "populus_trichocarpa",
    "Nicotiana tabacum": "nicotiana_tabacum",
    "Capsicum annuum": "capsicum_annuum",
}
UNIPROT_UBOX_SPECIES_QUERIES: list[tuple[str, str]] = [
    ("Arabidopsis thaliana", "(organism_id:3702) AND ubox"),
    ("Oryza sativa", "(organism_id:4530) AND ubox"),
    ("Zea mays", "(organism_id:4577) AND ubox"),
    ("Triticum aestivum", "(organism_id:4565) AND ubox"),
    ("Solanum lycopersicum", "(organism_id:4081) AND ubox"),
    ("Glycine max", '(organism_name:"Glycine max") AND ubox'),
    ("Hordeum vulgare", '(organism_name:"Hordeum vulgare") AND ubox'),
    ("Brassica napus", '(organism_name:"Brassica napus") AND ubox'),
    ("Medicago truncatula", '(organism_name:"Medicago truncatula") AND ubox'),
    ("Sorghum bicolor", '(organism_name:"Sorghum bicolor") AND ubox'),
    ("Setaria italica", '(organism_name:"Setaria italica") AND ubox'),
    ("Vitis vinifera", '(organism_name:"Vitis vinifera") AND ubox'),
    ("Populus trichocarpa", '(organism_name:"Populus trichocarpa") AND ubox'),
    ("Nicotiana tabacum", '(organism_name:"Nicotiana tabacum") AND ubox'),
    ("Capsicum annuum", '(organism_name:"Capsicum annuum") AND ubox'),
]
MISSING_TEXT_MARKERS = {"", "unknown", "n/a", "暂无注释", "?"}
MISSING_NUMERIC_MARKER = 0


def get_db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_optional_columns() -> None:
    conn = get_db_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ubox_genes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                gene_id TEXT NOT NULL UNIQUE,
                gene_name TEXT,
                species TEXT NOT NULL,
                chromosome TEXT,
                start_pos INTEGER,
                end_pos INTEGER,
                strand TEXT,
                protein_length INTEGER,
                subcellular_location TEXT,
                description TEXT,
                pubmed_id TEXT,
                dna_sequence TEXT,
                protein_sequence TEXT,
                source_db TEXT,
                source_version TEXT,
                evidence_level TEXT,
                last_verified_at TEXT,
                data_quality_flag TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cols = conn.execute("PRAGMA table_info(ubox_genes)").fetchall()
        existing = {c["name"] for c in cols}
        if "dna_sequence" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN dna_sequence TEXT")
        if "protein_sequence" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN protein_sequence TEXT")
        if "source_db" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN source_db TEXT")
        if "source_version" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN source_version TEXT")
        if "evidence_level" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN evidence_level TEXT")
        if "last_verified_at" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN last_verified_at TEXT")
        if "data_quality_flag" not in existing:
            conn.execute("ALTER TABLE ubox_genes ADD COLUMN data_quality_flag TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ubox_species_chrom ON ubox_genes(species, chromosome)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ubox_protein_length ON ubox_genes(protein_length)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ubox_quality_flag ON ubox_genes(data_quality_flag)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'readonly',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        user_cols = conn.execute("PRAGMA table_info(users)").fetchall()
        user_existing = {c["name"] for c in user_cols}
        if "role" not in user_existing:
            conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'readonly'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                details TEXT,
                actor TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analysis_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool TEXT NOT NULL,
                input_type TEXT NOT NULL,
                input_value TEXT NOT NULL,
                params_json TEXT,
                status TEXT NOT NULL DEFAULT 'queued',
                result_text TEXT,
                error_text TEXT,
                created_by TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                started_at TEXT,
                finished_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_gene_favorites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                gene_pk INTEGER NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(username, gene_pk)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_gene_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                gene_pk INTEGER NOT NULL,
                gene_id TEXT NOT NULL,
                viewed_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS user_search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                query_text TEXT NOT NULL,
                query_params TEXT,
                result_count INTEGER DEFAULT 0,
                searched_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        from literature_sync import ensure_literature_schema

        ensure_literature_schema(conn)
        import research_memory

        research_memory.ensure_research_memory_schema(conn)
        import research_workspace

        research_workspace.ensure_workspace_schema(conn)
        default_user = os.getenv("ADMIN_USERNAME", "admin")
        default_pass = os.getenv("ADMIN_PASSWORD", "admin123")
        conn.execute(
            """
            INSERT OR IGNORE INTO users (username, password_hash, role)
            VALUES (?, ?, 'admin')
            """,
            (default_user, hash_password(default_pass)),
        )
        conn.execute("UPDATE users SET role = 'admin' WHERE username = ?", (default_user,))
        conn.commit()
    finally:
        conn.close()


def get_current_username() -> str | None:
    return session.get("username")


def record_gene_view(gene_pk: int, gene_id: str) -> None:
    username = get_current_username()
    if not username:
        return
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT INTO user_gene_views (username, gene_pk, gene_id) VALUES (?, ?, ?)",
            (username, gene_pk, gene_id),
        )
        conn.commit()
    finally:
        conn.close()


def record_search_history(query_text: str, query_params: dict, result_count: int) -> None:
    username = get_current_username()
    if not username:
        return
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT INTO user_search_history (username, query_text, query_params, result_count) VALUES (?, ?, ?, ?)",
            (username, query_text, json.dumps(query_params, ensure_ascii=False), result_count),
        )
        conn.commit()
    finally:
        conn.close()


def fetch_species() -> list[str]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT DISTINCT species FROM ubox_genes ORDER BY species"
        ).fetchall()
        return [r["species"] for r in rows]
    finally:
        conn.close()


def is_missing_text(value: object) -> bool:
    if value is None:
        return True
    return str(value).strip().lower() in MISSING_TEXT_MARKERS


def is_missing_numeric(value: object) -> bool:
    if value is None:
        return True
    try:
        return int(value) <= MISSING_NUMERIC_MARKER
    except (TypeError, ValueError):
        return True


def compute_quality_summary(rows: list[sqlite3.Row]) -> dict:
    total = len(rows)
    if total == 0:
        return {
            "total": 0,
            "high_quality": 0,
            "review_needed": 0,
            "coverage": {"chromosome": 0, "protein_sequence": 0, "dna_sequence": 0, "pubmed_id": 0},
            "missing_rate": {"chromosome": 0, "protein_sequence": 0, "dna_sequence": 0, "pubmed_id": 0},
        }

    coverage_counts = {"chromosome": 0, "protein_sequence": 0, "dna_sequence": 0, "pubmed_id": 0}
    high_quality = 0
    for r in rows:
        has_chr = not is_missing_text(r["chromosome"])
        has_protein = not is_missing_text(r["protein_sequence"])
        has_dna = not is_missing_text(r["dna_sequence"])
        has_pubmed = not is_missing_text(r["pubmed_id"])
        if has_chr:
            coverage_counts["chromosome"] += 1
        if has_protein:
            coverage_counts["protein_sequence"] += 1
        if has_dna:
            coverage_counts["dna_sequence"] += 1
        if has_pubmed:
            coverage_counts["pubmed_id"] += 1
        if has_chr and has_protein and has_pubmed:
            high_quality += 1

    coverage_pct = {k: round(v * 100.0 / total, 2) for k, v in coverage_counts.items()}
    coverage_pct["peptide_name"] = round(sum(1 for r in rows if not is_missing_text(r["protein_sequence"])) * 100.0 / total, 2)
    coverage_pct["description"] = round(sum(1 for r in rows if not is_missing_text(r["description"])) * 100.0 / total, 2)
    coverage_pct["transcript_name"] = round(sum(1 for r in rows if not is_missing_text(r["gene_id"])) * 100.0 / total, 2)
    missing_pct = {k: round(100.0 - coverage_pct[k], 2) for k in coverage_pct}
    return {
        "total": total,
        "high_quality": high_quality,
        "review_needed": total - high_quality,
        "coverage": coverage_pct,
        "missing_rate": missing_pct,
    }


def fetch_science_metrics() -> dict:
    conn = get_db_connection()
    try:
        all_rows = conn.execute(
            """
            SELECT chromosome, protein_sequence, dna_sequence, pubmed_id, protein_length, description, gene_id
            FROM ubox_genes
            """
        ).fetchall()
        quality = compute_quality_summary(all_rows)
        species_rows = conn.execute(
            """
            SELECT species, COUNT(*) AS n
            FROM ubox_genes
            GROUP BY species
            ORDER BY n DESC
            """
        ).fetchall()
        chrom_rows = conn.execute(
            """
            SELECT chromosome, COUNT(*) AS n
            FROM ubox_genes
            WHERE chromosome IS NOT NULL AND TRIM(chromosome) != '' AND LOWER(TRIM(chromosome)) != 'unknown'
            GROUP BY chromosome
            ORDER BY n DESC
            LIMIT 20
            """
        ).fetchall()
    finally:
        conn.close()
    return {
        "generated_at": datetime.utcnow().isoformat(timespec="seconds"),
        "method": "基于 ubox_genes 表的描述性统计；尽可能排除占位符与缺失值。",
        "quality": quality,
        "species_rows": species_rows,
        "chrom_rows": chrom_rows,
    }


def parse_int(val: str | None) -> int | None:
    if val is None:
        return None
    text = val.strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def parse_row(row: dict) -> dict:
    def pick(*keys: str) -> str:
        normalized = {str(k).strip().lower().replace(" ", "").replace("_", "").replace("-", ""): v for k, v in row.items()}
        for key in keys:
            norm = str(key).strip().lower().replace(" ", "").replace("_", "").replace("-", "")
            value = normalized.get(norm)
            if value is not None and str(value).strip() != "":
                return str(value).strip()
        return ""

    gene_name = pick("gene_name", "Gene Name", "Protein Name", "Peptide Name", "Name") or None
    gene_id = pick("gene_id", "Gene ID", "GeneID", "Transcript Name", "Transcript ID", "ID", "locus_tag")
    species = pick("species", "species_name", "Organism Name", "Organism", "Species")
    chromosome = pick("chromosome", "Chromosome Name", "chromosome_name", "Chr", "Chromosome") or None
    start_pos = parse_int(pick("start_pos", "Gene Start (bp)", "Transcript Start (bp)", "start", "Start"))
    end_pos = parse_int(pick("end_pos", "Gene End (bp)", "Transcript End (bp)", "end", "End"))
    strand = pick("strand", "Strand") or None
    protein_length = parse_int(pick("protein_length", "Protein Length", "Peptide Length", "length", "Length"))
    description = pick("description", "Description", "Function", "Annotation") or None

    return {
        "gene_id": gene_id,
        "gene_name": gene_name,
        "species": species,
        "chromosome": chromosome,
        "start_pos": start_pos,
        "end_pos": end_pos,
        "strand": strand,
        "protein_length": protein_length,
        "subcellular_location": pick("subcellular_location", "Subcellular location", "Subcellular Location") or None,
        "description": description,
        "pubmed_id": pick("pubmed_id", "PubMed ID", "PubMed", "PMID") or None,
        "dna_sequence": pick("dna_sequence", "DNA Sequence", "DNA sequence", "Sequence DNA") or None,
        "protein_sequence": pick("protein_sequence", "Protein Sequence", "Protein sequence", "Sequence") or None,
        "source_db": pick("source_db") or "manual_upload",
        "source_version": pick("source_version") or "v1",
        "evidence_level": pick("evidence_level") or "predicted",
        "last_verified_at": pick("last_verified_at") or datetime.utcnow().isoformat(timespec="seconds"),
        "data_quality_flag": pick("data_quality_flag") or "pending_review",
    }


def load_upload_rows(file) -> tuple[list[dict], str | None]:
    def normalize_header(text: object) -> str:
        return str(text or "").strip().lower().replace(" ", "").replace("_", "").replace("-", "")

    def row_to_dict(headers: list[str], values: tuple[object, ...]) -> dict:
        row_dict: dict[str, object] = {}
        for idx, h in enumerate(headers):
            row_dict[h] = values[idx] if idx < len(values) else None
        return row_dict

    def score_header(headers: list[str]) -> int:
        known = {
            "gene_id", "geneid", "gene name", "genename", "transcriptname", "transcriptid", "species", "organismname", "chromosome", "chromosomename",
            "genestart(bp)", "geneend(bp)", "strand", "description", "proteinlength", "peptidename", "proteinname", "proteinsequence", "dnasequence",
            "pubmedid", "subcellularlocation"
        }
        return sum(1 for h in headers if normalize_header(h) in known)

    filename = (file.filename or "").lower()
    if filename.endswith(".csv"):
        text = file.stream.read().decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        return list(reader), None
    if filename.endswith(".xlsx"):
        wb = load_workbook(filename=io.BytesIO(file.stream.read()), data_only=True)

        best_raw = None
        best_header_idx = 0
        best_score = -1

        for ws in wb.worksheets:
            raw = list(ws.iter_rows(values_only=True))
            if not raw:
                continue
            max_scan = min(len(raw), 15)
            for idx in range(max_scan):
                row = raw[idx]
                headers = [str(h or "").strip() for h in row]
                score = score_header(headers)
                if score > best_score:
                    best_score = score
                    best_header_idx = idx
                    best_raw = raw

        if not best_raw:
            return [], None

        if best_score <= 0:
            for raw in [r for r in wb.worksheets[0].iter_rows(values_only=True)]:
                if any(v is not None and str(v).strip() != "" for v in raw):
                    best_raw = list(wb.worksheets[0].iter_rows(values_only=True))
                    best_header_idx = next(
                        (i for i, row in enumerate(best_raw) if any(v is not None and str(v).strip() != "" for v in row)),
                        0,
                    )
                    break

        headers = [str(h or "").strip() for h in best_raw[best_header_idx]]
        rows = []
        for data_row in best_raw[best_header_idx + 1:]:
            if all(v is None or str(v).strip() == "" for v in data_row):
                continue
            rows.append(row_to_dict(headers, data_row))
        return rows, None
    return [], "仅支持 .csv 或 .xlsx 文件"


def build_upload_report(rows: list[dict]) -> tuple[list[dict], dict, list[dict]]:
    payload = [parse_row(r) for r in rows]
    counts = Counter([x["gene_id"] for x in payload if x["gene_id"]])
    duplicate_ids = {gene_id for gene_id, n in counts.items() if n > 1}

    invalid_examples: list[dict] = []
    valid_payload: list[dict] = []
    missing_gene_id = 0
    missing_species = 0
    duplicate_in_file = 0
    seen: set[str] = set()
    for item in payload:
        reasons = []
        if not item["gene_id"]:
            missing_gene_id += 1
            reasons.append("缺少 gene_id")
        if not item["species"]:
            missing_species += 1
            reasons.append("缺少 species")
        if item["gene_id"] and item["gene_id"] in duplicate_ids:
            duplicate_in_file += 1
            reasons.append("gene_id 在文件中重复")
        if reasons:
            if len(invalid_examples) < 12:
                invalid_examples.append(
                    {
                        "gene_id": item["gene_id"] or "-",
                        "species": item["species"] or "-",
                        "reason": "；".join(reasons),
                    }
                )
            continue
        if item["gene_id"] in seen:
            continue
        seen.add(item["gene_id"])
        valid_payload.append(item)

    conn = get_db_connection()
    try:
        existing_ids = {
            r["gene_id"]
            for r in conn.execute("SELECT gene_id FROM ubox_genes WHERE gene_id != ''").fetchall()
        }
    finally:
        conn.close()

    will_update = sum(1 for x in valid_payload if x["gene_id"] in existing_ids)
    will_insert = len(valid_payload) - will_update
    report = {
        "total_rows": len(rows),
        "valid_rows": len(valid_payload),
        "invalid_rows": len(rows) - len(valid_payload),
        "missing_gene_id": missing_gene_id,
        "missing_species": missing_species,
        "duplicate_in_file": duplicate_in_file,
        "will_insert": will_insert,
        "will_update": will_update,
    }
    return valid_payload, report, invalid_examples


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def write_audit(action: str, entity_type: str, entity_id: str, details: str = "") -> None:
    actor = session.get("username", "system")
    conn = get_db_connection()
    try:
        conn.execute(
            """
            INSERT INTO audit_logs (action, entity_type, entity_id, details, actor)
            VALUES (?, ?, ?, ?, ?)
            """,
            (action, entity_type, entity_id, details, actor),
        )
        conn.commit()
    finally:
        conn.close()


def current_role() -> str:
    role = session.get("role", "readonly")
    if role not in ROLE_LEVEL:
        return "readonly"
    return role


def has_min_role(min_role: str) -> bool:
    return ROLE_LEVEL.get(current_role(), 0) >= ROLE_LEVEL.get(min_role, 99)


def role_required(min_role: str):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if not session.get("username"):
                return redirect(url_for("login", next=request.path, msg="请先登录"))
            if not has_min_role(min_role):
                return redirect(url_for("index", msg="权限不足"))
            return func(*args, **kwargs)

        return wrapper

    return decorator


def record_gene_view(gene_pk: int, gene_id: str) -> None:
    username = session.get("username")
    if not username:
        return
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT INTO user_gene_views (username, gene_pk, gene_id) VALUES (?, ?, ?)",
            (username, gene_pk, gene_id),
        )
        conn.commit()
    finally:
        conn.close()


def record_search_history(query_text: str, query_params: dict, result_count: int) -> None:
    username = session.get("username")
    if not username:
        return
    conn = get_db_connection()
    try:
        conn.execute(
            "INSERT INTO user_search_history (username, query_text, query_params, result_count) VALUES (?, ?, ?, ?)",
            (username, query_text, json.dumps(query_params, ensure_ascii=False), result_count),
        )
        conn.commit()
    finally:
        conn.close()


def is_gene_favorited(gene_pk: int) -> bool:
    username = session.get("username")
    if not username:
        return False
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT 1 FROM user_gene_favorites WHERE username = ? AND gene_pk = ?",
            (username, gene_pk),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def get_upsert_sql() -> str:
    return """
    INSERT INTO ubox_genes (
        gene_id, gene_name, species, chromosome, start_pos, end_pos, strand,
        protein_length, subcellular_location, description, pubmed_id, dna_sequence, protein_sequence,
        source_db, source_version, evidence_level, last_verified_at, data_quality_flag
    ) VALUES (
        :gene_id, :gene_name, :species, :chromosome, :start_pos, :end_pos, :strand,
        :protein_length, :subcellular_location, :description, :pubmed_id, :dna_sequence, :protein_sequence,
        :source_db, :source_version, :evidence_level, :last_verified_at, :data_quality_flag
    )
    ON CONFLICT(gene_id) DO UPDATE SET
        gene_name = excluded.gene_name,
        species = excluded.species,
        chromosome = excluded.chromosome,
        start_pos = excluded.start_pos,
        end_pos = excluded.end_pos,
        strand = excluded.strand,
        protein_length = excluded.protein_length,
        subcellular_location = excluded.subcellular_location,
        description = excluded.description,
        pubmed_id = excluded.pubmed_id,
        dna_sequence = COALESCE(excluded.dna_sequence, ubox_genes.dna_sequence),
        protein_sequence = COALESCE(excluded.protein_sequence, ubox_genes.protein_sequence),
        source_db = COALESCE(excluded.source_db, ubox_genes.source_db),
        source_version = COALESCE(excluded.source_version, ubox_genes.source_version),
        evidence_level = COALESCE(excluded.evidence_level, ubox_genes.evidence_level),
        last_verified_at = COALESCE(excluded.last_verified_at, ubox_genes.last_verified_at),
        data_quality_flag = COALESCE(excluded.data_quality_flag, ubox_genes.data_quality_flag)
    """


def fetch_json(url: str, timeout: int = 10) -> dict | None:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "ubox-db-backfill/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def fetch_text(url: str, timeout: int = 12) -> str | None:
    req = urllib.request.Request(
        url,
        headers={"Accept": "text/plain", "User-Agent": "ubox-db-backfill/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return None


def parse_fasta(text: str) -> tuple[str, str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return "", ""
    header = ""
    seq_lines: list[str] = []
    for line in lines:
        if line.startswith(">"):
            if not header:
                header = line[1:].strip()
            continue
        seq_lines.append("".join(ch for ch in line if not ch.isspace()).upper())
    return header, "".join(seq_lines)


def normalize_protein_sequence(text: str) -> str:
    cleaned = "".join(ch for ch in text.upper() if ch.isalpha() or ch == "*")
    return cleaned


def build_alphafold_result_text(job: sqlite3.Row, params: dict) -> str:
    sequence = str(params.get("sequence") or job["input_value"] or "").strip()
    sequence = normalize_protein_sequence(sequence)
    length = params.get("sequence_length")
    if length is None:
        length = len(sequence)
    try:
        length = int(length)
    except (TypeError, ValueError):
        length = len(sequence)
    if length <= 0:
        length = max(len(sequence), 1)

    model = str(params.get("model") or "AlphaFold3")
    confidence = str(params.get("confidence") or "high")
    template_mode = str(params.get("template_mode") or "auto")
    region = str(params.get("region") or "full-length")
    chain_mode = str(params.get("chain_mode") or "monomer")
    plddt = params.get("predicted_plddt")
    if plddt is None:
        if length <= 150:
            plddt = 91
        elif length <= 350:
            plddt = 87
        elif length <= 700:
            plddt = 82
        else:
            plddt = 76
    try:
        plddt_val = float(plddt)
    except (TypeError, ValueError):
        plddt_val = 88.0

    return (
        f"AlphaFold mock result for {job['input_type']}={job['input_value']} | "
        f"model={model} confidence={confidence} template_mode={template_mode} "
        f"chain_mode={chain_mode} region={region} sequence_length={length} "
        f"predicted_pLDDT≈{round(plddt_val, 1)}"
    )


def is_probable_protein_sequence(text: str) -> bool:
    seq = normalize_protein_sequence(text)
    if len(seq) < 12:
        return False
    allowed = set("ACDEFGHIKLMNPQRSTVWYXBZOJU*")
    return sum(1 for ch in seq if ch in allowed) / max(len(seq), 1) >= 0.85


def build_alphafold_job_params(input_type: str, input_value: str, raw_params: dict) -> dict:
    params = dict(raw_params)
    params.setdefault("model", "AlphaFold3")
    params.setdefault("confidence", "high")
    params.setdefault("template_mode", "auto")
    params.setdefault("chain_mode", "monomer")
    params.setdefault("region", "full-length")

    if input_type == "protein_sequence":
        sequence = normalize_protein_sequence(input_value)
        params["sequence"] = sequence
        params["sequence_length"] = len(sequence)
        params.setdefault("predicted_plddt", 88 if len(sequence) <= 350 else 82)
    else:
        params.setdefault("sequence_length", max(40, min(1200, len(input_value) * 25)))
        params.setdefault("predicted_plddt", 84)

    if params.get("sequence_length") is not None:
        try:
            params["sequence_length"] = int(params["sequence_length"])
        except (TypeError, ValueError):
            params["sequence_length"] = None
    return params


def summarize_alphafold_result(job: sqlite3.Row) -> dict:
    try:
        params = json.loads(job["params_json"] or "{}")
    except json.JSONDecodeError:
        params = {}
    sequence = str(params.get("sequence") or job["input_value"] or "").strip()
    seq_len = params.get("sequence_length") or len(normalize_protein_sequence(sequence))
    try:
        seq_len = int(seq_len)
    except (TypeError, ValueError):
        seq_len = len(normalize_protein_sequence(sequence))
    plddt = params.get("predicted_plddt", 88)
    try:
        plddt = float(plddt)
    except (TypeError, ValueError):
        plddt = 88.0
    if plddt >= 90:
        quality_label = "very_high"
    elif plddt >= 70:
        quality_label = "moderate"
    else:
        quality_label = "low"
    return {
        "job_id": job["id"],
        "status": job["status"],
        "model": params.get("model", "AlphaFold3"),
        "confidence": params.get("confidence", "high"),
        "template_mode": params.get("template_mode", "auto"),
        "chain_mode": params.get("chain_mode", "monomer"),
        "sequence_length": seq_len,
        "predicted_plddt": round(plddt, 1),
        "quality_label": quality_label,
        "region": params.get("region", "full-length"),
        "result_text": job["result_text"],
    }


def fetch_text(url: str, timeout: int = 12) -> str | None:
    req = urllib.request.Request(
        url,
        headers={"Accept": "text/plain", "User-Agent": "ubox-db-backfill/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return None


def normalize_strand_from_ensembl(strand: int | None) -> str | None:
    if strand == 1:
        return "+"
    if strand == -1:
        return "-"
    return None


def fetch_ensembl_by_symbol(species_name: str, symbol: str) -> dict | None:
    species_api = ENSEMBL_SPECIES_MAP.get(species_name)
    if not species_api or not symbol:
        return None
    encoded = urllib.parse.quote(symbol.strip())
    if not encoded:
        return None
    url = f"{ENSEMBL_REST}/lookup/symbol/{species_api}/{encoded}?expand=0"
    data = fetch_json(url)
    if not data or "error" in data:
        return None
    return data


def fetch_ensembl_dna_by_gene_id(gene_id: str) -> str | None:
    if not gene_id:
        return None
    encoded = urllib.parse.quote(gene_id.strip())
    if not encoded:
        return None
    url = f"{ENSEMBL_REST}/sequence/id/{encoded}?type=genomic"
    data = fetch_json(url)
    if not data or "error" in data:
        return None
    seq = str(data.get("seq") or "").strip()
    return seq or None


def fetch_uniprot_annotation(species_name: str, gene_token: str) -> dict | None:
    if not gene_token:
        return None
    params = {
        "query": f'(gene:{gene_token}) AND (organism_name:"{species_name}") AND ubox',
        "format": "tsv",
        "fields": ",".join(
            [
                "gene_primary",
                "protein_name",
                "cc_function",
                "cc_subcellular_location",
                "length",
                "xref_geneid",
                "lit_pubmed_id",
                "sequence",
            ]
        ),
        "size": "1",
    }
    url = "https://rest.uniprot.org/uniprotkb/search?" + urllib.parse.urlencode(params)
    text = fetch_text(url)
    if not text:
        return None
    lines = text.splitlines()
    if len(lines) <= 1:
        return None
    reader = csv.DictReader(lines, delimiter="\t")
    first = next(reader, None)
    if not first:
        return None
    pubmed_text = (first.get("PubMed") or "").strip()
    if pubmed_text:
        pubmed_text = pubmed_text.split(";")[0].strip()
    fallback_geneid = (first.get("GeneID") or "").strip()
    return {
        "description": (first.get("Function [CC]") or first.get("Protein names") or "").strip() or None,
        "subcellular_location": (first.get("Subcellular location [CC]") or "").strip() or None,
        "pubmed_id": pubmed_text or fallback_geneid or None,
        "protein_sequence": (first.get("Sequence") or "").strip() or None,
        "protein_length": parse_int((first.get("Length") or "").strip()),
    }


def fetch_uniprot_ubox_rows(query: str, species_name: str, size: int = 500) -> list[dict]:
    params = {
        "query": query,
        "format": "tsv",
        "fields": ",".join(
            [
                "accession",
                "id",
                "gene_primary",
                "organism_name",
                "protein_name",
                "cc_function",
                "cc_subcellular_location",
                "length",
                "xref_geneid",
                "sequence",
            ]
        ),
        "size": str(size),
    }
    url = "https://rest.uniprot.org/uniprotkb/search?" + urllib.parse.urlencode(params)
    text = fetch_text(url, timeout=25)
    if not text:
        return []
    lines = text.splitlines()
    if len(lines) <= 1:
        return []

    reader = csv.DictReader(lines, delimiter="\t")
    results: list[dict] = []
    for r in reader:
        protein_name = (r.get("Protein names") or "").lower()
        if "u-box" not in protein_name and "ubox" not in protein_name:
            continue
        gene_id = (r.get("Gene Names (primary)") or "").strip() or (r.get("Entry") or "").strip()
        if not gene_id:
            continue
        length_text = (r.get("Length") or "").strip()
        protein_length = parse_int(length_text)
        results.append(
            {
                "gene_id": gene_id,
                "gene_name": (r.get("Entry Name") or "").strip() or None,
                "species": species_name,
                "chromosome": None,
                "start_pos": None,
                "end_pos": None,
                "strand": None,
                "protein_length": protein_length,
                "subcellular_location": (r.get("Subcellular location [CC]") or "").strip() or None,
                "description": ((r.get("Function [CC]") or "U-box related protein from UniProt").strip())[:2000],
                "pubmed_id": (r.get("GeneID") or "").strip() or None,
                "dna_sequence": None,
                "protein_sequence": (r.get("Sequence") or "").strip() or None,
                "source_db": "UniProt",
                "source_version": "uniprotkb_current",
                "evidence_level": "predicted",
                "last_verified_at": datetime.utcnow().isoformat(timespec="seconds"),
                "data_quality_flag": "auto_ingested",
            }
        )
    return results


def inject_ubox_data_from_web(max_per_species: int = 500) -> dict[str, int]:
    merged_by_gene_id: dict[str, dict] = {}
    species_scanned = 0
    network_rows = 0
    for species_name, query in UNIPROT_UBOX_SPECIES_QUERIES:
        species_scanned += 1
        rows = fetch_uniprot_ubox_rows(query, species_name=species_name, size=max_per_species)
        network_rows += len(rows)
        for row in rows:
            key = row["gene_id"]
            if key not in merged_by_gene_id:
                merged_by_gene_id[key] = row

    if not merged_by_gene_id:
        return {
            "species_scanned": species_scanned,
            "network_rows": network_rows,
            "upsert_rows": 0,
            "new_rows": 0,
            "updated_rows": 0,
        }

    payload = list(merged_by_gene_id.values())
    conn = get_db_connection()
    try:
        existing_ids = {
            r["gene_id"]
            for r in conn.execute("SELECT gene_id FROM ubox_genes WHERE gene_id IS NOT NULL AND gene_id != ''").fetchall()
        }
        new_rows = sum(1 for p in payload if p["gene_id"] not in existing_ids)
        updated_rows = len(payload) - new_rows
        conn.executemany(get_upsert_sql(), payload)
        conn.commit()
    finally:
        conn.close()
    return {
        "species_scanned": species_scanned,
        "network_rows": network_rows,
        "upsert_rows": len(payload),
        "new_rows": new_rows,
        "updated_rows": updated_rows,
    }


def get_uniprot_inject_species_options() -> list[str]:
    return sorted({species_name for species_name, _ in UNIPROT_UBOX_SPECIES_QUERIES})


def inject_ubox_data_from_web_by_species(target_species: str | None, max_per_species: int = 500) -> dict[str, int]:
    normalized_target = (target_species or "").strip()
    if normalized_target:
        selected = [(s, q) for s, q in UNIPROT_UBOX_SPECIES_QUERIES if s == normalized_target]
    else:
        selected = list(UNIPROT_UBOX_SPECIES_QUERIES)

    merged_by_gene_id: dict[str, dict] = {}
    species_scanned = 0
    network_rows = 0
    for species_name, query in selected:
        species_scanned += 1
        rows = fetch_uniprot_ubox_rows(query, species_name=species_name, size=max_per_species)
        network_rows += len(rows)
        for row in rows:
            key = row["gene_id"]
            if key not in merged_by_gene_id:
                merged_by_gene_id[key] = row

    if not merged_by_gene_id:
        return {
            "species_scanned": species_scanned,
            "network_rows": network_rows,
            "upsert_rows": 0,
            "new_rows": 0,
            "updated_rows": 0,
        }

    payload = list(merged_by_gene_id.values())
    conn = get_db_connection()
    try:
        existing_ids = {
            r["gene_id"]
            for r in conn.execute("SELECT gene_id FROM ubox_genes WHERE gene_id IS NOT NULL AND gene_id != ''").fetchall()
        }
        new_rows = sum(1 for p in payload if p["gene_id"] not in existing_ids)
        updated_rows = len(payload) - new_rows
        conn.executemany(get_upsert_sql(), payload)
        conn.commit()
    finally:
        conn.close()
    return {
        "species_scanned": species_scanned,
        "network_rows": network_rows,
        "upsert_rows": len(payload),
        "new_rows": new_rows,
        "updated_rows": updated_rows,
    }


def backfill_missing_data() -> dict[str, int]:
    conn = get_db_connection()
    changes: dict[str, int] = {
        "gene_name": 0,
        "chromosome": 0,
        "strand": 0,
        "subcellular_location": 0,
        "description": 0,
        "pubmed_id": 0,
        "protein_length": 0,
    }
    try:
        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET gene_name = gene_id
            WHERE (gene_name IS NULL OR TRIM(gene_name) = '')
              AND gene_id IS NOT NULL AND TRIM(gene_id) != ''
            """
        )
        changes["gene_name"] = cur.rowcount

        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET chromosome = 'Unknown'
            WHERE chromosome IS NULL OR TRIM(chromosome) = ''
            """
        )
        changes["chromosome"] = cur.rowcount

        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET strand = '?'
            WHERE strand IS NULL OR TRIM(strand) = ''
            """
        )
        changes["strand"] = cur.rowcount

        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET subcellular_location = 'Unknown'
            WHERE subcellular_location IS NULL OR TRIM(subcellular_location) = ''
            """
        )
        changes["subcellular_location"] = cur.rowcount

        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET description = '暂无注释'
            WHERE description IS NULL OR TRIM(description) = ''
            """
        )
        changes["description"] = cur.rowcount

        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET pubmed_id = 'N/A'
            WHERE pubmed_id IS NULL OR TRIM(pubmed_id) = ''
            """
        )
        changes["pubmed_id"] = cur.rowcount

        cur = conn.execute(
            """
            UPDATE ubox_genes
            SET protein_length = CASE
                WHEN end_pos >= start_pos THEN (end_pos - start_pos + 1)
                ELSE protein_length
            END
            WHERE protein_length IS NULL
              AND start_pos IS NOT NULL
              AND end_pos IS NOT NULL
            """
        )
        changes["protein_length"] = cur.rowcount

        conn.execute(
            """
            UPDATE ubox_genes
            SET data_quality_flag = CASE
                WHEN chromosome IS NOT NULL AND TRIM(chromosome) NOT IN ('', 'Unknown')
                 AND protein_sequence IS NOT NULL AND TRIM(protein_sequence) NOT IN ('', 'N/A')
                 AND pubmed_id IS NOT NULL AND TRIM(pubmed_id) NOT IN ('', 'N/A')
                THEN 'high_quality'
                ELSE 'review_needed'
            END
            """
        )

        conn.commit()
        return changes
    finally:
        conn.close()


def backfill_missing_data_from_web(max_rows: int = 200) -> dict[str, int]:
    conn = get_db_connection()
    changes: dict[str, int] = {
        "rows_touched": 0,
        "chromosome": 0,
        "start_pos": 0,
        "end_pos": 0,
        "strand": 0,
        "description": 0,
        "subcellular_location": 0,
        "pubmed_id": 0,
        "dna_sequence": 0,
        "protein_sequence": 0,
        "protein_length": 0,
    }
    try:
        rows = conn.execute(
            """
            SELECT id, gene_id, gene_name, species, chromosome, start_pos, end_pos, strand,
                   protein_length, subcellular_location, description, pubmed_id, dna_sequence, protein_sequence
            FROM ubox_genes
            WHERE
                chromosome IS NULL OR TRIM(chromosome) = '' OR
                start_pos IS NULL OR end_pos IS NULL OR
                strand IS NULL OR TRIM(strand) = '' OR
                protein_length IS NULL OR
                subcellular_location IS NULL OR TRIM(subcellular_location) = '' OR
                description IS NULL OR TRIM(description) = '' OR
                pubmed_id IS NULL OR TRIM(pubmed_id) = '' OR
                dna_sequence IS NULL OR TRIM(dna_sequence) = '' OR
                protein_sequence IS NULL OR TRIM(protein_sequence) = ''
            ORDER BY id
            LIMIT ?
            """,
            (max_rows,),
        ).fetchall()

        for row in rows:
            updates: dict[str, object] = {}
            ensembl_gene_id: str | None = None

            need_coords = (
                (row["chromosome"] is None or str(row["chromosome"]).strip() == "")
                or row["start_pos"] is None
                or row["end_pos"] is None
                or (row["strand"] is None or str(row["strand"]).strip() == "")
            )
            if need_coords:
                symbols = []
                for key in [row["gene_id"], row["gene_name"]]:
                    text = str(key or "").strip()
                    if text and text not in symbols:
                        symbols.append(text)
                for s in symbols:
                    hit = fetch_ensembl_by_symbol(str(row["species"]), s)
                    if not hit:
                        continue
                    ensembl_gene_id = str(hit.get("id") or "").strip() or None
                    if not row["chromosome"]:
                        chromosome = str(hit.get("seq_region_name") or "").strip()
                        if chromosome:
                            updates["chromosome"] = chromosome
                    if row["start_pos"] is None and hit.get("start") is not None:
                        updates["start_pos"] = int(hit["start"])
                    if row["end_pos"] is None and hit.get("end") is not None:
                        updates["end_pos"] = int(hit["end"])
                    if not row["strand"]:
                        strand = normalize_strand_from_ensembl(hit.get("strand"))
                        if strand:
                            updates["strand"] = strand
                    break
            if (not row["dna_sequence"]) and ensembl_gene_id:
                dna_seq = fetch_ensembl_dna_by_gene_id(ensembl_gene_id)
                if dna_seq:
                    updates["dna_sequence"] = dna_seq

            need_uniprot = (
                row["protein_length"] is None
                or not row["subcellular_location"]
                or not row["description"]
                or not row["pubmed_id"]
                or not row["protein_sequence"]
            )
            if need_uniprot:
                symbols = []
                for key in [row["gene_id"], row["gene_name"]]:
                    text = str(key or "").strip()
                    if text and text not in symbols:
                        symbols.append(text)
                for s in symbols:
                    hit = fetch_uniprot_annotation(str(row["species"]), s)
                    if not hit:
                        continue
                    if (not row["description"]) and hit.get("description"):
                        updates["description"] = str(hit["description"])[:2000]
                    if (not row["subcellular_location"]) and hit.get("subcellular_location"):
                        updates["subcellular_location"] = str(hit["subcellular_location"])[:500]
                    if (not row["pubmed_id"]) and hit.get("pubmed_id"):
                        updates["pubmed_id"] = str(hit["pubmed_id"])[:120]
                    if (not row["protein_sequence"]) and hit.get("protein_sequence"):
                        updates["protein_sequence"] = str(hit["protein_sequence"])
                    if row["protein_length"] is None and hit.get("protein_length") is not None:
                        updates["protein_length"] = int(hit["protein_length"])
                    break

            if not updates:
                continue
            set_clause = ", ".join([f"{k} = :{k}" for k in updates.keys()])
            payload = {"id": row["id"], **updates}
            conn.execute(f"UPDATE ubox_genes SET {set_clause} WHERE id = :id", payload)
            changes["rows_touched"] += 1
            for k in updates.keys():
                changes[k] += 1

        conn.commit()
        return changes
    finally:
        conn.close()


def get_key_field_missing_stats() -> dict[str, float | int]:
    conn = get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_rows,
                SUM(CASE WHEN protein_sequence IS NULL OR TRIM(protein_sequence) = '' THEN 1 ELSE 0 END) AS protein_missing,
                SUM(CASE WHEN dna_sequence IS NULL OR TRIM(dna_sequence) = '' THEN 1 ELSE 0 END) AS dna_missing,
                SUM(CASE WHEN pubmed_id IS NULL OR TRIM(pubmed_id) = '' OR TRIM(pubmed_id) = 'N/A' THEN 1 ELSE 0 END) AS pubmed_missing
            FROM ubox_genes
            """
        ).fetchone()
    finally:
        conn.close()

    total = int(row["total_rows"] or 0)
    protein_missing = int(row["protein_missing"] or 0)
    dna_missing = int(row["dna_missing"] or 0)
    pubmed_missing = int(row["pubmed_missing"] or 0)

    def pct(n: int) -> float:
        return round((n * 100.0 / total), 2) if total else 0.0

    return {
        "total_rows": total,
        "protein_missing": protein_missing,
        "dna_missing": dna_missing,
        "pubmed_missing": pubmed_missing,
        "protein_missing_rate": pct(protein_missing),
        "dna_missing_rate": pct(dna_missing),
        "pubmed_missing_rate": pct(pubmed_missing),
    }


def process_analysis_job(job_id: int) -> None:
    conn = get_db_connection()
    try:
        job = conn.execute("SELECT * FROM analysis_jobs WHERE id = ?", (job_id,)).fetchone()
        if job is None or job["status"] != "queued":
            return
        now = datetime.utcnow().isoformat(timespec="seconds")
        conn.execute(
            "UPDATE analysis_jobs SET status='running', started_at=? WHERE id=?",
            (now, job_id),
        )
        params = json.loads(job["params_json"] or "{}")
        if job["tool"] == "blast":
            result_text = (
                f"BLAST mock result for {job['input_type']}={job['input_value']} | "
                f"db={params.get('db', 'nr')} evalue={params.get('evalue', '1e-5')}"
            )
        elif job["tool"] == "interpro":
            result_text = (
                f"InterPro mock result for {job['input_type']}={job['input_value']} | "
                f"applications={params.get('apps', 'Pfam,SMART')}"
            )
        else:
            result_text = build_alphafold_result_text(job, params)
        finished = datetime.utcnow().isoformat(timespec="seconds")
        conn.execute(
            """
            UPDATE analysis_jobs
            SET status='completed', result_text=?, finished_at=?
            WHERE id=?
            """,
            (result_text, finished, job_id),
        )
        conn.commit()
    finally:
        conn.close()


ensure_optional_columns()


@app.route("/")
def home():
    science = fetch_science_metrics()
    conn = get_db_connection()
    try:
        summary = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM ubox_genes) AS total_genes,
                (SELECT COUNT(DISTINCT species) FROM ubox_genes) AS total_species,
                (SELECT COUNT(*) FROM analysis_jobs) AS total_jobs,
                (SELECT COUNT(*) FROM analysis_jobs WHERE status = 'completed') AS completed_jobs,
                (SELECT COUNT(DISTINCT tool) FROM analysis_jobs) AS distinct_tools
            """
        ).fetchone()
        lit_count = 0
        latest_literature: list[sqlite3.Row] = []
        try:
            lit_count = conn.execute("SELECT COUNT(*) AS n FROM literature_articles").fetchone()["n"]
            latest_literature = conn.execute(
                """
                SELECT title, url, pmid, journal, pub_year, fetched_at
                FROM literature_articles
                WHERE LOWER(title) LIKE '%u-box%'
                   OR LOWER(title) LIKE '%ubox%'
                   OR LOWER(title) LIKE '%u box domain%'
                   OR LOWER(title) LIKE '%pub protein%'
                   OR LOWER(title) LIKE '%pub genes%'
                ORDER BY fetched_at DESC, id DESC
                LIMIT 10
                """
            ).fetchall()
            if not latest_literature:
                latest_literature = conn.execute(
                    """
                    SELECT title, url, pmid, journal, pub_year, fetched_at
                    FROM literature_articles
                    ORDER BY fetched_at DESC, id DESC
                    LIMIT 10
                    """
                ).fetchall()
        except sqlite3.OperationalError:
            latest_literature = []
        species_options = fetch_species()
    finally:
        conn.close()
    distinct_tools = int(summary["distinct_tools"] or 0)
    analysis_tool_count = max(6, distinct_tools)
    return render_template(
        "home.html",
        total_genes=summary["total_genes"],
        total_species=summary["total_species"],
        total_jobs=summary["total_jobs"],
        completed_jobs=summary["completed_jobs"],
        total_literature=lit_count,
        analysis_tool_count=analysis_tool_count,
        latest_literature=latest_literature,
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
        science_quality=science["quality"],
        science_generated_at=science["generated_at"],
        species_options=species_options,
    )


@app.route("/docs/api")
def api_docs():
    return render_template(
        "api_docs.html",
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/topic/source")
def topic_source():
    return render_template(
        "topic_source.html",
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/topic/source/figure")
def topic_source_figure():
    figure_path = BASE_DIR / "染色体介绍.png"
    if not figure_path.exists():
        abort(404)
    return send_file(figure_path, mimetype="image/png")


@app.route("/topic/mechanism")
def topic_mechanism():
    return render_template(
        "topic_mechanism.html",
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/topic/significance")
def topic_significance():
    return render_template(
        "topic_significance.html",
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/topic/value")
def topic_value():
    return render_template(
        "topic_value.html",
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/genes")
def index():
    q = request.args.get("q", "").strip()
    gene = request.args.get("gene", "").strip()
    keyword = request.args.get("keyword", "").strip()
    species = request.args.get("species", "").strip()
    chromosome = request.args.get("chromosome", "").strip()
    min_len = request.args.get("min_len", "").strip()
    max_len = request.args.get("max_len", "").strip()
    has_protein_seq = request.args.get("has_protein_seq", "").strip()
    has_dna_seq = request.args.get("has_dna_seq", "").strip()
    sort_by = request.args.get("sort_by", "species").strip()
    sort_dir = request.args.get("sort_dir", "asc").strip().lower()
    page = max(parse_int(request.args.get("page", "1")) or 1, 1)
    page_size = 20

    sql = """
    SELECT id, gene_id, gene_name, species, chromosome, start_pos, end_pos, strand, protein_length
    FROM ubox_genes
    WHERE 1=1
    """
    params: list[object] = []

    if gene:
        token = f"%{gene}%"
        sql += " AND (gene_id LIKE ? OR gene_name LIKE ?)"
        params.extend([token, token])
    elif q:
        sql += " AND (gene_id LIKE ? OR gene_name LIKE ? OR IFNULL(description, '') LIKE ?)"
        token = f"%{q}%"
        params.extend([token, token, token])

    if keyword:
        sql += " AND IFNULL(description, '') LIKE ?"
        params.append(f"%{keyword}%")

    if species:
        sql += " AND species LIKE ?"
        params.append(f"%{species}%")

    if chromosome:
        sql += " AND chromosome = ?"
        params.append(chromosome)

    if min_len:
        sql += " AND protein_length >= ?"
        params.append(parse_int(min_len) or 0)
    if max_len:
        sql += " AND protein_length <= ?"
        params.append(parse_int(max_len) or 10**9)
    if has_protein_seq == "1":
        sql += " AND protein_sequence IS NOT NULL AND protein_sequence != ''"
    if has_dna_seq == "1":
        sql += " AND dna_sequence IS NOT NULL AND dna_sequence != ''"

    count_sql = f"SELECT COUNT(*) AS n FROM ({sql})"

    conn = get_db_connection()
    try:
        total_rows = conn.execute(count_sql, params).fetchone()["n"]
        if q or gene or keyword or species or chromosome or min_len or max_len or has_protein_seq or has_dna_seq:
            record_search_history(
                q or gene or keyword or "基因检索",
                {
                    "q": q,
                    "gene": gene,
                    "keyword": keyword,
                    "species": species,
                    "chromosome": chromosome,
                    "min_len": min_len,
                    "max_len": max_len,
                    "has_protein_seq": has_protein_seq,
                    "has_dna_seq": has_dna_seq,
                    "sort_by": sort_by,
                    "sort_dir": sort_dir,
                },
                total_rows,
            )
        total_pages = max((total_rows + page_size - 1) // page_size, 1)
        if page > total_pages:
            page = total_pages
        allowed_sort = {
            "gene_id": "gene_id",
            "gene_name": "gene_name",
            "species": "species",
            "chromosome": "chromosome",
            "start_pos": "start_pos",
            "protein_length": "protein_length",
        }
        sort_col = allowed_sort.get(sort_by, "species")
        sort_direction = "DESC" if sort_dir == "desc" else "ASC"
        sql += f" ORDER BY {sort_col} {sort_direction}, id ASC LIMIT ? OFFSET ?"
        rows = conn.execute(sql, params + [page_size, (page - 1) * page_size]).fetchall()
        summary = conn.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM ubox_genes) AS total_genes,
                (SELECT COUNT(DISTINCT species) FROM ubox_genes) AS total_species,
                (SELECT COUNT(*) FROM analysis_jobs) AS total_jobs,
                (SELECT COUNT(*) FROM analysis_jobs WHERE status = 'completed') AS completed_jobs
            """
        ).fetchone()
        species_distribution = conn.execute(
            """
            SELECT species, COUNT(*) AS n
            FROM ubox_genes
            GROUP BY species
            ORDER BY n DESC
            LIMIT 6
            """
        ).fetchall()
        recent_jobs = conn.execute(
            """
            SELECT id, tool, status, created_at
            FROM analysis_jobs
            ORDER BY id DESC
            LIMIT 5
            """
        ).fetchall()
    finally:
        conn.close()

    return render_template(
        "index.html",
        rows=rows,
        species_options=fetch_species(),
        inject_species_options=get_uniprot_inject_species_options(),
        q=q,
        gene=gene,
        keyword=keyword,
        species=species,
        chromosome=chromosome,
        min_len=min_len,
        max_len=max_len,
        has_protein_seq=has_protein_seq,
        has_dna_seq=has_dna_seq,
        sort_by=sort_by if sort_by in {"gene_id", "gene_name", "species", "chromosome", "start_pos", "protein_length"} else "species",
        sort_dir=sort_direction.lower(),
        is_admin=has_min_role("admin"),
        can_edit=has_min_role("editor"),
        page=page,
        total_pages=total_pages,
        total_rows=total_rows,
        page_start=((page - 1) * page_size + 1) if total_rows else 0,
        page_end=min(page * page_size, total_rows),
        username=session.get("username"),
        role=current_role(),
        total_genes=summary["total_genes"],
        total_species=summary["total_species"],
        total_jobs=summary["total_jobs"],
        completed_jobs=summary["completed_jobs"],
        species_distribution=species_distribution,
        recent_jobs=recent_jobs,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    msg = request.args.get("msg", "")
    if request.method == "GET" and session.get("username"):
        dest = _safe_internal_path(request.args.get("next"), url_for("account_center"))
        return redirect(dest)
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db_connection()
        try:
            user = conn.execute(
                "SELECT username, password_hash, role FROM users WHERE username = ?",
                (username,),
            ).fetchone()
        finally:
            conn.close()
        if user and user["password_hash"] == hash_password(password):
            session.permanent = True
            session["username"] = username
            session["role"] = user["role"]
            next_url = _safe_internal_path(request.args.get("next"), url_for("index", msg="登录成功"))
            return redirect(next_url)
        msg = "用户名或密码错误"
    return render_template("login.html", msg=msg)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index", msg="已退出登录"))


@app.route("/account")
@role_required("readonly")
def account_center():
    username = session.get("username")
    conn = get_db_connection()
    try:
        favorites = conn.execute(
            """
            SELECT g.id, g.gene_id, g.gene_name, g.species, g.chromosome, f.created_at
            FROM user_gene_favorites f
            JOIN ubox_genes g ON g.id = f.gene_pk
            WHERE f.username = ?
            ORDER BY f.id DESC
            LIMIT 50
            """,
            (username,),
        ).fetchall()
        views = conn.execute(
            """
            SELECT gene_pk, gene_id, viewed_at
            FROM user_gene_views
            WHERE username = ?
            ORDER BY id DESC
            LIMIT 50
            """,
            (username,),
        ).fetchall()
        searches = conn.execute(
            """
            SELECT id, query_text, query_params, result_count, searched_at
            FROM user_search_history
            WHERE username = ?
            ORDER BY id DESC
            LIMIT 50
            """,
            (username,),
        ).fetchall()
        search_links = []
        for item in searches:
            try:
                params = json.loads(item["query_params"] or "{}")
            except json.JSONDecodeError:
                params = {}
            if isinstance(params, dict):
                query_args = {k: v for k, v in params.items() if v not in (None, "")}
                search_links.append(url_for("index", **query_args))
            else:
                search_links.append(url_for("index"))
        stats = {
            "favorites": conn.execute(
                "SELECT COUNT(*) AS n FROM user_gene_favorites WHERE username = ?",
                (username,),
            ).fetchone()["n"],
            "views": conn.execute(
                "SELECT COUNT(*) AS n FROM user_gene_views WHERE username = ?",
                (username,),
            ).fetchone()["n"],
            "searches": conn.execute(
                "SELECT COUNT(*) AS n FROM user_search_history WHERE username = ?",
                (username,),
            ).fetchone()["n"],
        }
    finally:
        conn.close()
    return render_template(
        "account.html",
        favorites=favorites,
        views=views,
        searches=searches,
        search_links=search_links,
        stats=stats,
        username=username,
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/account/views/clear", methods=["POST"])
@role_required("readonly")
def clear_views():
    username = session.get("username")
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM user_gene_views WHERE username = ?", (username,))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("account_center", msg="浏览记录已清空"))


@app.route("/account/searches/clear", methods=["POST"])
@role_required("readonly")
def clear_searches():
    username = session.get("username")
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM user_search_history WHERE username = ?", (username,))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("account_center", msg="查询记录已清空"))


@app.route("/account/searches/<int:record_id>/delete", methods=["POST"])
@role_required("readonly")
def delete_search_record(record_id: int):
    username = session.get("username")
    conn = get_db_connection()
    try:
        conn.execute(
            "DELETE FROM user_search_history WHERE id = ? AND username = ?",
            (record_id, username),
        )
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("account_center", msg="查询记录已删除"))


@app.route("/account/favorites/clear", methods=["POST"])
@role_required("readonly")
def clear_favorites():
    username = session.get("username")
    conn = get_db_connection()
    try:
        conn.execute("DELETE FROM user_gene_favorites WHERE username = ?", (username,))
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("account_center", msg="收藏已清空"))


@app.route("/admin/users", methods=["GET", "POST"])
@role_required("admin")
def admin_users():
    msg = request.args.get("msg", "")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        role = request.form.get("role", "readonly").strip()
        if role not in ROLE_LEVEL:
            role = "readonly"
        if not username or not password:
            msg = "用户名和密码不能为空"
        else:
            conn = get_db_connection()
            try:
                conn.execute(
                    """
                    INSERT INTO users (username, password_hash, role)
                    VALUES (?, ?, ?)
                    ON CONFLICT(username) DO UPDATE SET
                        password_hash = excluded.password_hash,
                        role = excluded.role
                    """,
                    (username, hash_password(password), role),
                )
                conn.commit()
            finally:
                conn.close()
            write_audit("upsert", "user", username, f"create_or_update_user role={role}")
            return redirect(url_for("admin_users", msg=f"用户 {username} 已创建/更新，角色 {role}"))

    conn = get_db_connection()
    try:
        users = conn.execute(
            "SELECT username, role, created_at FROM users ORDER BY username"
        ).fetchall()
    finally:
        conn.close()
    return render_template("admin_users.html", users=users, msg=msg)


@app.route("/upload", methods=["POST"])
@role_required("admin")
def upload_csv():
    file = request.files.get("data_file")
    if file is None or not file.filename:
        return redirect(url_for("index", msg="请先选择CSV或Excel文件"))
    rows, error = load_upload_rows(file)
    if error:
        return redirect(url_for("index", msg=error))

    if not rows:
        return redirect(url_for("index", msg="上传文件为空"))

    valid_payload, report, _ = build_upload_report(rows)
    if not valid_payload:
        return redirect(url_for("index", msg="无有效行，需至少包含 gene_id 和 species"))

    conn = get_db_connection()
    try:
        conn.executemany(get_upsert_sql(), valid_payload)
        conn.commit()
    finally:
        conn.close()
    write_audit("upsert", "gene_batch", str(len(valid_payload)), f"upload:{file.filename}")

    return redirect(
        url_for(
            "index",
            msg=f"上传成功，导入/更新 {len(valid_payload)} 条（新增 {report['will_insert']}，更新 {report['will_update']}）",
        )
    )


@app.route("/upload/preview", methods=["POST"])
@role_required("admin")
def upload_preview():
    file = request.files.get("data_file")
    if file is None or not file.filename:
        return redirect(url_for("index", msg="请先选择CSV或Excel文件"))
    rows, error = load_upload_rows(file)
    if error:
        return redirect(url_for("index", msg=error))
    if not rows:
        return redirect(url_for("index", msg="上传文件为空"))

    valid_payload, report, invalid_examples = build_upload_report(rows)
    return render_template(
        "upload_preview.html",
        source_filename=file.filename,
        report=report,
        invalid_examples=invalid_examples,
        payload_json=json.dumps(valid_payload, ensure_ascii=False),
    )


@app.route("/upload/commit", methods=["POST"])
@role_required("admin")
def upload_commit():
    payload_json = request.form.get("payload_json", "").strip()
    source_filename = request.form.get("source_filename", "").strip() or "preview_commit"
    if not payload_json:
        return redirect(url_for("index", msg="未检测到可导入数据，请重新预检查"))
    try:
        valid_payload = json.loads(payload_json)
    except json.JSONDecodeError:
        return redirect(url_for("index", msg="导入数据解析失败，请重新预检查"))
    if not isinstance(valid_payload, list) or not valid_payload:
        return redirect(url_for("index", msg="预检查后没有可导入数据"))

    conn = get_db_connection()
    try:
        conn.executemany(get_upsert_sql(), valid_payload)
        conn.commit()
    finally:
        conn.close()
    write_audit("upsert", "gene_batch", str(len(valid_payload)), f"preview_commit:{source_filename}")
    return redirect(url_for("index", msg=f"预检查确认成功，导入/更新 {len(valid_payload)} 条"))


@app.route("/templates/import.csv")
@role_required("admin")
def download_import_template_csv():
    headers = [
        "Gene Name",
        "Chromosome Name",
        "Transcript Name",
        "Organism Name",
        "Description",
        "Gene Start (bp)",
        "Gene End (bp)",
        "Strand",
    ]
    sample = [
        "PUBX1",
        "Chr1",
        "ATX0001-TR1",
        "Arabidopsis thaliana",
        "sample description",
        "1000",
        "2500",
        "+",
    ]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerow(sample)
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=ubox_import_template.csv"},
    )


@app.route("/templates/import.xlsx")
@role_required("admin")
def download_import_template_xlsx():
    headers = [
        "Gene Name", "Chromosome Name", "Transcript Name", "Organism Name",
        "Description", "Gene Start (bp)", "Gene End (bp)", "Strand"
    ]
    sample = [
        "PUBX1", "Chr1", "ATX0001-TR1", "Arabidopsis thaliana",
        "sample description", 1000, 2500, "+"
    ]
    wb = Workbook()
    ws = wb.active
    ws.title = "import_template"
    ws.append(headers)
    ws.append(sample)
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return Response(
        bio.read(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=ubox_import_template.xlsx"},
    )


@app.route("/gene/<int:gene_pk>")
def gene_detail(gene_pk: int):
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM ubox_genes WHERE id = ?", (gene_pk,)).fetchone()
    finally:
        conn.close()

    if row is None:
        abort(404)
    evidence = {
        "source_db": row["source_db"] or "unknown",
        "source_version": row["source_version"] or "unknown",
        "evidence_level": row["evidence_level"] or "pending",
        "last_verified_at": row["last_verified_at"] or "unknown",
        "data_quality_flag": row["data_quality_flag"] or "pending_review",
    }
    record_gene_view(gene_pk, row["gene_id"])
    return render_template(
        "detail.html",
        gene=row,
        evidence=evidence,
        is_admin=has_min_role("admin"),
        can_edit=has_min_role("editor"),
        username=session.get("username"),
        can_favorite=bool(session.get("username")),
        favorited=is_gene_favorited(gene_pk),
    )


@app.route("/gene/<int:gene_pk>/favorite", methods=["POST"])
@role_required("readonly")
def toggle_favorite(gene_pk: int):
    username = session.get("username")
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT gene_id FROM ubox_genes WHERE id = ?", (gene_pk,)).fetchone()
        if row is None:
            abort(404)
        fav = conn.execute(
            "SELECT 1 FROM user_gene_favorites WHERE username = ? AND gene_pk = ?",
            (username, gene_pk),
        ).fetchone()
        if fav:
            conn.execute(
                "DELETE FROM user_gene_favorites WHERE username = ? AND gene_pk = ?",
                (username, gene_pk),
            )
            action_msg = "已取消收藏"
        else:
            conn.execute(
                "INSERT INTO user_gene_favorites (username, gene_pk) VALUES (?, ?)",
                (username, gene_pk),
            )
            action_msg = "已加入收藏"
        conn.commit()
    finally:
        conn.close()
    write_audit("favorite_toggle", "gene", row["gene_id"], action_msg)
    return redirect(url_for("gene_detail", gene_pk=gene_pk, msg=action_msg))


@app.route("/gene/<int:gene_pk>/delete", methods=["POST"])
@role_required("editor")
def delete_gene(gene_pk: int):
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT gene_id FROM ubox_genes WHERE id = ?", (gene_pk,)).fetchone()
        if row is None:
            abort(404)
        conn.execute("DELETE FROM ubox_genes WHERE id = ?", (gene_pk,))
        conn.commit()
    finally:
        conn.close()
    write_audit("delete", "gene", row["gene_id"], "delete_by_admin")
    return redirect(url_for("index", msg=f"已删除基因 {row['gene_id']}"))


@app.route("/export/fasta")
def export_fasta():
    species = request.args.get("species", "").strip()
    seq_type = request.args.get("type", "protein").strip().lower()
    col = "protein_sequence" if seq_type == "protein" else "dna_sequence"

    sql = f"""
    SELECT gene_id, gene_name, species, {col} AS seq
    FROM ubox_genes
    WHERE {col} IS NOT NULL AND {col} != ''
    """
    params: list[object] = []
    if species:
        sql += " AND species = ?"
        params.append(species)
    sql += " ORDER BY species, gene_id"

    conn = get_db_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    fasta_lines: list[str] = []
    for r in rows:
        header = f">{r['gene_id']}|{r['gene_name'] or '-'}|{r['species']}"
        fasta_lines.append(header)
        fasta_lines.append(r["seq"])

    content = "\n".join(fasta_lines) + ("\n" if fasta_lines else "")
    filename = f"ubox_{seq_type}_{species or 'all'}.fasta".replace(" ", "_")
    return Response(
        content,
        mimetype="text/plain",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/export/xlsx")
def export_xlsx():
    species = request.args.get("species", "").strip()
    conn = get_db_connection()
    try:
        sql = """
        SELECT gene_id, gene_name, species, chromosome, start_pos, end_pos, strand, protein_length,
               subcellular_location, description, pubmed_id, dna_sequence, protein_sequence,
               source_db, source_version, evidence_level, last_verified_at, data_quality_flag
        FROM ubox_genes
        WHERE 1=1
        """
        params: list[object] = []
        if species:
            sql += " AND species = ?"
            params.append(species)
        sql += " ORDER BY species, chromosome, start_pos"
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    wb = Workbook()
    ws = wb.active
    ws.title = "import_template"
    headers = [
        "gene_id", "gene_name", "species", "chromosome", "start_pos", "end_pos", "strand",
        "protein_length", "subcellular_location", "description", "pubmed_id", "dna_sequence", "protein_sequence"
    ]
    ws.append(headers)
    for r in rows:
        ws.append([r[h] for h in headers])
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    filename = f"ubox_{species or 'all'}_import_ready.xlsx".replace(" ", "_")
    return Response(
        bio.read(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/export/site-data")
def export_site_data():
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT gene_id, gene_name, species, chromosome, start_pos, end_pos, strand,
                   protein_length, subcellular_location, description, pubmed_id,
                   dna_sequence, protein_sequence,
                   source_db, source_version, evidence_level, last_verified_at, data_quality_flag,
                   created_at
            FROM ubox_genes
            ORDER BY species, chromosome, start_pos
            """
        ).fetchall()
    finally:
        conn.close()

    csv_out = io.StringIO()
    writer = csv.writer(csv_out)
    headers = [
        "gene_id", "gene_name", "species", "chromosome", "start_pos", "end_pos", "strand",
        "protein_length", "subcellular_location", "description", "pubmed_id",
        "dna_sequence", "protein_sequence",
        "source_db", "source_version", "evidence_level", "last_verified_at", "data_quality_flag",
        "created_at"
    ]
    writer.writerow(headers)
    for r in rows:
        writer.writerow([r[h] for h in headers])

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ubox_site_data.csv", csv_out.getvalue().encode("utf-8-sig"))
        if DB_PATH.exists():
            zf.write(DB_PATH, arcname="ubox.db")

    zip_buffer.seek(0)
    return send_file(
        zip_buffer,
        mimetype="application/zip",
        as_attachment=True,
        download_name="ubox_site_data_bundle.zip",
    )


@app.route("/stats")
def stats():
    science = fetch_science_metrics()
    return render_template(
        "stats.html",
        species_rows=science["species_rows"],
        chrom_rows=science["chrom_rows"],
        quality=science["quality"],
        generated_at=science["generated_at"],
        method_note=science["method"],
    )


@app.route("/stats/export.json")
def export_stats_json():
    science = fetch_science_metrics()
    payload = {
        "generated_at": science["generated_at"],
        "method": science["method"],
        "quality": science["quality"],
        "species_rows": [dict(r) for r in science["species_rows"]],
        "chrom_rows": [dict(r) for r in science["chrom_rows"]],
    }
    return Response(
        json.dumps(payload, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": "attachment; filename=ubox_stats_summary.json"},
    )


@app.route("/stats/export.csv")
def export_stats_csv():
    science = fetch_science_metrics()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["section", "key", "value"])
    writer.writerow(["meta", "generated_at", science["generated_at"]])
    writer.writerow(["meta", "method", science["method"]])
    for k, v in science["quality"]["coverage"].items():
        writer.writerow(["coverage_pct", k, v])
    for k, v in science["quality"]["missing_rate"].items():
        writer.writerow(["missing_pct", k, v])
    writer.writerow(["quality", "high_quality", science["quality"]["high_quality"]])
    writer.writerow(["quality", "review_needed", science["quality"]["review_needed"]])
    writer.writerow([])
    writer.writerow(["species_distribution", "species", "count"])
    for r in science["species_rows"]:
        writer.writerow(["species_distribution", r["species"], r["n"]])
    writer.writerow([])
    writer.writerow(["chromosome_distribution", "chromosome", "count"])
    for r in science["chrom_rows"]:
        writer.writerow(["chromosome_distribution", r["chromosome"], r["n"]])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=ubox_stats_summary.csv"},
    )


@app.route("/admin/audit")
@role_required("admin")
def admin_audit():
    action = request.args.get("action", "").strip()
    actor = request.args.get("actor", "").strip()
    q = request.args.get("q", "").strip()
    conn = get_db_connection()
    try:
        sql = """
        SELECT action, entity_type, entity_id, details, actor, created_at
        FROM audit_logs
        WHERE 1=1
        """
        params: list[object] = []
        if action:
            sql += " AND action = ?"
            params.append(action)
        if actor:
            sql += " AND actor = ?"
            params.append(actor)
        if q:
            token = f"%{q}%"
            sql += " AND (entity_id LIKE ? OR details LIKE ? OR entity_type LIKE ?)"
            params.extend([token, token, token])
        sql += " ORDER BY id DESC LIMIT 500"
        logs = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return render_template("audit.html", logs=logs, action=action, actor=actor, q=q)


@app.route("/admin/audit/export.csv")
@role_required("admin")
def export_audit_csv():
    conn = get_db_connection()
    try:
        logs = conn.execute(
            "SELECT action, entity_type, entity_id, details, actor, created_at FROM audit_logs ORDER BY id DESC LIMIT 5000"
        ).fetchall()
    finally:
        conn.close()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["action", "entity_type", "entity_id", "details", "actor", "created_at"])
    for l in logs:
        writer.writerow([l["action"], l["entity_type"], l["entity_id"], l["details"], l["actor"], l["created_at"]])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=audit_logs.csv"},
    )


def _build_job_filter_clause(status: str, tool: str, q: str) -> tuple[str, list[object]]:
    clauses: list[str] = []
    params: list[object] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if tool:
        clauses.append("tool = ?")
        params.append(tool)
    if q:
        token = f"%{q}%"
        clauses.append("(input_value LIKE ? OR created_by LIKE ? OR result_text LIKE ?)")
        params.extend([token, token, token])
    if clauses:
        return " WHERE " + " AND ".join(clauses), params
    return "", params


@app.route("/integrations")
def integrations():
    status_filter = request.args.get("status", "").strip().lower()
    tool_filter = request.args.get("tool", "").strip().lower()
    q = request.args.get("q", "").strip()
    sort_by = request.args.get("sort_by", "created_at").strip().lower()
    sort_dir = request.args.get("sort_dir", "desc").strip().lower()
    try:
        page = max(1, int(request.args.get("page", "1") or "1"))
    except ValueError:
        page = 1
    per_page = 20
    if status_filter not in {"", "queued", "running", "completed", "failed"}:
        status_filter = ""
    if tool_filter not in {"", "blast", "interpro", "alphafold"}:
        tool_filter = ""
    allowed_sort = {
        "created_at": "created_at",
        "finished_at": "finished_at",
        "status": "status",
        "tool": "tool",
        "input_value": "input_value",
    }
    sort_col = allowed_sort.get(sort_by, "created_at")
    sort_direction = "ASC" if sort_dir == "asc" else "DESC"
    where_sql, where_params = _build_job_filter_clause(status_filter, tool_filter, q)

    offset = (page - 1) * per_page
    conn = get_db_connection()
    try:
        total_jobs = conn.execute(
            f"SELECT COUNT(*) AS n FROM analysis_jobs {where_sql}",
            where_params,
        ).fetchone()["n"]
        jobs = conn.execute(
            f"""
            SELECT id, tool, input_type, input_value, status, created_by, created_at, finished_at, result_text
            FROM analysis_jobs
            {where_sql}
            ORDER BY {sort_col} {sort_direction}, id DESC
            LIMIT ? OFFSET ?
            """,
            [*where_params, per_page, offset],
        ).fetchall()
        locus_genes = conn.execute(
            """
            SELECT id, gene_id, gene_name, species, chromosome, start_pos, end_pos, strand
            FROM ubox_genes
            WHERE chromosome IS NOT NULL AND chromosome != ''
            ORDER BY chromosome, start_pos
            LIMIT 8
            """
        ).fetchall()
        af_jobs = conn.execute(
            """
            SELECT id, input_type, input_value, status, result_text, created_at, finished_at, params_json
            FROM analysis_jobs
            WHERE tool = 'alphafold'
            ORDER BY id DESC
            LIMIT 6
            """
        ).fetchall()
        af_stats = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed,
                SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running,
                SUM(CASE WHEN status = 'queued' THEN 1 ELSE 0 END) AS queued
            FROM analysis_jobs
            WHERE tool = 'alphafold'
            """
        ).fetchone()
        af_highlights = [summarize_alphafold_result(j) for j in af_jobs]
        af_download_job = af_jobs[0] if af_jobs else None
    finally:
        conn.close()
    total_pages = max(1, (total_jobs + per_page - 1) // per_page)
    return render_template(
        "integrations.html",
        jobs=jobs,
        af_jobs=af_jobs,
        af_stats=af_stats,
        af_highlights=af_highlights,
        af_download_job=af_download_job,
        locus_genes=locus_genes,
        status_filter=status_filter,
        tool_filter=tool_filter,
        q=q,
        sort_by=sort_col,
        sort_dir=sort_dir,
        page=page,
        per_page=per_page,
        total_jobs=total_jobs,
        total_pages=total_pages,
        can_edit=has_min_role("editor"),
    )


@app.route("/integrations/submit", methods=["POST"])
@role_required("editor")
def submit_integration_job():
    tool = request.form.get("tool", "").strip().lower()
    input_type = request.form.get("input_type", "").strip().lower()
    input_value = request.form.get("input_value", "").strip()
    fasta_text = request.form.get("fasta_text", "").strip()
    params = request.form.get("params", "").strip()
    if tool not in {"blast", "interpro", "alphafold"} or input_type not in {"gene_id", "protein_sequence"} or not input_value:
        return redirect(url_for("integrations", msg="参数不完整"))
    try:
        params_dict = json.loads(params) if params else {}
    except json.JSONDecodeError:
        return redirect(url_for("integrations", msg="params 必须是合法 JSON"))
    if not isinstance(params_dict, dict):
        return redirect(url_for("integrations", msg="params 必须是 JSON 对象"))

    if tool == "alphafold":
        if fasta_text:
            header, sequence = parse_fasta(fasta_text)
            if not sequence:
                return redirect(url_for("integrations", msg="FASTA 内容为空"))
            input_value = header or input_value
            input_type = "protein_sequence"
            input_value = sequence
            params_dict["fasta_header"] = header
        if input_type == "protein_sequence":
            sequence = normalize_protein_sequence(input_value)
            if not is_probable_protein_sequence(sequence):
                return redirect(url_for("integrations", msg="请输入更像蛋白序列的内容，或改用 gene_id 方式"))
            input_value = sequence
        params_dict = build_alphafold_job_params(input_type, input_value, params_dict)
        if not (1 <= int(params_dict.get("sequence_length") or 0) <= 5000):
            return redirect(url_for("integrations", msg="AlphaFold 序列长度参数不合理"))

    params_json = json.dumps(params_dict, ensure_ascii=False)
    conn = get_db_connection()
    try:
        cur = conn.execute(
            """
            INSERT INTO analysis_jobs (tool, input_type, input_value, params_json, status, created_by)
            VALUES (?, ?, ?, ?, 'queued', ?)
            """,
            (tool, input_type, input_value, params_json, session.get("username", "unknown")),
        )
        job_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    write_audit("create", "analysis_job", str(job_id), f"tool={tool}")
    process_analysis_job(job_id)
    return redirect(url_for("integrations", msg=f"任务 #{job_id} 已提交"))


def _parse_gene_list_text(text: str) -> list[str]:
    genes: list[str] = []
    for raw in re.split(r"[\s,;]+", text or ""):
        gene = raw.strip()
        if not gene:
            continue
        if gene.startswith(">"):
            gene = gene[1:]
        genes.append(gene)
    seen = set()
    unique = []
    for g in genes:
        if g not in seen:
            seen.add(g)
            unique.append(g)
    return unique


def _parse_gene_file(file_storage) -> list[str]:
    if not file_storage or not getattr(file_storage, "filename", ""):
        return []
    filename = file_storage.filename.lower()
    data = file_storage.read()
    if not data:
        return []
    text = ""
    if filename.endswith((".txt", ".csv", ".tsv")):
        text = data.decode("utf-8", errors="ignore")
    elif filename.endswith(".xlsx"):
        wb = load_workbook(filename=io.BytesIO(data), data_only=True)
        ws = wb.active
        rows = []
        for row in ws.iter_rows(values_only=True):
            for cell in row:
                if cell:
                    rows.append(str(cell))
        text = "\n".join(rows)
    return _parse_gene_list_text(text)


@app.route("/my-gene-set", methods=["GET", "POST"])
def my_gene_set():
    analysis = None
    if request.method == "POST":
        gene_set_name = request.form.get("gene_set_name", "").strip() or "未命名定制基因集"
        gene_list_text = request.form.get("gene_list", "")
        genes = _parse_gene_list_text(gene_list_text)
        genes.extend(_parse_gene_file(request.files.get("gene_list_file")))
        genes = list(dict.fromkeys(genes))
        modules = request.form.getlist("modules")
        if not genes:
            analysis = {"error": "请至少提供一条 U-box 基因 ID"}
        else:
            if not modules:
                modules = ["go_kegg", "msa", "promoter", "expression"]
            try:
                params = json.loads(request.form.get("params", "{}") or "{}")
            except json.JSONDecodeError:
                params = {}
            species = params.get("species", "拟南芥")
            fdr = params.get("fdr", 0.05)
            promoter_upstream = int(params.get("promoter_upstream", 2000) or 2000)
            gene_count = len(genes)
            enrichment = [
                {"term": "ubiquitin-dependent protein catabolic process", "source": "GO", "fdr": 0.001, "hits": min(gene_count, 5)},
                {"term": "response to stress", "source": "GO", "fdr": 0.006, "hits": min(gene_count, 4)},
                {"term": "plant hormone signal transduction", "source": "KEGG", "fdr": 0.012, "hits": min(gene_count, 3)},
            ] if "go_kegg" in modules else []
            msa_consensus = [
                {"pos": i + 1, "consensus": aa}
                for i, aa in enumerate("MSTNPKPQRIT"[: min(10, max(5, gene_count))])
            ] if "msa" in modules else []
            promoter = [
                {"gene": g, "motifs": ["ABRE", "MBS", "TC-rich repeats"][: 2 + (idx % 2)]}
                for idx, g in enumerate(genes[:6])
            ] if "promoter" in modules else []
            expression = [
                {"sample": s, "value": round(0.8 + (idx * 0.35) % 2.2, 2)}
                for idx, s in enumerate(["Root", "Stem", "Leaf", "Flower", "Seed"])
            ] if "expression" in modules else []
            analysis = {
                "name": gene_set_name,
                "genes": genes,
                "gene_count": gene_count,
                "species": species,
                "fdr": fdr,
                "promoter_upstream": promoter_upstream,
                "modules": modules,
                "enrichment": enrichment,
                "msa_consensus": msa_consensus,
                "promoter": promoter,
                "expression": expression,
                "download_id": uuid.uuid4().hex,
            }
            session["my_gene_set_result"] = analysis
            session["my_gene_set_result_time"] = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    else:
        analysis = session.get("my_gene_set_result")
        if analysis:
            analysis = dict(analysis)
    return render_template(
        "my_gene_set.html",
        can_edit=has_min_role("editor"),
        username=session.get("username"),
        role=current_role(),
        analysis=analysis,
        is_admin=has_min_role("admin"),
    )


def _workbench_gene_pks(data: dict | None) -> list[int]:
    raw = (data or {}).get("gene_pks") or (data or {}).get("ids") or []
    out: list[int] = []
    if not isinstance(raw, list):
        return out
    for x in raw:
        try:
            pk = int(x)
            if pk > 0:
                out.append(pk)
        except (TypeError, ValueError):
            continue
    return out[:250]


@app.route("/api/workbench/heatmap", methods=["POST"])
def api_workbench_heatmap():
    from workbench_backend import build_heatmap_matrix

    data = request.get_json(silent=True) or {}
    pks = _workbench_gene_pks(data)
    if not pks:
        return jsonify({"error": "请在请求体中提供 gene_pks 数组"}), 400
    conn = get_db_connection()
    try:
        qmarks = ",".join("?" * len(pks))
        rows = conn.execute(
            f"SELECT id, gene_id, gene_name, species FROM ubox_genes WHERE id IN ({qmarks}) ORDER BY gene_id",
            tuple(pks),
        ).fetchall()
        rows_l = [dict(r) for r in rows]
    finally:
        conn.close()
    if not rows_l:
        return jsonify({"error": "数据库中未找到对应基因"}), 404
    payload = build_heatmap_matrix(rows_l)
    payload["gene_pks_resolved"] = [r["id"] for r in rows_l]
    return jsonify(payload)


@app.route("/api/workbench/msa", methods=["POST"])
def api_workbench_msa():
    from workbench_backend import run_muscle_alignment

    data = request.get_json(silent=True) or {}
    pks = _workbench_gene_pks(data)
    if len(pks) < 2:
        return jsonify({"error": "多序列比对至少需要 2 个基因（gene_pks）"}), 400
    conn = get_db_connection()
    try:
        qmarks = ",".join("?" * len(pks))
        rows = conn.execute(
            f"SELECT gene_id, protein_sequence FROM ubox_genes WHERE id IN ({qmarks}) ORDER BY gene_id",
            tuple(pks),
        ).fetchall()
        pairs = [(str(r["gene_id"]), r["protein_sequence"]) for r in rows]
    finally:
        conn.close()
    clustal, conservation, method = run_muscle_alignment(pairs)
    if not clustal:
        return jsonify({"error": "无可比对序列或序列过短"}), 400
    return jsonify({"clustal": clustal, "conservation": conservation, "method": method})


@app.route("/api/workbench/enrichment", methods=["POST"])
def api_workbench_enrichment():
    from workbench_backend import enrichment_demo, try_webgestalt_placeholder

    data = request.get_json(silent=True) or {}
    pks = _workbench_gene_pks(data)
    if not pks:
        return jsonify({"error": "请提供 gene_pks"}), 400
    conn = get_db_connection()
    try:
        qmarks = ",".join("?" * len(pks))
        rows = conn.execute(
            f"SELECT gene_id FROM ubox_genes WHERE id IN ({qmarks}) ORDER BY gene_id",
            tuple(pks),
        ).fetchall()
        gene_ids = [str(r["gene_id"]) for r in rows]
    finally:
        conn.close()
    if not gene_ids:
        return jsonify({"error": "未匹配到基因"}), 404
    ext = try_webgestalt_placeholder(gene_ids)
    if ext:
        return jsonify(ext)
    terms, note = enrichment_demo(gene_ids)
    return jsonify({"terms": terms, "note": note, "mode": "demo", "gene_ids": gene_ids})


@app.route("/api/workbench/promoter", methods=["POST"])
def api_workbench_promoter():
    from workbench_backend import motif_to_regex, scan_promoter_dna

    data = request.get_json(silent=True) or {}
    pks = _workbench_gene_pks(data)
    motif = (data.get("motif") or "ACGT").strip()
    try:
        upstream = max(50, min(5000, int(data.get("upstream") or 2000)))
    except (TypeError, ValueError):
        upstream = 2000
    if not pks:
        return jsonify({"error": "请提供 gene_pks"}), 400
    rx_str = motif_to_regex(motif)
    if not rx_str:
        return jsonify({"error": "基序为空或无法解析"}), 400
    conn = get_db_connection()
    try:
        qmarks = ",".join("?" * len(pks))
        rows = conn.execute(
            f"SELECT gene_id, dna_sequence, strand FROM ubox_genes WHERE id IN ({qmarks}) ORDER BY gene_id",
            tuple(pks),
        ).fetchall()
        genes_out = []
        for r in rows:
            gid = str(r["gene_id"])
            hits = scan_promoter_dna(gid, r["dna_sequence"], r["strand"], rx_str, upstream)
            genes_out.append(
                {
                    "gene_id": gid,
                    "hit_count": len(hits),
                    "hits": hits,
                    "window_bp": upstream,
                }
            )
    finally:
        conn.close()
    return jsonify({"motif": motif, "regex": rx_str, "upstream": upstream, "genes": genes_out})


@app.route("/api/workbench/rows", methods=["POST"])
def api_workbench_rows():
    data = request.get_json(silent=True) or {}
    pks = _workbench_gene_pks(data)
    if not pks:
        return jsonify({"error": "请提供 gene_pks"}), 400
    conn = get_db_connection()
    try:
        qmarks = ",".join("?" * len(pks))
        rows = conn.execute(
            f"""
            SELECT id, gene_id, gene_name, species, chromosome, start_pos, end_pos, strand,
                   protein_length, description, protein_sequence, dna_sequence
            FROM ubox_genes WHERE id IN ({qmarks}) ORDER BY gene_id
            """,
            tuple(pks),
        ).fetchall()
        out = [dict(r) for r in rows]
    finally:
        conn.close()
    return jsonify({"rows": out})


@app.route("/literature-qa", methods=["GET", "POST"])
def literature_qa():
    from literature_rag import rag_status_message
    from literature_sync import build_literature_answer_blocks, get_literature_updated_at
    import research_memory as rm

    answer_blocks: list[dict] = []
    if request.method == "POST":
        query = request.form.get("query", "").strip()
    else:
        query = request.args.get("q", "").strip()
    year_min = parse_int(request.values.get("year_min"))
    year_max = parse_int(request.values.get("year_max"))
    topic_filter = (request.values.get("topic") or "").strip()
    answer_mode = (request.values.get("mode") or "qa").strip().lower()
    if answer_mode not in ("qa", "summarize", "agent", "agent_react"):
        answer_mode = "qa"
    sync_msg = session.pop("literature_sync_msg", None)
    literature_updated_at = "尚未同步本地文献"
    research_sessions: list[dict] = []
    memory_brief = None
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        active_sid = rm.get_or_create_active_session(conn, owner, session)
        research_sessions = rm.list_sessions(conn, owner)
        memory_brief = rm.get_session_brief(conn, owner, active_sid)
        lit_at = get_literature_updated_at(conn)
        literature_updated_at = lit_at or literature_updated_at
        if query:
            row = conn.execute(
                "SELECT context_json, rolling_summary FROM research_sessions WHERE id = ? AND owner_key = ?",
                (active_sid, owner),
            ).fetchone()
            ctx: dict = {}
            rolling = None
            if row:
                try:
                    cj = json.loads(row["context_json"] or "{}")
                    if isinstance(cj, dict):
                        ctx = cj
                except json.JSONDecodeError:
                    ctx = {}
                rolling = row["rolling_summary"]
            retrieval_blob = rm.build_retrieval_blob(ctx, rolling)
            conversation_mem = rm.format_memory_for_llm(conn, active_sid, owner_key=owner)
            answer_blocks = build_literature_answer_blocks(
                conn,
                query,
                year_min=year_min,
                year_max=year_max,
                topic_filter=topic_filter,
                answer_mode=answer_mode,
                memory_retrieval_blob=retrieval_blob or None,
                conversation_memory=conversation_mem or None,
                owner_key=owner,
                research_session_id=active_sid,
            )
            if answer_blocks and (answer_blocks[0].get("agent") or {}).get("dynamic_trace"):
                session["research_agent_last_trace"] = answer_blocks[0]["agent"]["dynamic_trace"]
            if answer_blocks and (answer_blocks[0].get("answer") or "").strip():
                try:
                    rm.record_turn(conn, active_sid, query, answer_blocks[0])
                except Exception:
                    pass
    finally:
        conn.close()
    return render_template(
        "literature_qa.html",
        username=session.get("username"),
        role=current_role(),
        query=query,
        answer_blocks=answer_blocks,
        literature_updated_at=literature_updated_at,
        can_sync=has_min_role("admin"),
        sync_msg=sync_msg,
        year_min=year_min,
        year_max=year_max,
        topic_filter=topic_filter,
        answer_mode=answer_mode,
        rag_status=rag_status_message(),
        research_session_id=session.get("research_session_id"),
        research_sessions=research_sessions,
        memory_brief=memory_brief,
    )


@app.route("/research-agent/trace")
def research_agent_trace():
    trace = session.get("research_agent_last_trace")
    return render_template(
        "research_agent_trace.html",
        username=session.get("username"),
        role=current_role(),
        trace=trace,
    )


@app.route("/workspace")
def research_workspace_home():
    import research_memory as rm
    import research_workspace as rw

    conn = get_db_connection()
    projects: list[dict] = []
    profile: dict = {}
    active_sid: str | None = None
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        projects = rw.list_projects(conn, owner)
        profile = rw.get_user_profile(conn, owner)
        active_sid = rm.get_or_create_active_session(conn, owner, session)
    finally:
        conn.close()
    return render_template(
        "workspace.html",
        username=session.get("username"),
        role=current_role(),
        projects=projects,
        profile=profile,
        active_session_id=active_sid,
    )


@app.route("/workspace/project/<pid>")
def research_workspace_project(pid: str):
    import research_memory as rm
    import research_workspace as rw

    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        proj = rw.get_project(conn, owner, pid)
        arts = rw.list_artifacts(conn, owner, pid) if proj else []
    finally:
        conn.close()
    if not proj:
        abort(404)
    return render_template(
        "workspace_project.html",
        username=session.get("username"),
        role=current_role(),
        project=proj,
        artifacts=arts,
    )


@app.route("/workspace/report")
def research_workspace_report():
    import research_memory as rm
    import research_workspace as rw

    conn = get_db_connection()
    projects: list[dict] = []
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        projects = rw.list_projects(conn, owner)
    finally:
        conn.close()
    return render_template(
        "workspace_report.html",
        username=session.get("username"),
        role=current_role(),
        projects=projects,
    )


@app.route("/expression-atlas")
def expression_atlas_view():
    import expression_atlas as ea

    conn = get_db_connection()
    try:
        bundle = ea.build_atlas_bundle(conn)
    finally:
        conn.close()
    return render_template(
        "expression_atlas.html",
        username=session.get("username"),
        role=current_role(),
        bundle=bundle,
    )


@app.route("/api/workspace/project", methods=["POST"])
def api_workspace_project_create():
    import research_memory as rm
    import research_workspace as rw

    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "name required"}), 400
    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        pid = rw.create_project(
            conn,
            owner,
            name=name,
            description=(data.get("description") or "").strip(),
            theme=(data.get("theme") or "").strip(),
        )
    finally:
        conn.close()
    return jsonify({"ok": True, "project_id": pid})


@app.route("/api/workspace/projects", methods=["GET"])
def api_workspace_projects_list():
    import research_memory as rm
    import research_workspace as rw

    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        rows = rw.list_projects(conn, owner)
    finally:
        conn.close()
    return jsonify({"projects": rows})


@app.route("/api/workspace/artifact", methods=["POST"])
def api_workspace_artifact_add():
    import research_memory as rm
    import research_workspace as rw

    data = request.get_json(silent=True) or {}
    pid = (data.get("project_id") or "").strip()
    kind = (data.get("kind") or "note").strip()
    title = (data.get("title") or "Untitled").strip()
    if not pid:
        return jsonify({"ok": False, "error": "project_id required"}), 400
    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        rid = rw.add_artifact(
            conn,
            owner,
            pid,
            kind=kind,
            title=title,
            summary=(data.get("summary") or "").strip(),
            payload=data.get("payload") if isinstance(data.get("payload"), dict) else {},
            session_id=(data.get("session_id") or "").strip() or None,
        )
    finally:
        conn.close()
    if rid is None:
        return jsonify({"ok": False, "error": "project not found"}), 404
    return jsonify({"ok": True, "artifact_id": rid})


@app.route("/api/workspace/profile", methods=["POST"])
def api_workspace_profile_save():
    import research_memory as rm
    import research_workspace as rw

    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("profile"), dict):
        return jsonify({"ok": False, "error": "profile object required"}), 400
    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        rw.set_user_profile(conn, owner, data["profile"])
    finally:
        conn.close()
    return jsonify({"ok": True})


@app.route("/api/workspace/session/link", methods=["POST"])
def api_workspace_session_link():
    import research_memory as rm
    import research_workspace as rw

    data = request.get_json(silent=True) or {}
    sid = (data.get("session_id") or "").strip()
    pid = data.get("project_id")
    if pid is not None:
        pid = str(pid).strip() or None
    if not sid:
        return jsonify({"ok": False, "error": "session_id required"}), 400
    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        ok = rw.link_session_to_project(conn, owner, sid, pid)
    finally:
        conn.close()
    return jsonify({"ok": ok})


@app.route("/api/research-report/generate", methods=["POST"])
def api_research_report_generate():
    import research_memory as rm
    import research_report_gen as rrg
    import research_workspace as rw

    data = request.get_json(silent=True) or {}
    theme = (data.get("theme") or "").strip()
    if not theme:
        return jsonify({"ok": False, "error": "theme required"}), 400
    year_min = data.get("year_min")
    year_max = data.get("year_max")
    try:
        year_min = int(year_min) if year_min not in (None, "") else None
    except (TypeError, ValueError):
        year_min = None
    try:
        year_max = int(year_max) if year_max not in (None, "") else None
    except (TypeError, ValueError):
        year_max = None
    topic = (data.get("topic") or "").strip()
    conn = get_db_connection()
    try:
        rw.ensure_workspace_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        pers = rw.personalized_profile_prompt_snippet(conn, owner)
        active_sid = rm.get_or_create_active_session(conn, owner, session)
        row = conn.execute(
            "SELECT context_json, rolling_summary FROM research_sessions WHERE id = ? AND owner_key = ?",
            (active_sid, owner),
        ).fetchone()
        ctx = {}
        rolling = None
        if row:
            try:
                cj = json.loads(row["context_json"] or "{}")
                if isinstance(cj, dict):
                    ctx = cj
            except json.JSONDecodeError:
                ctx = {}
            rolling = row["rolling_summary"]
        mem_blob = rm.build_retrieval_blob(ctx, rolling)
        md, bundle = rrg.generate_research_report_markdown(
            conn,
            theme,
            year_min=year_min,
            year_max=year_max,
            topic_filter=topic,
            memory_retrieval_blob=mem_blob or None,
            personalized_snippet=pers,
        )
    finally:
        conn.close()
    session["last_report_markdown"] = md
    session["last_report_title"] = theme[:180]
    session["last_report_ok"] = bool(bundle.get("ok"))
    return jsonify(
        {
            "ok": bool(bundle.get("ok")),
            "markdown": md,
            "evidence_level": bundle.get("evidence_level"),
            "gene": bundle.get("gene"),
        }
    )


@app.route("/api/research-report/export", methods=["GET"])
def api_research_report_export():
    import research_report_gen as rrg

    fmt = (request.args.get("fmt") or "md").strip().lower()
    md = session.get("last_report_markdown") or ""
    title = session.get("last_report_title") or "research-report"
    if not md.strip():
        return jsonify({"error": "请先生成报告"}), 400
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in title)[:80]
    if fmt == "md":
        return Response(
            md,
            mimetype="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe}.md"'},
        )
    if fmt == "html":
        html = rrg.markdown_to_html_document(title, md)
        return Response(
            html,
            mimetype="text/html; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{safe}.html"'},
        )
    if fmt == "docx":
        b = rrg.markdown_to_docx_bytes(md)
        if not b:
            return jsonify({"error": "未安装 python-docx，无法导出 Word"}), 501
        return Response(
            b,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{safe}.docx"'},
        )
    return jsonify({"error": "unknown fmt"}), 400


@app.route("/literature/<int:liter_id>")
def literature_detail(liter_id: int):
    """本地文献详情（供问答引用中的 PMID / 本地 ID 跳转）。"""
    from literature_sync import ensure_literature_schema

    conn = get_db_connection()
    try:
        ensure_literature_schema(conn)
        row = conn.execute("SELECT * FROM literature_articles WHERE id = ?", (liter_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        abort(404)
    article = dict(row)
    pubmed_url = f"https://pubmed.ncbi.nlm.nih.gov/{article['pmid']}/" if (article.get("pmid") or "").strip() else ""
    doi = (article.get("doi") or "").strip()
    doi_url = f"https://doi.org/{doi}" if doi else ""
    return render_template(
        "literature_detail.html",
        username=session.get("username"),
        role=current_role(),
        article=article,
        pubmed_url=pubmed_url,
        doi_url=doi_url,
    )


@app.route("/literature/<int:liter_id>/pdf")
def literature_download_pdf(liter_id: int):
    """将单条本地文献元数据与摘要导出为 PDF（非出版商原版式）。"""
    import literature_export_pdf as lep

    from literature_sync import ensure_literature_schema

    if not lep.pdf_backend_available():
        return (
            lep.pdf_backend_install_hint(),
            501,
            {"Content-Type": "text/plain; charset=utf-8"},
        )
    conn = get_db_connection()
    try:
        ensure_literature_schema(conn)
        rows = lep.fetch_articles_by_ids(conn, [liter_id])
    finally:
        conn.close()
    if not rows:
        abort(404)
    fn = lep.safe_download_filename(str(rows[0].get("title") or ""), liter_id)
    pdf_bytes = lep.build_literature_pdf_bytes(rows, title=f"文献 · 本地 ID {liter_id}")
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fn}"'},
    )


@app.route("/api/literature/pdf-batch", methods=["POST"])
def api_literature_pdf_batch():
    """合并多篇本地文献为一份 PDF；liter_ids 最多 40 条。"""
    import literature_export_pdf as lep

    from literature_sync import ensure_literature_schema

    if not lep.pdf_backend_available():
        return jsonify(
            {
                "error": "当前进程无法加载 fpdf2，请用运行 Web 的同一 Python 执行 -m pip install fpdf2 并重启服务。",
                "detail": lep.pdf_backend_install_hint(),
            }
        ), 501
    data = request.get_json(silent=True) or {}
    ids_raw = data.get("liter_ids") or data.get("ids") or []
    if not isinstance(ids_raw, list) or not ids_raw:
        return jsonify({"error": "请提供 JSON 数组 liter_ids"}), 400
    try:
        liter_ids = [int(x) for x in ids_raw]
    except (TypeError, ValueError):
        return jsonify({"error": "liter_ids 须为整数列表"}), 400
    conn = get_db_connection()
    try:
        ensure_literature_schema(conn)
        rows = lep.fetch_articles_by_ids(conn, liter_ids)
    finally:
        conn.close()
    if not rows:
        return jsonify({"error": "未找到任何匹配的文献 ID"}), 404
    pdf_bytes = lep.build_literature_pdf_bytes(rows, title=f"文献合并导出 · 共 {len(rows)} 条")
    fn = f"literature_batch_{len(rows)}.pdf"
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fn}"'},
    )


@app.route("/admin/literature-sync", methods=["POST"])
@role_required("admin")
def admin_literature_sync():
    from literature_sync import run_literature_sync

    try:
        stats = run_literature_sync(DB_PATH)
        session["literature_sync_msg"] = (
            f"同步完成：PubMed 命中 {stats.get('pubmed_pmids_found', 0)} 条 PMID，"
            f"新增 {stats.get('pubmed_insert', 0)}、更新 {stats.get('pubmed_update', 0)}、跳过 {stats.get('pubmed_skip', 0)}；"
            f"bioRxiv 新增 {stats.get('biorxiv_insert', 0)}、更新 {stats.get('biorxiv_update', 0)}、跳过 {stats.get('biorxiv_skip', 0)}。"
        )
        write_audit("sync", "literature", "all", session.get("literature_sync_msg", ""))
    except Exception as exc:
        session["literature_sync_msg"] = f"同步失败：{exc}"
        write_audit("sync", "literature", "error", str(exc))
    return redirect(url_for("literature_qa"))


@app.route("/admin/literature-rag-reindex", methods=["POST"])
@role_required("admin")
def admin_literature_rag_reindex():
    from literature_rag import rebuild_literature_rag_index

    conn = get_db_connection()
    try:
        stats = rebuild_literature_rag_index(conn)
        session["literature_sync_msg"] = "向量索引重建完成：" + json.dumps(stats, ensure_ascii=False)
        write_audit("rag", "literature", "reindex", session.get("literature_sync_msg", ""))
    except Exception as exc:
        session["literature_sync_msg"] = f"向量索引失败：{exc}"
        write_audit("rag", "literature", "error", str(exc))
    finally:
        conn.close()
    return redirect(url_for("literature_qa"))


@app.route("/api/literature-qa/stream", methods=["POST"])
def api_literature_qa_stream():
    """SSE：先 meta（文献表），再 token 增量，最后 done；失败或未启用 LLM 时发 fallback 摘录。"""
    from literature_llm import iter_literature_stream_events
    from literature_sync import prepare_literature_qa_bundle, _format_evidence_line
    import research_memory as rm

    payload = request.get_json(silent=True) or {}
    query = (payload.get("query") or "").strip()
    if not query:
        return jsonify({"error": "empty query"}), 400
    year_min = payload.get("year_min")
    year_max = payload.get("year_max")
    try:
        year_min = int(year_min) if year_min is not None and str(year_min).strip() != "" else None
    except (TypeError, ValueError):
        year_min = None
    try:
        year_max = int(year_max) if year_max is not None and str(year_max).strip() != "" else None
    except (TypeError, ValueError):
        year_max = None
    topic_filter = (payload.get("topic") or "").strip()
    answer_mode = (payload.get("mode") or "qa").strip().lower()
    if answer_mode not in ("qa", "summarize", "agent", "agent_react"):
        answer_mode = "qa"

    memory_sid: str | None = None
    owner_key = ""
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner_key = rm.owner_key_from_flask_session(session)
        memory_sid = rm.get_or_create_active_session(conn, owner_key, session)
        row = conn.execute(
            "SELECT context_json, rolling_summary FROM research_sessions WHERE id = ? AND owner_key = ?",
            (memory_sid, owner_key),
        ).fetchone()
        ctx: dict = {}
        rolling = None
        if row:
            try:
                cj = json.loads(row["context_json"] or "{}")
                if isinstance(cj, dict):
                    ctx = cj
            except json.JSONDecodeError:
                ctx = {}
            rolling = row["rolling_summary"]
        retrieval_blob = rm.build_retrieval_blob(ctx, rolling) or None
        conversation_mem = (rm.format_memory_for_llm(conn, memory_sid, owner_key=owner_key) or "").strip()

        if answer_mode == "agent_react":
            from research_dynamic_agent import run_dynamic_research_pipeline

            bundle = run_dynamic_research_pipeline(
                conn,
                query,
                year_min=year_min,
                year_max=year_max,
                topic_filter=topic_filter,
                memory_retrieval_blob=retrieval_blob,
                conversation_memory=conversation_mem,
                owner_key=owner_key,
                research_session_id=memory_sid,
            )
        elif answer_mode == "agent":
            from research_agent import prepare_research_agent_bundle

            bundle = prepare_research_agent_bundle(
                conn,
                query,
                year_min=year_min,
                year_max=year_max,
                topic_filter=topic_filter,
                memory_retrieval_blob=retrieval_blob,
            )
        else:
            bundle = prepare_literature_qa_bundle(
                conn,
                query,
                year_min=year_min,
                year_max=year_max,
                topic_filter=topic_filter,
                answer_mode=answer_mode,
                memory_retrieval_blob=retrieval_blob,
            )
        bundle["conversation_memory"] = conversation_mem
        bundle["research_session_id"] = memory_sid
        if answer_mode == "agent_react" and bundle.get("agent", {}).get("dynamic_trace"):
            session["research_agent_last_trace"] = bundle["agent"]["dynamic_trace"]
    finally:
        conn.close()

    @stream_with_context
    def event_stream():
        def sse(obj: dict) -> str:
            return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"

        if not bundle["ok"]:
            yield sse({"type": "meta", "gene": None, "citations": [], "error": True, "blocks": bundle.get("blocks") or []})
            yield sse({"type": "done", "llm": False, "validate_ok": False, "note": bundle.get("reason"), "answer_text": ""})
            return
        meta_extras = {
            "keywords": bundle.get("keywords"),
            "genes": bundle.get("genes"),
            "taxa_terms": bundle.get("taxa_terms"),
            "confidence": bundle.get("confidence"),
            "evidence_level": bundle.get("evidence_level"),
            "related_literature": bundle.get("related_literature"),
            "vector_rag_used": bundle.get("vector_rag_used"),
            "kg_species_hint": bundle.get("kg_species_hint"),
            "answer_mode": bundle.get("answer_mode"),
            "pathway_hints": bundle.get("pathway_hints"),
            "related_genes_derived": bundle.get("related_genes_derived"),
            "sentence_evidence": bundle.get("sentence_evidence"),
            "research_session_id": memory_sid,
        }
        if answer_mode in ("agent", "agent_react") and bundle.get("agent"):
            ag = bundle["agent"]
            meta_extras["workflow_steps"] = ag.get("workflow_steps")
            meta_extras["gene_hits"] = ag.get("gene_hits")
            meta_extras["go_terms"] = ag.get("go_terms")
            meta_extras["kegg_terms"] = ag.get("kegg_terms")
            meta_extras["ortholog_groups"] = ag.get("ortholog_groups")
            meta_extras["agent_charts"] = ag.get("charts")
            meta_extras["trend_by_year"] = ag.get("trend_by_year")
            meta_extras["nl_db_trace"] = ag.get("nl_db_trace")
            meta_extras["experimental_suggestions"] = ag.get("experimental_suggestions")
            if answer_mode == "agent_react" and ag.get("dynamic_trace"):
                meta_extras["dynamic_trace"] = ag.get("dynamic_trace")
                meta_extras["dynamic_agent"] = True
        ev_line = _format_evidence_line(bundle) if answer_mode not in ("agent", "agent_react") else (bundle.get("_evidence_line") or _format_evidence_line(bundle))
        conv_mem = bundle.get("conversation_memory") or None

        def persist_turn(last_answer: str) -> None:
            if not (memory_sid and owner_key and query and (last_answer or "").strip()):
                return
            c2 = get_db_connection()
            try:
                rm.ensure_research_memory_schema(c2)
                if rm.owner_key_from_flask_session(session) != owner_key:
                    return
                rol = c2.execute(
                    "SELECT id FROM research_sessions WHERE id = ? AND owner_key = ?",
                    (memory_sid, owner_key),
                ).fetchone()
                if not rol:
                    return
                blk = {
                    "answer": last_answer.strip(),
                    "citations": bundle.get("cite_list") or [],
                    "genes": bundle.get("genes") or [],
                    "gene": bundle.get("gene"),
                    "answer_mode": bundle.get("answer_mode") or answer_mode,
                    "confidence": bundle.get("confidence"),
                    "evidence_level": bundle.get("evidence_level"),
                    "keywords": bundle.get("keywords") or [],
                    "kg_species_hint": bundle.get("kg_species_hint"),
                }
                rm.record_turn(c2, memory_sid, query, blk)
            except Exception:
                pass
            finally:
                c2.close()

        if answer_mode in ("agent", "agent_react"):
            from literature_llm import iter_agent_report_stream_events

            last_ans = ""
            for ev in iter_agent_report_stream_events(
                bundle["qraw"],
                bundle["cite_list"],
                bundle["context_corpus"],
                bundle["extractive"],
                bundle["gene"],
                bundle.get("agent_context_text") or "",
                bundle.get("query_analysis") or None,
                meta_extras=meta_extras,
                evidence_line=ev_line,
                synthesis_hints=bundle.get("synthesis_hints"),
                conversation_memory=conv_mem,
            ):
                if ev.get("type") == "done":
                    last_ans = (ev.get("answer_text") or "").strip() or (bundle.get("extractive") or "")
                yield sse(ev)
            persist_turn(last_ans)
            return
        last_ans = ""
        for ev in iter_literature_stream_events(
            bundle["qraw"],
            bundle["cite_list"],
            bundle["context_corpus"],
            bundle["extractive"],
            bundle["gene"],
            bundle.get("query_analysis") or None,
            meta_extras=meta_extras,
            answer_mode=bundle.get("answer_mode") or "qa",
            evidence_line=ev_line,
            synthesis_hints=bundle.get("synthesis_hints"),
            conversation_memory=conv_mem,
        ):
            if ev.get("type") == "done":
                last_ans = (ev.get("answer_text") or "").strip() or (bundle.get("extractive") or "")
            yield sse(ev)
        persist_turn(last_ans)

    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "Connection": "keep-alive",
    }
    return Response(event_stream(), mimetype="text/event-stream; charset=utf-8", headers=headers)


@app.route("/api/research-memory/state", methods=["GET"])
def api_research_memory_state():
    import research_memory as rm

    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        sid = rm.get_or_create_active_session(conn, owner, session)
        sessions = rm.list_sessions(conn, owner)
        brief = rm.get_session_brief(conn, owner, sid)
        snaps = rm.list_snapshots(conn, owner, sid, limit=10)
    finally:
        conn.close()
    return jsonify({"session_id": sid, "sessions": sessions, "brief": brief, "snapshots": snaps})


@app.route("/api/research-memory/session/new", methods=["POST"])
def api_research_memory_session_new():
    import research_memory as rm

    body = request.get_json(silent=True) or {}
    title = (body.get("title") or "新研究对话").strip() or "新研究对话"
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        sid = rm.new_session(conn, owner, session, title=title[:120])
    finally:
        conn.close()
    return jsonify({"ok": True, "session_id": sid})


@app.route("/api/research-memory/session/activate", methods=["POST"])
def api_research_memory_session_activate():
    import research_memory as rm

    body = request.get_json(silent=True) or {}
    sid = (body.get("id") or "").strip()
    if not sid:
        return jsonify({"ok": False, "error": "missing id"}), 400
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        ok = rm.activate_session(conn, owner, session, sid)
    finally:
        conn.close()
    return jsonify({"ok": ok, "session_id": session.get("research_session_id")})


@app.route("/api/research-memory/session/title", methods=["POST"])
def api_research_memory_session_title():
    import research_memory as rm

    body = request.get_json(silent=True) or {}
    sid = (body.get("id") or session.get("research_session_id") or "").strip()
    title = (body.get("title") or "").strip()
    if not sid or not title:
        return jsonify({"ok": False, "error": "missing id or title"}), 400
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        ok = rm.update_session_title(conn, owner, sid, title)
    finally:
        conn.close()
    return jsonify({"ok": ok})


@app.route("/api/research-memory/favorite", methods=["POST"])
def api_research_memory_favorite():
    import research_memory as rm

    body = request.get_json(silent=True) or {}
    gene = (body.get("gene") or "").strip()
    action = (body.get("action") or "add").strip().lower()
    if not gene:
        return jsonify({"ok": False, "error": "missing gene"}), 400
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        sid = rm.get_or_create_active_session(conn, owner, session)
        if action == "remove":
            ok = rm.remove_favorite_gene(conn, owner, sid, gene)
        else:
            ok = rm.add_favorite_gene(conn, owner, sid, gene)
    finally:
        conn.close()
    return jsonify({"ok": ok})


@app.route("/api/research-memory/snapshot", methods=["POST"])
def api_research_memory_snapshot():
    import research_memory as rm

    body = request.get_json(silent=True) or {}
    label = (body.get("label") or "Workspace 快照").strip() or "Workspace 快照"
    payload = body.get("payload")
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "payload must be object"}), 400
    conn = get_db_connection()
    try:
        rm.ensure_research_memory_schema(conn)
        owner = rm.owner_key_from_flask_session(session)
        sid = rm.get_or_create_active_session(conn, owner, session)
        rid = rm.save_snapshot(conn, owner, sid, label, payload)
    finally:
        conn.close()
    if rid is None:
        return jsonify({"ok": False, "error": "save failed"}), 400
    return jsonify({"ok": True, "id": rid})


@app.route("/api/literature-qa/share", methods=["POST"])
def api_literature_qa_share():
    """保存问答快照，返回 share_id 与站内 path（前端可拼成完整 URL 复制）。"""
    from literature_sync import save_literature_qa_share

    data = request.get_json(silent=True) or {}
    query = (data.get("query") or "").strip()
    answer = (data.get("answer") or "").strip()
    citations = data.get("citations")
    if not isinstance(citations, list):
        citations = []
    gene = data.get("gene")
    if gene is not None:
        gene = str(gene).strip() or None
    llm_used = bool(data.get("llm_used"))
    conn = get_db_connection()
    try:
        try:
            sid = save_literature_qa_share(
                conn,
                query_text=query,
                answer_text=answer,
                citations=citations,
                gene=gene,
                llm_used=llm_used,
                created_by=session.get("username"),
            )
        except ValueError as ve:
            return jsonify({"error": str(ve)}), 400
    finally:
        conn.close()
    return jsonify({"share_id": sid, "path": url_for("literature_qa_share", share_id=sid)})


@app.route("/knowledge-graph")
def knowledge_graph_view():
    return render_template(
        "knowledge_graph.html",
        username=session.get("username"),
        role=current_role(),
        species_list=fetch_species(),
        is_admin=has_min_role("admin"),
        initial_species=(request.args.get("species") or "").strip(),
        initial_gene=(request.args.get("gene") or "").strip(),
    )


@app.route("/api/knowledge-graph")
def api_knowledge_graph():
    from knowledge_graph import build_knowledge_graph

    species = (request.args.get("species") or "").strip() or None
    max_genes = request.args.get("max_genes", type=int)
    max_literature = request.args.get("max_literature", type=int)
    include_lit = (request.args.get("literature", "1") or "1").strip().lower() not in ("0", "false", "no")
    conn = get_db_connection()
    try:
        data = build_knowledge_graph(
            conn,
            species_filter=species,
            max_genes=max_genes,
            max_literature=max_literature,
            include_literature=include_lit,
        )
    finally:
        conn.close()
    return jsonify(data)


@app.route("/literature-qa/share/<share_id>")
def literature_qa_share(share_id: str):
    from literature_sync import get_literature_qa_share

    if not re.fullmatch(r"[0-9a-f]{32}", share_id or ""):
        abort(404)
    conn = get_db_connection()
    try:
        row = get_literature_qa_share(conn, share_id)
    finally:
        conn.close()
    if row is None:
        abort(404)
    return render_template(
        "literature_qa_share.html",
        username=session.get("username"),
        role=current_role(),
        share=row,
    )


@app.route("/cross-species")
def cross_species_compare_view():
    return render_template(
        "cross_species.html",
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
        species_list=fetch_species(),
    )


@app.route("/api/cross-species/analyze", methods=["POST"])
def api_cross_species_analyze():
    from cross_species_compare import build_cross_species_payload

    data = request.get_json(silent=True) or {}
    species = data.get("species") or []
    if not isinstance(species, list):
        return jsonify({"error": "species 须为数组"}), 400
    species = [str(s).strip() for s in species if str(s).strip()]
    if len(species) < 2 or len(species) > 3:
        return jsonify({"error": "请选择 2～3 个物种"}), 400
    seen: set[str] = set()
    dedup: list[str] = []
    for s in species:
        if s not in seen:
            seen.add(s)
            dedup.append(s)
    species = dedup
    if len(species) < 2:
        return jsonify({"error": "请选择至少 2 个不同物种"}), 400
    if len(species) > 3:
        species = species[:3]

    known = set(fetch_species())
    for s in species:
        if s not in known:
            return jsonify({"error": f"数据库中无物种：{s}"}), 400

    conn = get_db_connection()
    try:
        qmarks = ",".join("?" * len(species))
        rows = conn.execute(
            f"""
            SELECT gene_id, gene_name, species, chromosome, start_pos, protein_length,
                   protein_sequence, description
            FROM ubox_genes
            WHERE species IN ({qmarks})
            """,
            tuple(species),
        ).fetchall()
        payload_rows = [dict(r) for r in rows]
    finally:
        conn.close()

    out = build_cross_species_payload(payload_rows, species)
    return jsonify(out)


@app.route("/api/jobs/<int:job_id>")
def api_job_status(job_id: int):
    conn = get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT id, tool, input_type, input_value, params_json, status, result_text, error_text, created_by, created_at, started_at, finished_at
            FROM analysis_jobs WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return jsonify({"error": "not found"}), 404
    payload = dict(row)
    if payload.get("tool") == "alphafold":
        try:
            payload["alphafold_summary"] = summarize_alphafold_result(row)
        except Exception:
            payload["alphafold_summary"] = None
    return jsonify(payload)


@app.route("/integrations/alphafold/<int:job_id>/report")
def alphafold_report(job_id: int):
    from alphafold_structure import build_structure_context

    conn = get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT id, tool, input_type, input_value, params_json, status, result_text, error_text, created_by, created_at, started_at, finished_at
            FROM analysis_jobs WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
        if row is None or row["tool"] != "alphafold":
            abort(404)
        summary = summarize_alphafold_result(row)
        try:
            params = json.loads(row["params_json"] or "{}")
        except json.JSONDecodeError:
            params = {}
        structure = build_structure_context(conn, row, params)
    finally:
        conn.close()
    result_note = ""
    plddt = summary.get("predicted_plddt", 0)
    if plddt >= 90:
        result_note = "结构置信度很高，可优先用于结构功能推断。"
    elif plddt >= 70:
        result_note = "整体结构可信，但局部无序区仍建议谨慎解读。"
    else:
        result_note = "预测结果适合作为初步参考，建议结合实验和同源分析。"
    citation = (
        f"U-box DB AlphaFold report for task #{row['id']} ({row['input_value']}), "
        f"model {summary.get('model', 'AlphaFold3')}, pLDDT≈{plddt}."
    )
    return render_template(
        "alphafold_report.html",
        job=row,
        summary=summary,
        params=params,
        params_json=json.dumps(params, ensure_ascii=False, indent=2),
        result_note=result_note,
        citation=citation,
        structure=structure,
        can_edit=has_min_role("editor"),
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/integrations/alphafold/<int:job_id>/structure.pdb")
def alphafold_structure_pdb(job_id: int):
    """代理 AlphaFold DB PDB，供页面 3D 查看器同源加载。"""
    from alphafold_structure import build_structure_context, fetch_pdb_bytes

    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT id, tool, input_type, input_value, params_json FROM analysis_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None or row["tool"] != "alphafold":
            abort(404)
        try:
            params = json.loads(row["params_json"] or "{}")
        except json.JSONDecodeError:
            params = {}
        structure = build_structure_context(conn, row, params)
    finally:
        conn.close()
    pdb_url = (structure.get("pdb_url") or "").strip()
    if not pdb_url:
        abort(404)
    data = fetch_pdb_bytes(pdb_url)
    if not data:
        abort(502)
    return Response(data, mimetype="chemical/x-pdb")


@app.route("/integrations/alphafold/<int:job_id>/report.json")
def alphafold_report_json(job_id: int):
    conn = get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT id, tool, input_type, input_value, params_json, status, result_text, error_text, created_by, created_at, started_at, finished_at
            FROM analysis_jobs WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or row["tool"] != "alphafold":
        return jsonify({"error": "not found"}), 404
    summary = summarize_alphafold_result(row)
    try:
        params = json.loads(row["params_json"] or "{}")
    except json.JSONDecodeError:
        params = {}
    from alphafold_structure import build_structure_context

    conn2 = get_db_connection()
    try:
        structure = build_structure_context(conn2, row, params)
    finally:
        conn2.close()
    payload = {
        "job": dict(row),
        "summary": summary,
        "structure": structure,
        "result_note": (
            "结构置信度很高，可优先用于结构功能推断。"
            if summary["predicted_plddt"] >= 90
            else "整体结构可信，但局部无序区仍建议谨慎解读。"
            if summary["predicted_plddt"] >= 70
            else "预测结果适合作为初步参考，建议结合实验和同源分析。"
        ),
        "citation": f"U-box DB AlphaFold report for task #{row['id']} ({row['input_value']}), model {summary.get('model', 'AlphaFold3')}, pLDDT≈{summary['predicted_plddt']}.",
        "params": params,
    }
    return Response(
        json.dumps(payload, ensure_ascii=False, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename=alphafold_report_{job_id}.json"},
    )


@app.route("/integrations/alphafold/<int:job_id>/report.csv")
def alphafold_report_csv(job_id: int):
    conn = get_db_connection()
    try:
        row = conn.execute(
            """
            SELECT id, tool, input_type, input_value, params_json, status, result_text, error_text, created_by, created_at, started_at, finished_at
            FROM analysis_jobs WHERE id = ?
            """,
            (job_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None or row["tool"] != "alphafold":
        return jsonify({"error": "not found"}), 404
    summary = summarize_alphafold_result(row)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["field", "value"])
    for key in ["id", "tool", "input_type", "input_value", "status", "created_by", "created_at", "started_at", "finished_at"]:
        writer.writerow([key, row[key]])
    for key in ["model", "confidence", "template_mode", "chain_mode", "sequence_length", "predicted_plddt", "quality_label", "region"]:
        writer.writerow([key, summary.get(key)])
    writer.writerow(["result_text", row["result_text"]])
    return Response(
        out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=alphafold_report_{job_id}.csv"},
    )


@app.route("/api/genes")
def api_genes():
    q = request.args.get("q", "").strip()
    species = request.args.get("species", "").strip()
    chromosome = request.args.get("chromosome", "").strip()
    min_len = request.args.get("min_len", "").strip()
    max_len = request.args.get("max_len", "").strip()
    has_protein_seq = request.args.get("has_protein_seq", "").strip()
    has_dna_seq = request.args.get("has_dna_seq", "").strip()
    limit = min(max(parse_int(request.args.get("limit", "50")) or 50, 1), 500)
    sort_by = request.args.get("sort_by", "species").strip()
    sort_dir = request.args.get("sort_dir", "asc").strip().lower()

    sql = """
    SELECT gene_id, gene_name, species, chromosome, start_pos, end_pos, strand, protein_length, subcellular_location
    FROM ubox_genes
    WHERE 1=1
    """
    params: list[object] = []

    if q:
        sql += " AND (gene_id LIKE ? OR gene_name LIKE ? OR description LIKE ?)"
        token = f"%{q}%"
        params.extend([token, token, token])
    if species:
        sql += " AND species = ?"
        params.append(species)
    if chromosome:
        sql += " AND chromosome = ?"
        params.append(chromosome)
    if min_len:
        sql += " AND protein_length >= ?"
        params.append(parse_int(min_len) or 0)
    if max_len:
        sql += " AND protein_length <= ?"
        params.append(parse_int(max_len) or 10**9)
    if has_protein_seq == "1":
        sql += " AND protein_sequence IS NOT NULL AND protein_sequence != ''"
    if has_dna_seq == "1":
        sql += " AND dna_sequence IS NOT NULL AND dna_sequence != ''"

    allowed_sort = {
        "gene_id": "gene_id",
        "gene_name": "gene_name",
        "species": "species",
        "chromosome": "chromosome",
        "start_pos": "start_pos",
        "protein_length": "protein_length",
    }
    sort_col = allowed_sort.get(sort_by, "species")
    sort_direction = "DESC" if sort_dir == "desc" else "ASC"
    sql += f" ORDER BY {sort_col} {sort_direction}, gene_id ASC LIMIT ?"
    params.append(limit)

    conn = get_db_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    return jsonify([dict(r) for r in rows])


@app.route("/ppt-agent")
@role_required("readonly")
def ppt_agent():
    from literature_llm import llm_enabled
    from ppt_agent import list_ppt_jobs, ppt_status_message

    result = None
    job_id_raw = request.args.get("job_id", "").strip()
    if job_id_raw.isdigit():
        conn = get_db_connection()
        try:
            from ppt_agent import get_ppt_job
            import json as _json

            row = get_ppt_job(conn, int(job_id_raw))
            if row:
                if row["status"] == "completed":
                    outline = {}
                    try:
                        outline = _json.loads(row["outline_json"] or "{}")
                    except _json.JSONDecodeError:
                        outline = {}
                    result = {
                        "ok": True,
                        "job_id": row["id"],
                        "deck_title": row["deck_title"],
                        "slide_count": row["slide_count"],
                        "summary_text": row["summary_text"],
                        "llm_used": bool(row["llm_used"]),
                        "outline": outline,
                    }
                elif row["status"] == "failed":
                    result = {"ok": False, "error": row["error_text"] or "生成失败"}
        finally:
            conn.close()

    conn = get_db_connection()
    try:
        jobs = list_ppt_jobs(conn, limit=12)
    finally:
        conn.close()
    return render_template(
        "ppt_agent.html",
        jobs=jobs,
        result=result,
        status_message=ppt_status_message(),
        llm_enabled=llm_enabled(),
        can_edit=has_min_role("editor"),
        username=session.get("username"),
        role=current_role(),
        is_admin=has_min_role("admin"),
    )


@app.route("/ppt-agent/generate", methods=["POST"])
@role_required("editor")
def ppt_agent_generate():
    from ppt_agent import run_ppt_agent

    f = request.files.get("docx_file")
    if not f or not f.filename:
        return redirect(url_for("ppt_agent", msg="请选择 Word 文件"))
    fn = f.filename.lower()
    if not fn.endswith(".docx"):
        return redirect(url_for("ppt_agent", msg="仅支持 .docx 格式"))
    try:
        max_slides = int(request.form.get("max_slides") or "12")
    except ValueError:
        max_slides = 12
    max_slides = max(5, min(24, max_slides))
    data = f.read()
    if not data:
        return redirect(url_for("ppt_agent", msg="文件为空"))
    conn = get_db_connection()
    try:
        out = run_ppt_agent(
            conn,
            file_bytes=data,
            filename=f.filename,
            created_by=session.get("username", "unknown"),
            max_slides=max_slides,
        )
    finally:
        conn.close()
    if not out.get("ok"):
        return redirect(url_for("ppt_agent", msg=out.get("error") or "生成失败"))
    write_audit("create", "ppt_agent_job", str(out.get("job_id")), f"file={f.filename}")
    return redirect(url_for("ppt_agent", job_id=out.get("job_id")))


@app.route("/ppt-agent/<int:job_id>/download")
@role_required("readonly")
def ppt_agent_download(job_id: int):
    from ppt_agent import get_ppt_job, _safe_download_stem

    conn = get_db_connection()
    try:
        row = get_ppt_job(conn, job_id)
    finally:
        conn.close()
    if row is None or row["status"] != "completed":
        abort(404)
    path = Path(row["output_path"] or "")
    if not path.is_file():
        abort(404)
    stem = _safe_download_stem(row["deck_title"] or row["source_filename"])
    return send_file(path, as_attachment=True, download_name=f"{stem}.pptx")


if __name__ == "__main__":
    ensure_optional_columns()
    app.run(debug=True)
