"""
植物 U-box 文献 RAG：可选 FAISS + sentence-transformers 向量检索，与 SQLite FTS 混合排序。
索引数据来自本地 literature_articles（标题+摘要 chunk）；不联网。

可选依赖（未安装则自动退化为纯 FTS）：
  pip install faiss-cpu numpy sentence-transformers

环境变量：
  UBOX_EMBED_MODEL — 默认 BAAI/bge-small-zh-v1.5（中文与生物医学摘要较均衡）
  UBOX_RAG_DEVICE   — cpu（默认）或 cuda
  UBOX_RAG_CHUNK_CHARS — 单 chunk 最大字符，默认 480
  UBOX_RAG_CHUNK_OVERLAP — chunk 重叠，默认 72
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
RAG_DIR = BASE_DIR / "data" / "literature_rag"
FAISS_PATH = RAG_DIR / "vectors.faiss"
META_PATH = RAG_DIR / "index_meta.json"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _str_env(name: str, default: str) -> str:
    return (os.environ.get(name) or default).strip()


def rag_stack_available() -> bool:
    try:
        import faiss  # noqa: F401
        import numpy  # noqa: F401
        from sentence_transformers import SentenceTransformer  # noqa: F401

        return True
    except ImportError:
        return False


def rag_index_ready() -> bool:
    return FAISS_PATH.is_file() and META_PATH.is_file()


def rag_status_message() -> str:
    if not rag_stack_available():
        return "向量 RAG 未启用：请安装 faiss-cpu、numpy、sentence-transformers（见 requirements-rag.txt）。"
    if not rag_index_ready():
        return "向量索引尚未构建：管理员可在文献发现页执行「重建向量索引」，或运行 scripts/build_literature_rag_index.py。"
    return "向量 RAG 已就绪（FAISS + 本地 embedding）。"


def _ensure_literature_pdf_column(conn: sqlite3.Connection) -> None:
    """literature_articles.pdf_extracted_text：供 PDF 导入脚本写入，向量重建时并入 chunk。"""
    try:
        tabs = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "literature_articles" not in tabs:
            return
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(literature_articles)").fetchall()}
        if "pdf_extracted_text" not in cols:
            conn.execute("ALTER TABLE literature_articles ADD COLUMN pdf_extracted_text TEXT")
    except sqlite3.Error:
        pass


def ensure_rag_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS literature_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            liter_id INTEGER NOT NULL,
            chunk_index INTEGER NOT NULL,
            text TEXT NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'abstract',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(liter_id, chunk_index, source_type)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lc_liter ON literature_chunks(liter_id)")


def _chunk_text(title: str, abstract: str, pdf_extra: str | None = None) -> list[str]:
    max_c = max(200, _int_env("UBOX_RAG_CHUNK_CHARS", 480))
    ov = max(0, _int_env("UBOX_RAG_CHUNK_OVERLAP", 72))
    extra = (pdf_extra or "").strip()
    parts_body = ((title or "").strip() + "\n\n" + (abstract or "").strip()).strip()
    if extra:
        parts_body = (parts_body + "\n\n【PDF 摘录】\n" + extra).strip() if parts_body else ("【PDF 摘录】\n" + extra).strip()
    blob = parts_body
    if not blob:
        return []
    parts = re.split(r"\n\s*\n+", blob)
    chunks: list[str] = []
    buf = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(buf) + len(p) + 2 <= max_c:
            buf = (buf + "\n\n" + p).strip() if buf else p
        else:
            if buf:
                chunks.append(buf)
            if len(p) <= max_c:
                buf = p
            else:
                start = 0
                while start < len(p):
                    piece = p[start : start + max_c]
                    chunks.append(piece)
                    start += max_c - ov
                buf = ""
    if buf:
        chunks.append(buf)
    return [c for c in chunks if len(c.strip()) >= 40]


_embed_model: Any = None


def _get_embed_model():
    global _embed_model
    if _embed_model is not None:
        return _embed_model
    from sentence_transformers import SentenceTransformer

    name = _str_env("UBOX_EMBED_MODEL", "BAAI/bge-small-zh-v1.5")
    device = _str_env("UBOX_RAG_DEVICE", "cpu")
    _embed_model = SentenceTransformer(name, device=device)
    return _embed_model


def _encode_texts(texts: list[str]) -> Any:
    import numpy as np

    m = _get_embed_model()
    vecs = m.encode(texts, batch_size=16, show_progress_bar=False, convert_to_numpy=True, normalize_embeddings=True)
    return np.asarray(vecs, dtype="float32")


def rebuild_literature_rag_index(conn: sqlite3.Connection) -> dict[str, Any]:
    """
    清空 literature_chunks，从 literature_articles 写入 chunk，构建 FAISS 索引与 meta。
    """
    if not rag_stack_available():
        raise RuntimeError("未安装 faiss-cpu / numpy / sentence-transformers，无法构建向量索引。")

    import faiss
    import numpy as np

    ensure_rag_schema(conn)
    _ensure_literature_pdf_column(conn)
    RAG_DIR.mkdir(parents=True, exist_ok=True)
    conn.execute("DELETE FROM literature_chunks")
    rows = conn.execute(
        "SELECT id, title, abstract_text, pdf_extracted_text FROM literature_articles ORDER BY id ASC"
    ).fetchall()
    texts: list[str] = []
    meta_liter_ids: list[int] = []
    meta_chunk_idx: list[int] = []
    inserted = 0
    for r in rows:
        lid = int(r["id"])
        pdf_x = (r["pdf_extracted_text"] or "").strip() if r["pdf_extracted_text"] else None
        chunks = _chunk_text(r["title"] or "", r["abstract_text"] or "", pdf_x)
        for ci, ch in enumerate(chunks):
            conn.execute(
                """
                INSERT INTO literature_chunks (liter_id, chunk_index, text, source_type)
                VALUES (?, ?, ?, 'abstract')
                """,
                (lid, ci, ch),
            )
            pk = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
            texts.append(ch[:8000])
            meta_liter_ids.append(lid)
            meta_chunk_idx.append(pk)
            inserted += 1
    conn.commit()
    if not texts:
        if FAISS_PATH.exists():
            FAISS_PATH.unlink()
        if META_PATH.exists():
            META_PATH.unlink()
        return {"chunks": 0, "articles": len(rows), "dim": 0, "message": "无摘要文本，未生成索引。"}

    mat = _encode_texts(texts)
    dim = int(mat.shape[1])
    index = faiss.IndexFlatIP(dim)
    index.add(mat)
    faiss.write_index(index, str(FAISS_PATH))
    meta = {
        "dim": dim,
        "model": _str_env("UBOX_EMBED_MODEL", "BAAI/bge-small-zh-v1.5"),
        "n_vectors": len(texts),
        "liter_ids": meta_liter_ids,
        "chunk_rowids": meta_chunk_idx,
    }
    META_PATH.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"chunks": inserted, "articles": len(rows), "dim": dim, "path": str(FAISS_PATH)}


_index_cache: Any = None
_meta_cache: dict[str, Any] | None = None


def _load_index():
    global _index_cache, _meta_cache
    if _index_cache is not None and _meta_cache is not None:
        return _index_cache, _meta_cache
    import faiss

    if not rag_index_ready():
        return None, None
    _index_cache = faiss.read_index(str(FAISS_PATH))
    _meta_cache = json.loads(META_PATH.read_text(encoding="utf-8"))
    return _index_cache, _meta_cache


def vector_scores_for_query(query: str, top_k: int = 48) -> dict[int, float]:
    """
    返回 liter_id -> 最大 chunk 余弦相似度（IndexFlatIP + 已归一化向量 ≈ cosine）。
    """
    if not rag_stack_available() or not rag_index_ready():
        return {}
    import numpy as np

    index, meta = _load_index()
    if index is None or meta is None:
        return {}
    liter_ids: list[int] = [int(x) for x in meta["liter_ids"]]
    qv = _encode_texts([query.strip()[:4000] or "plant U-box"])
    scores, idxs = index.search(qv, min(top_k, index.ntotal))
    out: dict[int, float] = {}
    for sc, ix in zip(scores[0].tolist(), idxs[0].tolist()):
        if ix < 0:
            continue
        lid = liter_ids[ix]
        v = float(sc)
        if v > out.get(lid, 0.0):
            out[lid] = v
    return out


def merge_fts_with_vector_scores(rows: list[sqlite3.Row], query: str) -> list[sqlite3.Row]:
    """在 FTS 重排结果上融合向量分数，稳定且可解释。"""
    if not rows:
        return rows
    vmap = vector_scores_for_query(query, top_k=min(80, len(rows) * 3))
    if not vmap:
        return rows
    enriched: list[tuple[float, int, sqlite3.Row]] = []
    for i, r in enumerate(rows):
        lid = int(r["id"])
        vs = vmap.get(lid, 0.0)
        combined = vs * 12.0 - float(i) * 0.08
        enriched.append((combined, i, r))
    enriched.sort(key=lambda x: (-x[0], x[1]))
    return [x[2] for x in enriched]


def rrf_rerank_rows(rows: list[sqlite3.Row], query: str, vmap: dict[int, float], k_rrf: int = 60) -> list[sqlite3.Row]:
    """Reciprocal Rank Fusion：融合 FTS 顺序与向量相似度排序（无需 LangChain）。"""
    if not rows or not vmap:
        return merge_fts_with_vector_scores(rows, query) if vmap else rows
    id_order = [int(r["id"]) for r in rows]
    seen: set[int] = set()
    rrf: dict[int, float] = {}
    for rank, lid in enumerate(id_order, start=1):
        rrf[lid] = rrf.get(lid, 0.0) + 1.0 / (k_rrf + rank)
        seen.add(lid)
    vec_sorted = sorted(seen, key=lambda lid: -float(vmap.get(lid, 0.0)))
    for rank, lid in enumerate(vec_sorted, start=1):
        rrf[lid] = rrf.get(lid, 0.0) + 1.0 / (k_rrf + rank)
    rows_by_id = {int(r["id"]): r for r in rows}
    merged = sorted(rrf.keys(), key=lambda i: -rrf[i])
    return [rows_by_id[i] for i in merged if i in rows_by_id]


_cross_encoder: Any = None


def cross_encoder_rerank_optional(query: str, rows: list[sqlite3.Row], top_n: int = 28) -> list[sqlite3.Row]:
    """可选 CrossEncoder 精排（UBOX_RERANK_MODEL）；未配置或失败则原序截断。"""
    mname = _str_env("UBOX_RERANK_MODEL", "")
    if not mname or not rows:
        return rows[: max(top_n, 12)]
    global _cross_encoder
    try:
        from sentence_transformers import CrossEncoder

        if _cross_encoder is None:
            _cross_encoder = CrossEncoder(mname)
        pairs: list[tuple[str, str]] = []
        for r in rows[: min(48, len(rows))]:
            blob = ((r["title"] or "") + " " + (r["abstract_text"] or ""))[:1200]
            pairs.append((query[:800], blob))
        scores = _cross_encoder.predict(pairs, show_progress_bar=False)
        scored_rows = list(zip([float(s) for s in scores], rows[: len(pairs)]))
        scored_rows.sort(key=lambda x: -x[0])
        return [r for _, r in scored_rows[:top_n]]
    except Exception:
        return rows[:top_n]


def extract_query_keywords(user_query: str, genes: list[str]) -> list[str]:
    """用于 UI 展示的关键词/实体（非严格 NLP）。"""
    q = (user_query or "").strip()
    if not q:
        return []
    toks = set()
    for g in genes:
        toks.add(g)
    for t in re.findall(r"[A-Za-z][A-Za-z0-9.-]{2,}", q):
        if len(t) <= 48:
            toks.add(t)
    for t in re.findall(r"[\u4e00-\u9fff]{2,}", q):
        if len(t) <= 20:
            toks.add(t)
    for key in ("drought", "salt", "stress", "immunity", "Arabidopsis", "rice", "maize", "wheat", "tomato"):
        if re.search(r"\b" + re.escape(key) + r"\b", q, re.I):
            toks.add(key)
    return sorted(toks, key=lambda x: (-len(x), x))[:24]


def extract_taxa_terms(user_query: str) -> list[str]:
    q = user_query or ""
    out: list[str] = []
    pairs = (
        ("Arabidopsis thaliana", r"Arabidopsis|拟南芥"),
        ("Oryza sativa", r"\brice\b|水稻|Oryza"),
        ("Zea mays", r"\bmaize\b|玉米|Zea\s*mays"),
        ("Triticum aestivum", r"\bwheat\b|小麦"),
        ("Nicotiana tabacum", r"tobacco|烟草"),
        ("Solanum lycopersicum", r"tomato|番茄"),
    )
    for label, pat in pairs:
        if re.search(pat, q, re.I):
            out.append(label)
    return out[:6]
