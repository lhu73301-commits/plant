"""
AlphaFold DB 结构解析：由任务输入解析 UniProt，拉取 AFDB 预测元数据供报告页 3D 查看。
"""
from __future__ import annotations

import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

AFDB_API = "https://alphafold.ebi.ac.uk/api/prediction"
AFDB_FILE_BASE = "https://alphafold.ebi.ac.uk/files"

_UNIPROT_STD_RE = re.compile(
    r"^(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z]{3}[0-9]){1,2}|[A-Z]{2}[0-9][A-Z0-9]{2}[0-9]{1,2})$",
    re.I,
)
_UNIPROT_LEGACY_RE = re.compile(r"^[A-Z0-9]{3,10}_[A-Z0-9]{3,7}$", re.I)
_GENE_LOCUS_RE = re.compile(r"^AT[1-5]G\d{5}$", re.I)
_OS_GENE_RE = re.compile(r"^Os\d{2}g\d+$", re.I)

# 离线兜底：常见拟南芥 PUB 基因 → UniProt accession（避免 UniProt REST 超时导致无法看 3D）
_LOCAL_GENE_UNIPROT: dict[str, str] = {
    "PUB13": "Q9LUJ7",
    "AT3G46510": "Q9LUJ7",
    "PUB22": "Q8L7E9",
    "AT5G49890": "Q8L7E9",
    "PUB1": "Q9C5C1",
    "UBE4_ARATH": "Q9C5C1",
    "PUB12": "Q9LDE1",
    "AT3G07360": "Q9LDE1",
    "PUB23": "Q9LZX3",
    "AT3G09930": "Q9LZX3",
    "PUB24": "Q9LZX2",
    "AT3G09920": "Q9LZX2",
    "PUB25": "Q9LZX1",
    "AT3G09910": "Q9LZX1",
}


def _local_uniprot_for_token(token: str) -> str | None:
    t = (token or "").strip()
    if not t:
        return None
    if t in _LOCAL_GENE_UNIPROT:
        return _LOCAL_GENE_UNIPROT[t]
    return _LOCAL_GENE_UNIPROT.get(t.upper())


def _http_json(url: str, timeout: float = 12.0) -> Any | None:
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "UboxPlantDB/1.0 (alphafold-structure)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError, TimeoutError):
        return None


def fetch_pdb_bytes(url: str, timeout: float = 15.0) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": "UboxPlantDB/1.0 (alphafold-structure)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        return None


def looks_like_uniprot(token: str) -> bool:
    t = (token or "").strip()
    return bool(t and (_UNIPROT_STD_RE.match(t) or _UNIPROT_LEGACY_RE.match(t)))


def is_canonical_uniprot_accession(token: str) -> bool:
    return bool(_UNIPROT_STD_RE.match((token or "").strip()))


def _uniprot_from_gene_row(row: sqlite3.Row | dict) -> str | None:
    for key in ("gene_name", "gene_id"):
        val = (row.get(key) if isinstance(row, dict) else row[key]) or ""
        val = str(val).strip()
        if looks_like_uniprot(val):
            acc = _search_uniprot_accession_by_token(val)
            return acc or (val if is_canonical_uniprot_accession(val) else None)
    return None


