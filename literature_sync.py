"""
本地化 U-box 植物文献库：从 PubMed（E-utilities）与 bioRxiv API 拉取元数据并写入 SQLite + FTS5。
可定时任务执行：python literature_sync.py

环境变量：
  UBOX_NCBI_EMAIL — NCBI 建议填写
  UBOX_PUBMED_QUERY — 自定义 PubMed 检索式
  UBOX_PUBMED_MAX — 本次最多拉取 PubMed 条数（默认 500）
  UBOX_BIORXIV_DAYS — 回溯 bioRxiv 天数（默认 120）
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "ubox.db"
SHARE_QUERY_MAX = 4000
SHARE_ANSWER_MAX = 200_000
NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
BIORXIV_API = "https://api.biorxiv.org/details/biorxiv"

DEFAULT_PUBMED_QUERY = (
    '("U-box"[Title/Abstract] OR Ubox[Title/Abstract] OR UBOX[Title/Abstract] OR '
    '"U box"[Title/Abstract] OR "ubiquitin ligase"[Title/Abstract] OR PUB12[Title/Abstract] OR '
    'PUB13[Title/Abstract] OR PUB22[Title/Abstract] OR CHIP[Title/Abstract]) AND '
    '("plant"[Title/Abstract] OR plants[Title/Abstract] OR Arabidopsis[Title/Abstract] OR '
    'rice[Title/Abstract] OR maize[Title/Abstract] OR wheat[Title/Abstract] OR crop[Title/Abstract])'
)

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


UBOX_FILTER = re.compile(
    r"u-?box|ubox|ubiquitin\s+ligase|pub\d+|chip\b|e3\s+ubiquitin|plant\s+immunity|"
    r"拟南芥|水稻|玉米|小麦|植物",
    re.I,
)

INTERACT_HINTS = re.compile(
    r"interact|interaction|binding|binds|complex|associate|ligase|substrate|FLS2|BAK1|BIK1|"
    r"co-?immunoprecipitation|ubiquitinat|互作|结合|底物|免疫",
    re.I,
)
PHENO_HINTS = re.compile(
    r"mutant|knockout|phenotype|morpholog|growth|resistance|sensitive|defense|immune|"
    r"表型|突变|敲除|植株|生长",
    re.I,
)
STRUC_HINTS = re.compile(
    r"structure|crystall|alphafold|cryo-?em|PDB|NMR|fold|domain|三维|晶体|结构预测",
    re.I,
)

_PATHWAY_THEME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ABA signaling", re.compile(r"\bABA\b|abscisic|PYR1|PYL|SnRK2|SRK2", re.I)),
    ("JA / ethylene hormone pathways", re.compile(r"\bjasmon|JA\b|ethylene|ETR1|EIN3|MYC2", re.I)),
    ("SA-mediated immunity", re.compile(r"salicylic|NPR1|PR-?1|TGA|ICS1", re.I)),
    ("MAPK cascade", re.compile(r"\bMAPK\b|MPK3|MPK6|MEKK1", re.I)),
    ("Autophagy / ATG", re.compile(r"autophagy|ATG\d|TOR", re.I)),
    ("Ubiquitin–proteasome", re.compile(r"26S proteasome|ubiquitin-?proteasome|RPN|RPT", re.I)),
    ("Drought / osmotic stress", re.compile(r"drought|osmotic|dehydrin|RD29|LEA|ABA-dependent", re.I)),
    ("Salt stress", re.compile(r"salinity|salt stress|SOS|NHX|Na\+/H\+", re.I)),
    ("ROS signaling", re.compile(r"reactive oxygen|ROS\b|H2O2|NADPH oxidase|RBOH", re.I)),
)


def extract_pathway_themes_from_rows(rows: list[sqlite3.Row], limit: int = 8) -> list[str]:
    """从检索命中的标题/摘要字面匹配常见通路/胁迫主题（非正式 GO/KEGG ID）。"""
    blob = " ".join(((r["title"] or "") + " " + (r["abstract_text"] or "")) for r in rows[:16])
    out: list[str] = []
    for label, pat in _PATHWAY_THEME_PATTERNS:
        if pat.search(blob):
            out.append(label)
    return out[:limit]


def extract_gene_symbols_from_rows(rows: list[sqlite3.Row], seeds: list[str]) -> list[str]:
    """从摘录中再抽取基因符号，与问题种子合并（字面匹配，非 NER 模型）。"""
    blob = " ".join(((r["title"] or "") + " " + (r["abstract_text"] or "")) for r in rows[:16])
    found: set[str] = set(seeds)
    for m in re.finditer(r"\b(?:Os|At)?PUB\d+\b", blob, flags=re.I):
        found.add(m.group(0))
    for m in re.finditer(r"\bAT[1-5]G\d{5}\b", blob, flags=re.I):
        found.add(m.group(0))
    for m in re.finditer(r"\bOs\d{2}g\d+\b", blob, flags=re.I):
        found.add(m.group(0))
    return sorted({g for g in found if len(g) >= 4}, key=len, reverse=True)[:22]


# 中文/笼统词 → 英文检索扩展（提升 FTS 召回，无需联网）
_ZH_EN_EXPAND: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("拟南芥", ("Arabidopsis", "thaliana")),
    ("烟草", ("Nicotiana", "tobacum")),
    ("水稻", ("rice", "Oryza")),
    ("玉米", ("maize", "Zea", "mays")),
    ("小麦", ("wheat", "Triticum")),
    ("大豆", ("soybean", "Glycine")),
    ("番茄", ("tomato", "Solanum", "lycopersicum")),
    ("胁迫", ("stress", "abiotic")),
    ("干旱", ("drought",)),
    ("盐", ("salt", "salinity")),
    ("免疫", ("immunity", "immune")),
    ("抗病", ("disease", "resistance")),
    ("泛素化", ("ubiquitination", "ubiquitin")),
    ("降解", ("degradation",)),
    ("受体", ("receptor",)),
    ("鞭毛蛋白", ("flagellin", "flg22")),
)

_EN_STOP_FTS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "have",
        "has",
        "are",
        "was",
        "were",
        "not",
        "how",
        "what",
        "when",
        "which",
        "into",
        "also",
        "may",
        "can",
        "its",
        "our",
        "two",
        "one",
    }
)


def ensure_literature_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS literature_articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            external_id TEXT NOT NULL UNIQUE,
            source TEXT NOT NULL,
            pmid TEXT,
            doi TEXT,
            title TEXT NOT NULL,
            abstract_text TEXT,
            journal TEXT,
            pub_year TEXT,
            pub_date TEXT,
            url TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        )
        """
    )
    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(literature_articles)").fetchall()}
    if "pdf_extracted_text" not in cols:
        conn.execute("ALTER TABLE literature_articles ADD COLUMN pdf_extracted_text TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lit_source ON literature_articles(source)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lit_pmid ON literature_articles(pmid)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lit_fetched ON literature_articles(fetched_at)")
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='literature_fts'")
    if cur.fetchone() is None:
        try:
            conn.execute(
                """
                CREATE VIRTUAL TABLE literature_fts USING fts5(
                    liter_id UNINDEXED,
                    source UNINDEXED,
                    pmid UNINDEXED,
                    doi UNINDEXED,
                    url UNINDEXED,
                    journal UNINDEXED,
                    pub_year UNINDEXED,
                    title,
                    body,
                    tokenize = 'unicode61 remove_diacritics 1'
                )
                """
            )
        except sqlite3.OperationalError:
            pass
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS literature_qa_shares (
            id TEXT PRIMARY KEY,
            query_text TEXT NOT NULL,
            answer_text TEXT NOT NULL,
            citations_json TEXT NOT NULL,
            gene TEXT,
            llm_used INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            created_by TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lq_share_created ON literature_qa_shares(created_at)")


def _http_get(url: str, timeout: float = 120.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "UboxPlantDB/1.0 (literature_sync)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _text(elem: ET.Element | None) -> str:
    if elem is None:
        return ""
    parts = [elem.text or ""]
    for ch in elem:
        parts.append(_text(ch))
        if ch.tail:
            parts.append(ch.tail)
    return "".join(parts).strip()


def parse_pubmed_fetch_xml(xml_bytes: bytes) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    out: list[dict] = []
    for article in root.iter():
        if _local_tag(article.tag) != "PubmedArticle":
            continue
        medline = None
        for ch in article:
            if _local_tag(ch.tag) == "MedlineCitation":
                medline = ch
                break
        if medline is None:
            continue
        pmid = None
        for ch in medline:
            if _local_tag(ch.tag) == "PMID":
                t = (ch.text or "").strip()
                if t.isdigit():
                    pmid = t
                    break
        if not pmid:
            continue

        article_el = None
        for ch in medline:
            if _local_tag(ch.tag) == "Article":
                article_el = ch
                break

        title = ""
        abstract_parts: list[str] = []
        journal_title = ""
        year = month = day = ""
        doi = ""

        if article_el is not None:
            for ch in article_el.iter():
                lt = _local_tag(ch.tag)
                if lt == "ArticleTitle":
                    title = _text(ch)
                elif lt == "AbstractText":
                    label = ch.get("Label")
                    chunk = _text(ch)
                    if label:
                        abstract_parts.append(f"{label}: {chunk}")
                    else:
                        abstract_parts.append(chunk)
                elif lt == "ELocationID" and (ch.get("EIdType") or "").lower() == "doi":
                    if not doi:
                        doi = _text(ch)
                elif lt == "Journal":
                    for jch in ch.iter():
                        jt = _local_tag(jch.tag)
                        if jt == "Title" and not journal_title:
                            journal_title = _text(jch)
                        elif jt == "ISOAbbreviation" and not journal_title:
                            journal_title = _text(jch)
                        elif jt == "PubDate":
                            for pd in jch:
                                pt = _local_tag(pd.tag)
                                if pt == "Year" and not year:
                                    year = _text(pd)[:4]
                                elif pt == "Month":
                                    month = _text(pd)
                                elif pt == "Day":
                                    day = _text(pd)

        if not doi:
            for ch in article.iter():
                if _local_tag(ch.tag) != "PubmedData":
                    continue
                for pd in ch.iter():
                    if _local_tag(pd.tag) == "ArticleIdList":
                        for aid in pd:
                            if _local_tag(aid.tag) == "ArticleId" and (aid.get("IdType") or "").lower() == "doi":
                                doi = _text(aid)
                                break
                    if doi:
                        break
                if doi:
                    break

        abstract = "\n".join(abstract_parts).strip()
        pub_date = "-".join(p for p in (year, month, day) if p) or year or ""
        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
        ext = f"pubmed:{pmid}"
        out.append(
            {
                "external_id": ext,
                "source": "pubmed",
                "pmid": pmid,
                "doi": doi or None,
                "title": title or "(no title)",
                "abstract_text": abstract or None,
                "journal": journal_title or None,
                "pub_year": year or None,
                "pub_date": pub_date or None,
                "url": url,
            }
        )
    return out


def pubmed_search_pmids(query: str, retmax: int, email: str) -> list[str]:
    params = urllib.parse.urlencode(
        {
            "db": "pubmed",
            "term": query,
            "retmax": str(retmax),
            "retmode": "json",
            "sort": "relevance",
            "tool": "ubox_plant_db",
            "email": email or "user@example.com",
        }
    )
    url = f"{NCBI_BASE}/esearch.fcgi?{params}"
    time.sleep(0.35)
    data = json.loads(_http_get(url).decode("utf-8", errors="replace"))
    return list(data.get("esearchresult", {}).get("idlist", []) or [])


def pubmed_fetch_records(pmids: list[str]) -> list[dict]:
    if not pmids:
        return []
    all_rows: list[dict] = []
    batch = 120
    email = (os.environ.get("UBOX_NCBI_EMAIL") or "").strip()
    for i in range(0, len(pmids), batch):
        chunk = pmids[i : i + batch]
        params = urllib.parse.urlencode(
            {
                "db": "pubmed",
                "id": ",".join(chunk),
                "retmode": "xml",
                "tool": "ubox_plant_db",
                "email": email or "user@example.com",
            }
        )
        url = f"{NCBI_BASE}/efetch.fcgi?{params}"
        time.sleep(0.35)
        xml_bytes = _http_get(url)
        all_rows.extend(parse_pubmed_fetch_xml(xml_bytes))
    return all_rows


def os_get_pubmed_query() -> str:
    return (os.environ.get("UBOX_PUBMED_QUERY") or DEFAULT_PUBMED_QUERY).strip()


def os_get_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def fetch_biorxiv_candidates(days: int, max_records: int = 400, max_cursor_steps: int = 24) -> list[dict]:
    end = datetime.now(timezone.utc).date()
    start = end - timedelta(days=days)
    cursor = 0
    collected: list[dict] = []
    seen_doi: set[str] = set()
    steps = 0
    while len(collected) < max_records and cursor < 8000 and steps < max_cursor_steps:
        steps += 1
        interval = f"{start.isoformat()}/{end.isoformat()}"
        url = f"{BIORXIV_API}/{interval}/{cursor}"
        time.sleep(0.35)
        try:
            raw = _http_get(url, timeout=60.0)
        except Exception:
            break
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            break
        coll = payload.get("collection") or []
        if not coll:
            break
        for item in coll:
            doi = (item.get("doi") or "").strip()
            title = (item.get("title") or "").strip()
            abstract = (item.get("abstract") or "").strip()
            if not doi or doi in seen_doi:
                continue
            blob = f"{title}\n{abstract}"
            if not UBOX_FILTER.search(blob):
                continue
            seen_doi.add(doi)
            dstr = (item.get("date") or "")[:10]
            url_paper = f"https://www.biorxiv.org/content/{doi}v1"
            collected.append(
                {
                    "external_id": f"biorxiv:{doi}",
                    "source": "biorxiv",
                    "pmid": None,
                    "doi": doi,
                    "title": title or doi,
                    "abstract_text": abstract or None,
                    "journal": "bioRxiv",
                    "pub_year": dstr[:4] if len(dstr) >= 4 else None,
                    "pub_date": dstr or None,
                    "url": url_paper,
                }
            )
            if len(collected) >= max_records:
                break
        msgs = payload.get("messages") or []
        nxt = None
        for m in msgs:
            if isinstance(m, dict) and "cursor" in m:
                try:
                    nxt = int(m["cursor"])
                except (TypeError, ValueError):
                    nxt = None
        if nxt is None:
            cursor += len(coll)
        else:
            cursor = nxt
        if len(coll) < 30:
            break
    return collected


def _fts_refresh(conn: sqlite3.Connection, liter_id: int, row: dict) -> None:
    conn.execute("DELETE FROM literature_fts WHERE liter_id = ?", (liter_id,))
    body = f"{row['title']}\n{row.get('abstract_text') or ''}"
    conn.execute(
        """
        INSERT INTO literature_fts (liter_id, source, pmid, doi, url, journal, pub_year, title, body)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            liter_id,
            row["source"],
            row.get("pmid"),
            row.get("doi"),
            row["url"],
            row.get("journal"),
            row.get("pub_year"),
            row["title"],
            body,
        ),
    )


def upsert_article(conn: sqlite3.Connection, row: dict, fetched_at: str) -> str:
    ext = row["external_id"]
    cur = conn.execute("SELECT id FROM literature_articles WHERE external_id = ?", (ext,))
    existing = cur.fetchone()
    title = (row.get("title") or "").strip() or "(untitled)"
    abstract = (row.get("abstract_text") or "").strip() or None
    if existing:
        old = conn.execute(
            "SELECT title, abstract_text FROM literature_articles WHERE id = ?",
            (existing["id"],),
        ).fetchone()
        if old and old["title"] == title and (old["abstract_text"] or "") == (abstract or ""):
            return "skip"
        conn.execute(
            """
            UPDATE literature_articles SET
              pmid = ?, doi = ?, title = ?, abstract_text = ?, journal = ?,
              pub_year = ?, pub_date = ?, url = ?, fetched_at = ?
            WHERE id = ?
            """,
            (
                row.get("pmid"),
                row.get("doi"),
                title,
                abstract,
                row.get("journal"),
                row.get("pub_year"),
                row.get("pub_date"),
                row["url"],
                fetched_at,
                existing["id"],
            ),
        )
        _fts_refresh(conn, int(existing["id"]), {**row, "title": title, "abstract_text": abstract})
        return "update"
    conn.execute(
        """
        INSERT INTO literature_articles (
          external_id, source, pmid, doi, title, abstract_text, journal, pub_year, pub_date, url, fetched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ext,
            row["source"],
            row.get("pmid"),
            row.get("doi"),
            title,
            abstract,
            row.get("journal"),
            row.get("pub_year"),
            row.get("pub_date"),
            row["url"],
            fetched_at,
        ),
    )
    new_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    _fts_refresh(conn, new_id, {**row, "title": title, "abstract_text": abstract})
    return "insert"


def run_literature_sync(
    db_path: Path | None = None,
    pubmed_max: int | None = None,
    biorxiv_days: int | None = None,
) -> dict:
    db_path = db_path or DB_PATH
    pubmed_max = pubmed_max if pubmed_max is not None else os_get_int("UBOX_PUBMED_MAX", 500)
    biorxiv_days = biorxiv_days if biorxiv_days is not None else os_get_int("UBOX_BIORXIV_DAYS", 120)
    fetched_at = _utc_now_iso()
    stats = {
        "pubmed_insert": 0,
        "pubmed_update": 0,
        "pubmed_skip": 0,
        "biorxiv_insert": 0,
        "biorxiv_update": 0,
        "biorxiv_skip": 0,
        "pubmed_pmids_found": 0,
        "fetched_at": fetched_at,
    }
    pmids: list[str] = []
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        ensure_literature_schema(conn)
        conn.commit()
        pmids = pubmed_search_pmids(os_get_pubmed_query(), pubmed_max, (os.environ.get("UBOX_NCBI_EMAIL") or "").strip())
        stats["pubmed_pmids_found"] = len(pmids)
        rows = pubmed_fetch_records(pmids)
        for r in rows:
            kind = upsert_article(conn, r, fetched_at)
            stats[f"pubmed_{kind}"] += 1

        if (os.environ.get("UBOX_SKIP_BIORXIV") or "").strip().lower() not in ("1", "true", "yes"):
            for r in fetch_biorxiv_candidates(biorxiv_days):
                kind = upsert_article(conn, r, fetched_at)
                stats[f"biorxiv_{kind}"] += 1
        conn.commit()
    finally:
        conn.close()
    return stats


def get_literature_updated_at(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute("SELECT MAX(fetched_at) AS m FROM literature_articles").fetchone()
    except sqlite3.OperationalError:
        return None
    if not row or not row["m"]:
        return None
    return str(row["m"])


def _fts_quote_token(t: str) -> str:
    t = t.replace('"', '""')
    return f'"{t}"'


def _collect_fts_tokens(user_query: str) -> list[str]:
    q = (user_query or "").strip()
    if not q:
        return []
    parts: list[str] = []
    seen: set[str] = set()

    def add(tok: str) -> None:
        tok = tok.strip()
        if len(tok) < 2:
            return
        low = tok.lower()
        if low in seen:
            return
        if len(tok) <= 4 and low in _EN_STOP_FTS:
            return
        seen.add(low)
        parts.append(tok)

    for t in re.findall(r"[A-Za-z][A-Za-z0-9.-]{1,}", q):
        add(t)
    for t in re.findall(r"[\u4e00-\u9fff]{2,}", q):
        if len(t) <= 42:
            add(t)
    for zh, ens in _ZH_EN_EXPAND:
        if zh in q:
            for en in ens:
                add(en)
    for chunk in re.split(r"[？?；;\n]+", q):
        chunk = chunk.strip()
        if len(chunk) < 6:
            continue
        for t in re.findall(r"[A-Za-z][A-Za-z0-9.-]{2,}", chunk):
            add(t)
        for t in re.findall(r"[\u4e00-\u9fff]{2,}", chunk):
            if len(t) <= 42:
                add(t)
    return parts[:34]


def _build_fts_match_query(user_query: str) -> str | None:
    parts = _collect_fts_tokens(user_query)
    if not parts:
        return None
    quoted = [_fts_quote_token(p) for p in parts[:28]]
    return " OR ".join(quoted)


def _genes_from_ubox_catalog(conn: sqlite3.Connection, q: str) -> list[str]:
    """问题文案中出现的本库基因 ID（补充正则漏掉的写法）。"""
    qlow = q.lower()
    found: set[str] = set()
    try:
        rows = conn.execute(
            "SELECT gene_id, gene_name FROM ubox_genes WHERE gene_id IS NOT NULL AND trim(gene_id) != ''"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    for r in rows:
        gid = (r["gene_id"] or "").strip()
        if len(gid) >= 4 and gid.lower() in qlow:
            found.add(gid)
        gn = (r["gene_name"] or "").strip()
        if len(gn) >= 4 and gn.lower() in qlow:
            found.add(gid)
    return sorted(found, key=len, reverse=True)[:20]


def build_query_analysis_hint(
    qraw: str,
    genes: list[str],
    want_interact: bool,
    want_pheno: bool,
    want_structure: bool = False,
) -> str:
    lines: list[str] = []
    if genes:
        lines.append(f"- 解析到的基因/位点符号：{', '.join(genes[:14])}")
    intent_parts: list[str] = []
    if want_interact:
        intent_parts.append("互作/分子机制")
    if want_pheno:
        intent_parts.append("突变体/表型")
    if want_structure:
        intent_parts.append("结构/预测")
    if intent_parts:
        lines.append("- 问题侧重：" + " · ".join(intent_parts))
    subs = [s.strip() for s in re.split(r"[？?]+", qraw) if len(s.strip()) > 5]
    if len(subs) > 1:
        lines.append("- 子问题拆分：" + " | ".join(subs[:5]))
    return "\n".join(lines)


def _rerank_literature_rows(
    rows: list[sqlite3.Row],
    query: str,
    gene_hints: list[str],
    limit: int,
) -> list[sqlite3.Row]:
    if not rows:
        return []
    q_tokens = {t.lower() for t in re.findall(r"[\w\u4e00-\u9fff]+", query) if len(t) >= 2}
    for zh, ens in _ZH_EN_EXPAND:
        if zh in query:
            q_tokens.update(e.lower() for e in ens)
    scored: list[tuple[float, sqlite3.Row]] = []
    for r in rows:
        blob = ((r["title"] or "") + " " + (r["abstract_text"] or "")).lower()
        try:
            bm = float(r["rnk"]) if r["rnk"] is not None else 0.0
        except (TypeError, ValueError):
            bm = 0.0
        s = -bm * 1.8
        for g in gene_hints:
            if g.lower() in blob:
                s += 18.0
        for tok in q_tokens:
            if len(tok) >= 2 and tok in blob:
                s += 0.85
        scored.append((s, r))
    scored.sort(key=lambda x: -x[0])
    return [x[1] for x in scored[:limit]]


def _split_sentences(text: str) -> list[str]:
    if not text:
        return []
    raw = re.split(r"(?<=[。．!?？])\s*|(?<=\.)\s+", text)
    out = [s.strip() for s in raw if len(s.strip()) > 12]
    return out[:80]


def _score_sentence(
    sent: str,
    query_lower: str,
    genes: list[str],
    want_interact: bool,
    want_pheno: bool,
    want_structure: bool = False,
) -> float:
    sl = sent.lower()
    score = 0.0
    for g in genes:
        if g.lower() in sl:
            score += 4.0
    for tok in set(re.findall(r"[\w\u4e00-\u9fff]+", query_lower)):
        if len(tok) < 2:
            continue
        if tok in sl:
            score += 1.25
    if want_interact and INTERACT_HINTS.search(sent):
        score += 2.1
    if want_pheno and PHENO_HINTS.search(sent):
        score += 2.1
    if want_structure and STRUC_HINTS.search(sent):
        score += 2.0
    score += min(len(sent), 400) * 0.001
    return score


def _extract_genes(q: str) -> list[str]:
    found = set(re.findall(r"PUB\d+", q, flags=re.I))
    found |= set(re.findall(r"OsPUB\d+", q, flags=re.I))
    found |= set(re.findall(r"AtPUB\d+", q, flags=re.I))
    found |= set(re.findall(r"AT[1-5]G\d{5}\b", q, flags=re.I))
    found |= set(re.findall(r"Os\d{2}g\d+", q, flags=re.I))
    return sorted(found, key=len, reverse=True)


def _row_pub_year_int(row: sqlite3.Row) -> int | None:
    raw = (row["pub_year"] or "").strip()
    if not raw:
        return None
    m = re.match(r"^(\d{4})", raw)
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _filter_literature_rows(
    rows: list[sqlite3.Row],
    *,
    year_min: int | None,
    year_max: int | None,
    topic_filter: str,
) -> list[sqlite3.Row]:
    tf = (topic_filter or "").strip().lower()
    out: list[sqlite3.Row] = []
    for r in rows:
        y = _row_pub_year_int(r)
        if year_min is not None and y is not None and y < year_min:
            continue
        if year_max is not None and y is not None and y > year_max:
            continue
        if tf:
            blob = ((r["title"] or "") + " " + (r["abstract_text"] or "")).lower()
            if tf not in blob:
                continue
        out.append(r)
    return out


def literature_search_articles(
    conn: sqlite3.Connection,
    user_query: str,
    limit: int = 18,
    gene_hints: list[str] | None = None,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
) -> list[sqlite3.Row]:
    fts_q = _build_fts_match_query(user_query)
    fetch_n = min(max(limit * 4, 36), 160)
    rows: list[sqlite3.Row] = []
    if fts_q:
        try:
            rows = conn.execute(
                """
                SELECT la.*, bm25(literature_fts) AS rnk
                FROM literature_fts
                JOIN literature_articles la ON la.id = literature_fts.liter_id
                WHERE literature_fts MATCH ?
                ORDER BY rnk
                LIMIT ?
                """,
                (fts_q, fetch_n),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
    if not rows:
        like_pat = f"%{user_query.strip()[:120]}%"
        try:
            rows = conn.execute(
                """
                SELECT la.*, 0 AS rnk
                FROM literature_articles la
                WHERE lower(la.title || ' ' || IFNULL(la.abstract_text,'')) LIKE lower(?)
                ORDER BY la.fetched_at DESC
                LIMIT ?
                """,
                (like_pat, fetch_n),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
    rows = _filter_literature_rows(rows, year_min=year_min, year_max=year_max, topic_filter=topic_filter)
    gh = gene_hints if gene_hints is not None else (_extract_genes(user_query))
    return _rerank_literature_rows(rows, user_query, gh, limit)


def save_literature_qa_share(
    conn: sqlite3.Connection,
    *,
    query_text: str,
    answer_text: str,
    citations: list[dict],
    gene: str | None,
    llm_used: bool,
    created_by: str | None,
) -> str:
    ensure_literature_schema(conn)
    q = (query_text or "").strip()[:SHARE_QUERY_MAX]
    a = (answer_text or "").strip()[:SHARE_ANSWER_MAX]
    if not q or not a:
        raise ValueError("问题或答案不能为空")
    sid = uuid.uuid4().hex
    now = _utc_now_iso()
    conn.execute(
        """
        INSERT INTO literature_qa_shares (
            id, query_text, answer_text, citations_json, gene, llm_used, created_at, created_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sid,
            q,
            a,
            json.dumps(citations or [], ensure_ascii=False),
            gene or None,
            1 if llm_used else 0,
            now,
            created_by,
        ),
    )
    conn.commit()
    return sid


def get_literature_qa_share(conn: sqlite3.Connection, share_id: str) -> dict | None:
    ensure_literature_schema(conn)
    row = conn.execute("SELECT * FROM literature_qa_shares WHERE id = ?", (share_id,)).fetchone()
    if row is None:
        return None
    try:
        cites = json.loads(row["citations_json"] or "[]")
    except json.JSONDecodeError:
        cites = []
    return {
        "id": row["id"],
        "query": row["query_text"],
        "answer": row["answer_text"],
        "citations": cites,
        "gene": row["gene"],
        "llm_used": bool(row["llm_used"]),
        "created_at": row["created_at"],
        "created_by": row["created_by"],
    }


def prepare_literature_qa_bundle(
    conn: sqlite3.Connection,
    user_query: str,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
    answer_mode: str = "qa",
    memory_retrieval_blob: str | None = None,
) -> dict:
    """
    供问答页与流式 API 共用（RAG：FTS 检索 + 可选 FAISS 向量重排；答案上下文仅来自检索摘录）。
    ok=False 时 blocks 为可直接渲染的 answer_blocks；ok=True 时含 cite_list、context_corpus、extractive。
    """
    ensure_literature_schema(conn)
    qraw = (user_query or "").strip()
    if not qraw:
        return {"ok": False, "reason": "empty_query", "blocks": []}
    extra = (memory_retrieval_blob or "").strip()
    q_search = (qraw + "\n\n" + extra).strip() if extra else qraw

    try:
        from literature_rag import (
            cross_encoder_rerank_optional,
            extract_query_keywords,
            extract_taxa_terms,
            rag_index_ready,
            rag_stack_available,
            rrf_rerank_rows,
            vector_scores_for_query,
        )
    except ImportError:
        extract_query_keywords = lambda q, genes: []  # noqa: E731
        extract_taxa_terms = lambda q: []  # noqa: E731
        rag_stack_available = lambda: False  # noqa: E731
        rag_index_ready = lambda: False  # noqa: E731
        vector_scores_for_query = lambda q, top_k=48: {}  # noqa: E731
        rrf_rerank_rows = lambda rows, q, vmap: rows  # noqa: E731
        cross_encoder_rerank_optional = lambda q, rows, top_n=28: rows[:top_n]  # noqa: E731

    genes_re = _extract_genes(q_search)
    genes_cat = _genes_from_ubox_catalog(conn, q_search)
    genes = sorted(set(genes_re) | set(genes_cat), key=len, reverse=True)
    keywords = extract_query_keywords(q_search, genes)
    taxa_terms = extract_taxa_terms(q_search)
    ql = q_search.lower()
    want_interact = bool(re.search(r"互作|相互作用|interact|bind|结合", q_search, re.I))
    want_pheno = bool(re.search(r"表型|突变|mutant|phenotype|knockout|敲除", q_search, re.I))
    want_structure = bool(re.search(r"结构|晶体|Alphafold|AlphaFold|PDB|三维|domain|折叠|预测结构", q_search, re.I))
    if not want_interact and not want_pheno and not want_structure:
        want_interact = want_pheno = True

    hits = literature_search_articles(
        conn,
        q_search,
        limit=48,
        gene_hints=genes,
        year_min=year_min,
        year_max=year_max,
        topic_filter=topic_filter,
    )
    vector_rag_used = bool(rag_stack_available() and rag_index_ready())
    vmap_pre: dict[int, float] = {}
    if vector_rag_used:
        try:
            vmap_pre = vector_scores_for_query(q_search, top_k=96)
            hits = rrf_rerank_rows(hits, q_search, vmap_pre)
            hits = cross_encoder_rerank_optional(q_search, hits, top_n=32)
        except Exception:
            vector_rag_used = False
            vmap_pre = {}
    hits = hits[:28]

    if not hits:
        return {
            "ok": False,
            "reason": "no_hits",
            "blocks": [
                {
                    "gene": genes[0] if genes else None,
                    "answer": (
                        "本地文献库中暂无与检索式强匹配的条目。请先由管理员执行一次「同步文献库」（拉取 PubMed 与 bioRxiv），"
                        "或尝试用英文基因名（如 PUB13）、物种名与更短关键词重新提问。"
                    ),
                    "citations": [],
                    "snippets": [],
                    "llm_used": False,
                    "llm_note": None,
                }
            ],
        }

    vmap = vmap_pre if vector_rag_used else {}
    vmax = max(vmap.values()) if vmap else 0.0
    base_conf = 0.36 + min(len(hits), 18) * 0.03 + (0.07 if genes else 0.0) + 0.11 * float(vmax)
    confidence = round(min(0.92, base_conf), 2)
    if confidence >= 0.74:
        evidence_level = "High"
    elif confidence >= 0.55:
        evidence_level = "Medium"
    else:
        evidence_level = "Low"

    kg_species_hint: str | None = None
    if taxa_terms:
        try:
            species_rows = conn.execute(
                "SELECT DISTINCT species FROM ubox_genes WHERE species IS NOT NULL AND trim(species) != ''"
            ).fetchall()
            sp_list = [str(r["species"]).strip() for r in species_rows if r["species"]]
            for t in taxa_terms:
                head = t.split()[0]
                for sp in sp_list:
                    if head.lower() in sp.lower() or sp.lower() in t.lower():
                        kg_species_hint = sp
                        break
                if kg_species_hint:
                    break
            if not kg_species_hint:
                kg_species_hint = taxa_terms[0]
        except sqlite3.OperationalError:
            kg_species_hint = taxa_terms[0]

    query_analysis = build_query_analysis_hint(qraw, genes, want_interact, want_pheno, want_structure)
    if keywords:
        query_analysis = (query_analysis + "\n" if query_analysis else "") + f"- 关键词/实体提示：{', '.join(keywords[:18])}"

    context_hits = hits[:12]
    pathway_hints = extract_pathway_themes_from_rows(context_hits)
    related_genes_derived = extract_gene_symbols_from_rows(context_hits, genes)

    def row_to_cite(row: sqlite3.Row, idx: int) -> dict:
        pmid = (row["pmid"] or "").strip()
        doi = (row["doi"] or "").strip()
        pubmed_url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else ""
        doi_url = f"https://doi.org/{doi}" if doi else ""
        label = f"PMID {pmid}" if pmid else (doi or row["source"])
        return {
            "idx": idx,
            "liter_id": int(row["id"]),
            "pmid": pmid,
            "doi": doi,
            "title": row["title"] or "",
            "journal": row["journal"] or "",
            "year": row["pub_year"] or "",
            "url": row["url"],
            "source": row["source"],
            "label": label,
            "pubmed_url": pubmed_url,
            "doi_url": doi_url,
        }

    cite_list = [row_to_cite(row, i + 1) for i, row in enumerate(context_hits)]
    related_literature: list[dict] = []
    for row in hits[12:22]:
        related_literature.append(row_to_cite(row, 0))

    url_to_idx = {row["url"]: i + 1 for i, row in enumerate(context_hits)}

    def cite_index(row: sqlite3.Row) -> int:
        return url_to_idx[row["url"]]

    ctx_chunks: list[str] = []
    for i, row in enumerate(context_hits):
        t = (row["title"] or "").strip()
        a = (row["abstract_text"] or "").strip()[:3200]
        ctx_chunks.append(f"[{i + 1}] 来源:{row['source']} | {t}\n{a}")
    context_corpus = "\n\n---\n\n".join(ctx_chunks)
    if len(context_corpus) > 28000:
        context_corpus = context_corpus[:28000] + "\n…(摘录已截断)"

    scored: list[tuple[float, str, sqlite3.Row]] = []
    for h in context_hits:
        blob = " ".join(filter(None, [h["title"], h["abstract_text"] or ""]))
        for sent in _split_sentences(blob):
            sc = _score_sentence(sent, ql, genes, want_interact, want_pheno, want_structure)
            if sc < 2.0 and not genes:
                continue
            if genes and not any(g.lower() in sent.lower() for g in genes):
                if sc < 3.5:
                    continue
            scored.append((sc, sent, h))

    scored.sort(key=lambda x: -x[0])
    top = scored[:8]
    if not top:
        for h in context_hits[:5]:
            snippet = (h["abstract_text"] or h["title"] or "")[:420].strip()
            if len(snippet) > 20:
                top.append((1.0, snippet + "…", h))
        top = top[:6]

    sentence_evidence: list[dict] = []
    for sc, sent, h in top[:12]:
        try:
            ci = cite_index(h)
        except KeyError:
            continue
        s = sent.strip()
        if len(s) < 16:
            continue
        sentence_evidence.append(
            {
                "sentence": s[:520] + ("…" if len(s) > 520 else ""),
                "cite_idx": ci,
                "liter_id": int(h["id"]),
                "pmid": (h["pmid"] or "").strip(),
            }
        )

    parts: list[str] = []
    if answer_mode == "summarize":
        parts.append("【文献总结模式】以下摘录来自本地检索命中的文献摘要，[n] 为文献编号：")
    if genes:
        parts.append(f"针对「{', '.join(genes)}」在本地库中的检索摘要如下（摘录自摘要原文，[n] 对应下方第 n 条文献）：")
    elif answer_mode != "summarize":
        parts.append("根据您的问题，在本地 U-box 相关文献库中检索到以下摘录（[n] 对应下方第 n 条文献）：")

    section_inter = [x for x in top if INTERACT_HINTS.search(x[1])]
    section_pheno = [x for x in top if PHENO_HINTS.search(x[1])]
    section_struc = [x for x in top if STRUC_HINTS.search(x[1])]
    used = False
    if want_interact and section_inter:
        parts.append("\n互作与分子机制相关摘录：")
        for sc, sent, h in section_inter[:4]:
            parts.append(f"- [{cite_index(h)}] {sent}")
        used = True
    if want_pheno and section_pheno:
        parts.append("\n突变体与表型相关摘录：")
        for sc, sent, h in section_pheno[:4]:
            parts.append(f"- [{cite_index(h)}] {sent}")
        used = True
    if want_structure and section_struc:
        parts.append("\n结构与功能域相关摘录：")
        for sc, sent, h in section_struc[:4]:
            parts.append(f"- [{cite_index(h)}] {sent}")
        used = True
    if not used:
        parts.append("\n综合摘录：")
        for sc, sent, h in top[:6]:
            parts.append(f"- [{cite_index(h)}] {sent}")

    answer = "\n".join(parts).strip()
    gene_label = genes[0] if genes else None
    synthesis_bits: list[str] = []
    if pathway_hints:
        synthesis_bits.append("摘录高频主题（字面，非通路数据库 ID）：" + " · ".join(pathway_hints))
    if related_genes_derived:
        synthesis_bits.append("跨文献提及/扩展的基因符号（摘录字面）：" + ", ".join(related_genes_derived[:14]))
    synthesis_hints = "\n".join(synthesis_bits) if synthesis_bits else None
    return {
        "ok": True,
        "qraw": qraw,
        "gene": gene_label,
        "genes": genes,
        "keywords": keywords,
        "taxa_terms": taxa_terms,
        "cite_list": cite_list,
        "context_corpus": context_corpus,
        "extractive": answer,
        "query_analysis": query_analysis,
        "answer_mode": answer_mode if answer_mode in ("qa", "summarize") else "qa",
        "confidence": confidence,
        "evidence_level": evidence_level,
        "related_literature": related_literature,
        "vector_rag_used": vector_rag_used,
        "kg_species_hint": kg_species_hint,
        "pathway_hints": pathway_hints,
        "related_genes_derived": related_genes_derived,
        "sentence_evidence": sentence_evidence,
        "synthesis_hints": synthesis_hints,
    }


def build_research_agent_answer_blocks(
    conn: sqlite3.Connection,
    user_query: str,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
    answer_mode: str = "agent",
    memory_retrieval_blob: str | None = None,
    conversation_memory: str | None = None,
    owner_key: str | None = None,
    research_session_id: str | None = None,
) -> list[dict]:
    from research_agent import prepare_research_agent_bundle
    from literature_llm import llm_enabled, rewrite_agent_research_report

    mode = (answer_mode or "agent").strip().lower()
    if mode == "agent_react":
        from research_dynamic_agent import run_dynamic_research_pipeline

        bundle = run_dynamic_research_pipeline(
            conn,
            user_query,
            year_min=year_min,
            year_max=year_max,
            topic_filter=topic_filter,
            memory_retrieval_blob=memory_retrieval_blob,
            conversation_memory=conversation_memory,
            owner_key=owner_key,
            research_session_id=research_session_id,
        )
    else:
        bundle = prepare_research_agent_bundle(
            conn,
            user_query,
            year_min=year_min,
            year_max=year_max,
            topic_filter=topic_filter,
            memory_retrieval_blob=memory_retrieval_blob,
        )
    if not bundle.get("ok"):
        return bundle.get("blocks") or []
    cite_list = bundle["cite_list"]
    answer = bundle["extractive"]
    gene_label = bundle.get("gene")
    agent_ctx = bundle.get("agent_context_text") or ""
    ev_line = bundle.get("_evidence_line") or _format_evidence_line(
        {k: bundle.get(k) for k in ("confidence", "evidence_level", "vector_rag_used")}
    )

    llm_used = False
    llm_note: str | None = None
    agent_sections: dict | None = None
    try:
        if llm_enabled() and cite_list:
            answer, llm_err, llm_used, agent_sections = rewrite_agent_research_report(
                bundle["qraw"],
                cite_list,
                bundle["context_corpus"],
                answer,
                agent_ctx,
                query_hints=bundle.get("query_analysis") or None,
                evidence_line=ev_line,
                synthesis_hints=bundle.get("synthesis_hints"),
                conversation_memory=conversation_memory,
            )
            if llm_err:
                llm_note = llm_err
    except Exception as exc:
        llm_note = f"LLM 模块异常: {exc}"
        agent_sections = None
        llm_used = False

    ag = bundle.get("agent") or {}
    return [
        {
            "gene": gene_label,
            "answer": answer,
            "citations": cite_list,
            "snippets": [],
            "llm_used": llm_used,
            "llm_note": llm_note,
            "confidence": bundle.get("confidence"),
            "evidence_level": bundle.get("evidence_level"),
            "related_literature": bundle.get("related_literature") or [],
            "keywords": bundle.get("keywords") or [],
            "genes": bundle.get("genes") or [],
            "vector_rag_used": bundle.get("vector_rag_used"),
            "kg_species_hint": bundle.get("kg_species_hint"),
            "answer_mode": bundle.get("answer_mode") or mode,
            "structured": None,
            "agent": ag,
            "agent_sections": agent_sections if llm_used else None,
            "pathway_hints": bundle.get("pathway_hints") or [],
            "related_genes_derived": bundle.get("related_genes_derived") or [],
            "sentence_evidence": bundle.get("sentence_evidence") or [],
        }
    ]


def build_literature_answer_blocks(
    conn: sqlite3.Connection,
    user_query: str,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
    answer_mode: str = "qa",
    memory_retrieval_blob: str | None = None,
    conversation_memory: str | None = None,
    owner_key: str | None = None,
    research_session_id: str | None = None,
) -> list[dict]:
    mode = (answer_mode or "").strip().lower()
    if mode == "agent_react":
        return build_research_agent_answer_blocks(
            conn,
            user_query,
            year_min=year_min,
            year_max=year_max,
            topic_filter=topic_filter,
            answer_mode="agent_react",
            memory_retrieval_blob=memory_retrieval_blob,
            conversation_memory=conversation_memory,
            owner_key=owner_key,
            research_session_id=research_session_id,
        )
    if mode == "agent":
        return build_research_agent_answer_blocks(
            conn,
            user_query,
            year_min=year_min,
            year_max=year_max,
            topic_filter=topic_filter,
            answer_mode="agent",
            memory_retrieval_blob=memory_retrieval_blob,
            conversation_memory=conversation_memory,
            owner_key=owner_key,
            research_session_id=research_session_id,
        )
    bundle = prepare_literature_qa_bundle(
        conn,
        user_query,
        year_min=year_min,
        year_max=year_max,
        topic_filter=topic_filter,
        answer_mode=answer_mode,
        memory_retrieval_blob=memory_retrieval_blob,
    )
    if not bundle["ok"]:
        return bundle["blocks"]
    qraw = bundle["qraw"]
    cite_list = bundle["cite_list"]
    context_corpus = bundle["context_corpus"]
    answer = bundle["extractive"]
    gene_label = bundle["gene"]

    llm_used = False
    llm_note: str | None = None
    structured: dict | None = None
    try:
        from literature_llm import llm_enabled, rewrite_literature_answer

        if llm_enabled() and cite_list:
            answer, llm_err, llm_used, structured = rewrite_literature_answer(
                qraw,
                cite_list,
                context_corpus,
                answer,
                query_hints=bundle.get("query_analysis") or None,
                answer_mode=bundle.get("answer_mode") or "qa",
                evidence_line=_format_evidence_line(bundle),
                synthesis_hints=bundle.get("synthesis_hints"),
                conversation_memory=conversation_memory,
            )
            if llm_err:
                llm_note = llm_err
    except Exception as exc:
        llm_note = f"LLM 模块异常: {exc}"
        structured = None
        llm_used = False

    return [
        {
            "gene": gene_label,
            "answer": answer,
            "citations": cite_list,
            "snippets": [],
            "llm_used": llm_used,
            "llm_note": llm_note,
            "confidence": bundle.get("confidence"),
            "evidence_level": bundle.get("evidence_level"),
            "related_literature": bundle.get("related_literature") or [],
            "keywords": bundle.get("keywords") or [],
            "genes": bundle.get("genes") or [],
            "vector_rag_used": bundle.get("vector_rag_used"),
            "kg_species_hint": bundle.get("kg_species_hint"),
            "answer_mode": bundle.get("answer_mode"),
            "structured": structured if llm_used else None,
            "pathway_hints": bundle.get("pathway_hints") or [],
            "related_genes_derived": bundle.get("related_genes_derived") or [],
            "sentence_evidence": bundle.get("sentence_evidence") or [],
        }
    ]


def _format_evidence_line(bundle: dict) -> str:
    conf = bundle.get("confidence")
    ev = bundle.get("evidence_level")
    vr = bundle.get("vector_rag_used")
    parts = []
    if conf is not None and ev:
        parts.append(f"系统评估：证据等级 {ev}（置信度约 {conf}，基于检索命中量与向量相似度；非实验测定）。")
    if vr:
        parts.append("检索已融合本地向量索引（FAISS）重排。")
    else:
        parts.append("当前为关键词/FTS 检索路径（未启用或未构建向量索引）。")
    return " ".join(parts)


if __name__ == "__main__":
    stats = run_literature_sync()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