def resolve_uniprot_accession(
    conn: sqlite3.Connection | None,
    *,
    input_type: str,
    input_value: str,
    params: dict[str, Any],
) -> tuple[str | None, str]:
    """
    返回 (uniprot_accession, resolution_note)。
    """
    explicit = (params.get("uniprot_id") or params.get("uniprot") or "").strip()
    if explicit:
        loc = _local_uniprot_for_token(explicit)
        if loc:
            return loc, "来自任务参数 uniprot_id（本地基因映射表）"
        if looks_like_uniprot(explicit):
            acc = _search_uniprot_accession_by_token(explicit) or explicit
            if is_canonical_uniprot_accession(acc):
                return acc, "来自任务参数 uniprot_id"
            return acc, "来自任务参数（待 AFDB 校验）"

    raw = (input_value or "").strip()
    loc = _local_uniprot_for_token(raw)
    if loc:
        return loc, "来自本地 PUB 基因映射表"
    if looks_like_uniprot(raw):
        acc = _search_uniprot_accession_by_token(raw) or raw
        if is_canonical_uniprot_accession(acc):
            return acc, "输入值为 UniProt accession"
        loc2 = _local_uniprot_for_token(raw)
        if loc2:
            return loc2, "旧式 UniProt ID 已映射为标准 accession"

    if input_type == "gene_id" and conn is not None:
        try:
            row = conn.execute(
                """
                SELECT gene_id, gene_name, species
                FROM ubox_genes
                WHERE lower(gene_id) = lower(?) OR lower(gene_name) = lower(?)
                LIMIT 1
                """,
                (raw, raw),
            ).fetchone()
        except sqlite3.Error:
            row = None
        if row:
            acc = _uniprot_from_gene_row(row)
            if acc:
                return acc, f"来自本地基因库 gene_name（{row['species']}）"
            species = (row["species"] or "Arabidopsis thaliana").strip()
            acc = _search_uniprot_by_gene(species, raw)
            if acc:
                return acc, f"UniProt 按基因符号检索（{species}）"
            if row["gene_name"] and str(row["gene_name"]).strip() != raw:
                acc = _search_uniprot_by_gene(species, str(row["gene_name"]).strip())
                if acc:
                    return acc, f"UniProt 按 gene_name 检索（{species}）"

    if _GENE_LOCUS_RE.match(raw) or _OS_GENE_RE.match(raw):
        species = (params.get("species") or "Arabidopsis thaliana").strip()
        acc = _search_uniprot_by_gene(species, raw)
        if acc:
            return acc, f"UniProt 按基因座检索（{species}）"

    fasta_header = (params.get("fasta_header") or "").strip()
    if fasta_header and looks_like_uniprot(fasta_header.lstrip(">")):
        return fasta_header.lstrip(">"), "来自 FASTA 标题"

    return None, (
        "未能解析 UniProt。请在 params 中填写标准 accession，例如 "
        "\"uniprot_id\": \"Q9LUJ7\"（PUB13）或 \"Q9C5C1\"（PUB1）"
    )


def _search_uniprot_accession_by_token(token: str) -> str | None:
    """将 UniProt 登录号 / 旧式 ID（如 UBE4_ARATH）解析为标准 accession。"""
    tok = (token or "").strip()
    if not tok:
        return None
    if is_canonical_uniprot_accession(tok):
        return tok
    loc = _local_uniprot_for_token(tok)
    if loc:
        return loc
    q = f"(accession:{tok}) OR (id:{tok}) OR (gene:{tok})"
    url = "https://rest.uniprot.org/uniprotkb/search?" + urllib.parse.urlencode(
        {"query": q, "format": "tsv", "fields": "accession", "size": "1"}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "UboxPlantDB/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            lines = resp.read().decode("utf-8", errors="replace").splitlines()
        if len(lines) < 2:
            return None
        acc = lines[1].split("\t")[0].strip()
        return acc if is_canonical_uniprot_accession(acc) else None
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        return _local_uniprot_for_token(tok)


def _search_uniprot_by_gene(species: str, gene_token: str) -> str | None:
    loc = _local_uniprot_for_token(gene_token)
    if loc:
        return loc
    q = f'(gene:{gene_token}) AND (organism_name:"{species}")'
    url = "https://rest.uniprot.org/uniprotkb/search?" + urllib.parse.urlencode(
        {"query": q, "format": "tsv", "fields": "accession", "size": "1"}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "UboxPlantDB/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            lines = resp.read().decode("utf-8", errors="replace").splitlines()
        if len(lines) < 2:
            return _local_uniprot_for_token(gene_token)
        acc = lines[1].split("\t")[0].strip()
        return acc if is_canonical_uniprot_accession(acc) else _local_uniprot_for_token(gene_token)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
        return _local_uniprot_for_token(gene_token)


def _parse_afdb_payload(data: Any, uniprot_id: str) -> dict[str, Any] | None:
    if not data:
        return None
    entries = data if isinstance(data, list) else [data]
    if not entries:
        return None
    entry = entries[0] if isinstance(entries[0], dict) else None
    if not entry:
        return None
    pdb_url = (entry.get("pdbUrl") or entry.get("pdb_url") or "").strip()
    cif_url = (entry.get("cifUrl") or entry.get("cif_url") or "").strip()
    if not pdb_url:
        pdb_url = f"{AFDB_FILE_BASE}/AF-{uniprot_id}-F1-model_v6.pdb"
    if not cif_url:
        cif_url = f"{AFDB_FILE_BASE}/AF-{uniprot_id}-F1-model_v6.cif"
    gene = entry.get("gene") or uniprot_id
    organism = entry.get("organismScientificName") or entry.get("organism") or ""
    plddt = entry.get("globalMetricValue")
    try:
        plddt_f = round(float(plddt), 1) if plddt is not None else None
    except (TypeError, ValueError):
        plddt_f = None
    afdb_page = f"https://alphafold.ebi.ac.uk/entry/{urllib.parse.quote(uniprot_id)}"
    return {
        "uniprot_id": uniprot_id,
        "pdb_url": pdb_url,
        "cif_url": cif_url,
        "afdb_page_url": afdb_page,
        "gene": gene,
        "organism": organism,
        "afdb_plddt": plddt_f,
        "source": "alphafold_db",
    }


def fetch_alphafold_db_structure(uniprot_id: str) -> dict[str, Any] | None:
    raw = (uniprot_id or "").strip()
    if not raw:
        return None
    uid = _search_uniprot_accession_by_token(raw) or raw
    if not is_canonical_uniprot_accession(uid):
        return None
    url = f"{AFDB_API}/{urllib.parse.quote(uid)}"
    data = _http_json(url)
    parsed = _parse_afdb_payload(data, uid)
    if parsed:
        parsed["uniprot_query"] = raw
        return parsed
    for ver in ("v6", "v4", "v3"):
        pdb_url = f"{AFDB_FILE_BASE}/AF-{uid}-F1-model_{ver}.pdb"
        if fetch_pdb_bytes(pdb_url, timeout=12):
            return {
                "uniprot_id": uid,
                "uniprot_query": raw,
                "pdb_url": pdb_url,
                "cif_url": f"{AFDB_FILE_BASE}/AF-{uid}-F1-model_{ver}.cif",
                "afdb_page_url": f"https://alphafold.ebi.ac.uk/entry/{urllib.parse.quote(uid)}",
                "gene": raw,
                "organism": "",
                "afdb_plddt": None,
                "source": "alphafold_db_file_fallback",
            }
    return None


def build_structure_context(
    conn: sqlite3.Connection | None,
    job: sqlite3.Row,
    params: dict[str, Any],
) -> dict[str, Any]:
    """供 alphafold_report 模板使用。"""
    uniprot, note = resolve_uniprot_accession(
        conn,
        input_type=str(job["input_type"] or ""),
        input_value=str(job["input_value"] or ""),
        params=params,
    )
    out: dict[str, Any] = {
        "uniprot_id": uniprot,
        "resolution_note": note,
        "viewer_available": False,
        "pdb_url": None,
        "cif_url": None,
        "afdb_page_url": None,
        "afdb_plddt": None,
        "organism": None,
        "proxy_pdb_url": None,
    }
    if not uniprot:
        return out
    af = fetch_alphafold_db_structure(uniprot)
    if not af:
        out["resolution_note"] = note + "；AlphaFold DB 未找到对应结构"
        return out
    out.update(
        {
            "viewer_available": True,
            "pdb_url": af.get("pdb_url"),
            "cif_url": af.get("cif_url"),
            "afdb_page_url": af.get("afdb_page_url"),
            "afdb_plddt": af.get("afdb_plddt"),
            "organism": af.get("organism"),
            "gene": af.get("gene"),
            "afdb_source": af.get("source"),
            "proxy_pdb_url": f"/integrations/alphafold/{int(job['id'])}/structure.pdb",
        }
    )
    return out
