"""
科研对话记忆：Session 消息 + 研究上下文（基因/物种/主题/摘要），供连续问答继承指代。
持久化 SQLite；长对话触发摘要压缩。不依赖 LangChain。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

MAX_MESSAGES_BEFORE_SUMMARY = 22
MESSAGES_KEEP_AFTER_SUMMARY = 10
MAX_SNAPSHOTS_PER_SESSION = 30


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_research_memory_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_sessions (
            id TEXT PRIMARY KEY,
            owner_key TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '研究对话',
            context_json TEXT NOT NULL DEFAULT '{}',
            rolling_summary TEXT,
            updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rs_owner ON research_sessions(owner_key, updated_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_session_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            meta_json TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rsm_session ON research_session_messages(session_id, id)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_workspace_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            label TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rwss_session ON research_workspace_snapshots(session_id, created_at)")


def owner_key_from_flask_session(sess: dict[str, Any]) -> str:
    if hasattr(sess, "permanent"):
        try:
            sess.permanent = True
        except Exception:
            pass
    u = (sess.get("username") or "").strip()
    if u:
        return "user:" + u
    oid = sess.get("research_owner_id")
    if not oid:
        oid = str(uuid.uuid4())
        sess["research_owner_id"] = oid
    return "anon:" + str(oid)


def get_or_create_active_session(conn: sqlite3.Connection, owner_key: str, sess: dict[str, Any]) -> str:
    sid = (sess.get("research_session_id") or "").strip()
    if sid:
        row = conn.execute(
            "SELECT id FROM research_sessions WHERE id = ? AND owner_key = ?",
            (sid, owner_key),
        ).fetchone()
        if row:
            return sid
    new_id = str(uuid.uuid4())
    now = _utc_now()
    ctx = {
        "genes": [],
        "species": None,
        "topic": None,
        "recent_pmids": [],
        "recent_liter_ids": [],
        "favorite_genes": [],
        "last_answer_mode": None,
    }
    conn.execute(
        """
        INSERT INTO research_sessions (id, owner_key, title, context_json, rolling_summary, updated_at, created_at)
        VALUES (?, ?, ?, ?, NULL, ?, ?)
        """,
        (new_id, owner_key, "研究对话", json.dumps(ctx, ensure_ascii=False), now, now),
    )
    conn.commit()
    sess["research_session_id"] = new_id
    return new_id


def list_sessions(conn: sqlite3.Connection, owner_key: str, *, limit: int = 14) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, title, updated_at, created_at
        FROM research_sessions
        WHERE owner_key = ?
        ORDER BY datetime(updated_at) DESC
        LIMIT ?
        """,
        (owner_key, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def activate_session(conn: sqlite3.Connection, owner_key: str, sess: dict[str, Any], session_id: str) -> bool:
    row = conn.execute(
        "SELECT id FROM research_sessions WHERE id = ? AND owner_key = ?",
        (session_id, owner_key),
    ).fetchone()
    if not row:
        return False
    sess["research_session_id"] = session_id
    return True


def new_session(conn: sqlite3.Connection, owner_key: str, sess: dict[str, Any], title: str = "新研究对话") -> str:
    new_id = str(uuid.uuid4())
    now = _utc_now()
    ctx = {
        "genes": [],
        "species": None,
        "topic": None,
        "recent_pmids": [],
        "recent_liter_ids": [],
        "favorite_genes": [],
        "last_answer_mode": None,
    }
    conn.execute(
        """
        INSERT INTO research_sessions (id, owner_key, title, context_json, rolling_summary, updated_at, created_at)
        VALUES (?, ?, ?, ?, NULL, ?, ?)
        """,
        (new_id, owner_key, title[:120], json.dumps(ctx, ensure_ascii=False), now, now),
    )
    conn.commit()
    sess["research_session_id"] = new_id
    return new_id


def update_session_title(conn: sqlite3.Connection, owner_key: str, session_id: str, title: str) -> bool:
    cur = conn.execute(
        "UPDATE research_sessions SET title = ?, updated_at = ? WHERE id = ? AND owner_key = ?",
        (title[:160], _utc_now(), session_id, owner_key),
    )
    conn.commit()
    return cur.rowcount > 0


def _load_context(conn: sqlite3.Connection, session_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT context_json, rolling_summary FROM research_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        return {
            "genes": [],
            "species": None,
            "topic": None,
            "recent_pmids": [],
            "recent_liter_ids": [],
            "favorite_genes": [],
            "last_answer_mode": None,
        }
    try:
        ctx = json.loads(row["context_json"] or "{}")
    except json.JSONDecodeError:
        ctx = {}
    if not isinstance(ctx, dict):
        ctx = {}
    for k in ("genes", "recent_pmids", "recent_liter_ids", "favorite_genes"):
        if k not in ctx or not isinstance(ctx[k], list):
            ctx[k] = []
    for k in ("species", "topic", "last_answer_mode"):
        if k not in ctx:
            ctx[k] = None
    return ctx


def _save_context(conn: sqlite3.Connection, session_id: str, ctx: dict[str, Any], rolling: str | None) -> None:
    conn.execute(
        "UPDATE research_sessions SET context_json = ?, rolling_summary = ?, updated_at = ? WHERE id = ?",
        (json.dumps(ctx, ensure_ascii=False), rolling, _utc_now(), session_id),
    )
    conn.commit()


def build_retrieval_blob(ctx: dict[str, Any], rolling_summary: str | None) -> str:
    lines: list[str] = []
    if ctx.get("genes"):
        lines.append("Context genes (session): " + ", ".join(str(x) for x in ctx["genes"][:16]))
    if ctx.get("favorite_genes"):
        lines.append("Favorite genes (workspace): " + ", ".join(str(x) for x in ctx["favorite_genes"][:12]))
    if ctx.get("species"):
        lines.append("Context species (session): " + str(ctx["species"]))
    if ctx.get("topic"):
        lines.append("Research focus (session): " + str(ctx["topic"])[:200])
    if rolling_summary and rolling_summary.strip():
        lines.append("Earlier dialogue summary:\n" + rolling_summary.strip()[:1600])
    return "\n".join(lines).strip()


def load_recent_messages_for_prompt(conn: sqlite3.Connection, session_id: str, *, max_pairs: int = 6) -> str:
    lim = max(2, max_pairs * 2 + 2)
    rows = conn.execute(
        """
        SELECT role, content FROM research_session_messages
        WHERE session_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (session_id, lim),
    ).fetchall()
    if not rows:
        return ""
    chunks: list[str] = []
    for r in reversed(rows):
        role = (r["role"] or "").strip()
        body = (r["content"] or "").strip()
        if not body:
            continue
        tag = "用户" if role == "user" else ("助手" if role == "assistant" else role)
        chunks.append(f"【{tag}】\n{body[:2800]}")
    return "\n\n".join(chunks).strip()


def format_memory_for_llm(conn: sqlite3.Connection, session_id: str, owner_key: str | None = None) -> str:
    row = conn.execute(
        "SELECT context_json, rolling_summary FROM research_sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if not row:
        return ""
    try:
        ctx = json.loads(row["context_json"] or "{}")
    except json.JSONDecodeError:
        ctx = {}
    if not isinstance(ctx, dict):
        ctx = {}
    parts: list[str] = []
    if ctx.get("genes"):
        parts.append("当前关注基因：" + "、".join(str(x) for x in ctx["genes"][:14]))
    if ctx.get("species"):
        parts.append("当前物种语境：" + str(ctx["species"]))
    if ctx.get("topic"):
        parts.append("研究方向关键词：" + str(ctx["topic"])[:180])
    if ctx.get("favorite_genes"):
        parts.append("收藏基因：" + "、".join(str(x) for x in ctx["favorite_genes"][:10]))
    rs = (row["rolling_summary"] or "").strip()
    if rs:
        parts.append("历史对话摘要：\n" + rs[:1200])
    turns = load_recent_messages_for_prompt(conn, session_id, max_pairs=5)
    if turns:
        parts.append("最近已完成对话轮次：\n" + turns)
    if owner_key:
        try:
            import research_workspace as rw

            ps = rw.personalized_profile_prompt_snippet(conn, owner_key)
            if ps:
                parts.append("【个性化科研画像（工作台）】\n" + ps)
        except Exception:
            pass
    return "\n\n".join(parts).strip()


def append_user_message(conn: sqlite3.Connection, session_id: str, content: str) -> None:
    conn.execute(
        """
        INSERT INTO research_session_messages (session_id, role, content, meta_json, created_at)
        VALUES (?, 'user', ?, NULL, datetime('now'))
        """,
        (session_id, content[:12000]),
    )
    conn.execute("UPDATE research_sessions SET updated_at = ? WHERE id = ?", (_utc_now(), session_id))
    conn.commit()


def append_assistant_message(conn: sqlite3.Connection, session_id: str, content: str, meta: dict[str, Any] | None = None) -> None:
    meta_s = json.dumps(meta or {}, ensure_ascii=False)[:8000]
    conn.execute(
        """
        INSERT INTO research_session_messages (session_id, role, content, meta_json, created_at)
        VALUES (?, 'assistant', ?, ?, datetime('now'))
        """,
        (session_id, content[:24000], meta_s),
    )
    conn.execute("UPDATE research_sessions SET updated_at = ? WHERE id = ?", (_utc_now(), session_id))
    conn.commit()


def record_turn(
    conn: sqlite3.Connection,
    session_id: str,
    user_query: str,
    block: dict[str, Any],
) -> None:
    """在一轮完成后写入 user/assistant 并刷新研究上下文。"""
    append_user_message(conn, session_id, user_query)
    ans = (block.get("answer") or "")[:20000]
    meta = {
        "answer_mode": block.get("answer_mode"),
        "gene": block.get("gene"),
        "genes": block.get("genes"),
        "confidence": block.get("confidence"),
        "evidence_level": block.get("evidence_level"),
        "citations": [
            {"idx": c.get("idx"), "pmid": c.get("pmid"), "title": (c.get("title") or "")[:120]}
            for c in (block.get("citations") or [])[:16]
        ],
    }
    append_assistant_message(conn, session_id, ans, meta)
    update_context_from_answer_block(conn, session_id, user_query, block)
    maybe_summarize_session(conn, session_id)


def update_context_from_answer_block(
    conn: sqlite3.Connection,
    session_id: str,
    user_query: str,
    block: dict[str, Any],
) -> None:
    ctx = _load_context(conn, session_id)
    row = conn.execute("SELECT rolling_summary FROM research_sessions WHERE id = ?", (session_id,)).fetchone()
    rolling = (row["rolling_summary"] if row else None) or None

    genes = list(ctx.get("genes") or [])
    for g in block.get("genes") or []:
        g = str(g).strip()
        if g and g not in genes:
            genes.insert(0, g)
    gl = block.get("gene")
    if gl and str(gl).strip() and str(gl) not in genes:
        genes.insert(0, str(gl).strip())
    genes = genes[:24]

    sp = block.get("kg_species_hint") or ctx.get("species")
    if sp:
        ctx["species"] = str(sp).strip()[:120]

    kws = block.get("keywords") or []
    if kws:
        ctx["topic"] = "、".join(str(x) for x in kws[:10])[:200]

    pmids: list[str] = []
    lids: list[int] = []
    for c in block.get("citations") or []:
        pm = (c.get("pmid") or "").strip()
        if pm and pm not in pmids:
            pmids.append(pm)
        try:
            lid = int(c.get("liter_id") or 0)
            if lid and lid not in lids:
                lids.append(lid)
        except (TypeError, ValueError):
            pass
    ctx["genes"] = genes
    ctx["recent_pmids"] = (pmids + (ctx.get("recent_pmids") or []))[:24]
    ctx["recent_liter_ids"] = (lids + (ctx.get("recent_liter_ids") or []))[:24]
    ctx["last_answer_mode"] = (block.get("answer_mode") or "")[:32]

    fav = list(ctx.get("favorite_genes") or [])
    ctx["favorite_genes"] = fav[:40]

    _save_context(conn, session_id, ctx, rolling)


def maybe_summarize_session(conn: sqlite3.Connection, session_id: str) -> None:
    n_row = conn.execute(
        "SELECT COUNT(*) AS c FROM research_session_messages WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    n = int(n_row["c"]) if n_row else 0
    if n < MAX_MESSAGES_BEFORE_SUMMARY:
        return
    try:
        from literature_llm import llm_enabled, summarize_conversation_block
    except ImportError:
        return
    if not llm_enabled():
        return
    keep_n = MESSAGES_KEEP_AFTER_SUMMARY
    old_rows = conn.execute(
        """
        SELECT id, role, content FROM research_session_messages
        WHERE session_id = ?
        ORDER BY id ASC
        LIMIT ?
        """,
        (session_id, max(0, n - keep_n)),
    ).fetchall()
    if len(old_rows) < 6:
        return
    blob = "\n\n".join(f"{r['role']}: {(r['content'] or '')[:1800]}" for r in old_rows)
    summary = summarize_conversation_block(blob)
    if not summary or len(summary) < 20:
        return
    row = conn.execute("SELECT rolling_summary FROM research_sessions WHERE id = ?", (session_id,)).fetchone()
    old = (row["rolling_summary"] or "").strip() if row else ""
    merged = (old + "\n\n" + summary).strip()[-6000:]
    ids = [int(r["id"]) for r in old_rows]
    qmarks = ",".join("?" * len(ids))
    conn.execute(f"DELETE FROM research_session_messages WHERE id IN ({qmarks})", tuple(ids))
    conn.execute(
        "UPDATE research_sessions SET rolling_summary = ?, updated_at = ? WHERE id = ?",
        (merged, _utc_now(), session_id),
    )
    conn.commit()


def add_favorite_gene(conn: sqlite3.Connection, owner_key: str, session_id: str, gene: str) -> bool:
    row = conn.execute(
        "SELECT context_json, rolling_summary FROM research_sessions WHERE id = ? AND owner_key = ?",
        (session_id, owner_key),
    ).fetchone()
    if not row:
        return False
    try:
        ctx = json.loads(row["context_json"] or "{}")
    except json.JSONDecodeError:
        ctx = {}
    if not isinstance(ctx, dict):
        ctx = {}
    fav = list(ctx.get("favorite_genes") or [])
    g = gene.strip()
    if g and g not in fav:
        fav.insert(0, g)
    ctx["favorite_genes"] = fav[:40]
    conn.execute(
        "UPDATE research_sessions SET context_json = ?, updated_at = ? WHERE id = ? AND owner_key = ?",
        (json.dumps(ctx, ensure_ascii=False), _utc_now(), session_id, owner_key),
    )
    conn.commit()
    return True


def remove_favorite_gene(conn: sqlite3.Connection, owner_key: str, session_id: str, gene: str) -> bool:
    row = conn.execute(
        "SELECT context_json, rolling_summary FROM research_sessions WHERE id = ? AND owner_key = ?",
        (session_id, owner_key),
    ).fetchone()
    if not row:
        return False
    try:
        ctx = json.loads(row["context_json"] or "{}")
    except json.JSONDecodeError:
        ctx = {}
    fav = [x for x in (ctx.get("favorite_genes") or []) if str(x).lower() != gene.strip().lower()]
    ctx["favorite_genes"] = fav
    conn.execute(
        "UPDATE research_sessions SET context_json = ?, updated_at = ? WHERE id = ? AND owner_key = ?",
        (json.dumps(ctx, ensure_ascii=False), _utc_now(), session_id, owner_key),
    )
    conn.commit()
    return True


def save_snapshot(
    conn: sqlite3.Connection,
    owner_key: str,
    session_id: str,
    label: str,
    payload: dict[str, Any],
) -> int | None:
    row = conn.execute(
        "SELECT id FROM research_sessions WHERE id = ? AND owner_key = ?",
        (session_id, owner_key),
    ).fetchone()
    if not row:
        return None
    conn.execute(
        """
        INSERT INTO research_workspace_snapshots (session_id, label, payload_json, created_at)
        VALUES (?, ?, ?, datetime('now'))
        """,
        (session_id, label[:160], json.dumps(payload, ensure_ascii=False)[:48000]),
    )
    conn.commit()
    rid = int(conn.execute("SELECT last_insert_rowid() AS x").fetchone()["x"])
    return rid


def list_snapshots(conn: sqlite3.Connection, owner_key: str, session_id: str, *, limit: int = 12) -> list[dict[str, Any]]:
    row = conn.execute(
        "SELECT id FROM research_sessions WHERE id = ? AND owner_key = ?",
        (session_id, owner_key),
    ).fetchone()
    if not row:
        return []
    rows = conn.execute(
        """
        SELECT id, label, created_at FROM research_workspace_snapshots
        WHERE session_id = ?
        ORDER BY datetime(created_at) DESC
        LIMIT ?
        """,
        (session_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_session_brief(conn: sqlite3.Connection, owner_key: str, session_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, title, context_json, rolling_summary, updated_at
        FROM research_sessions WHERE id = ? AND owner_key = ?
        """,
        (session_id, owner_key),
    ).fetchone()
    if not row:
        return None
    try:
        ctx = json.loads(row["context_json"] or "{}")
    except json.JSONDecodeError:
        ctx = {}
    return {
        "id": row["id"],
        "title": row["title"],
        "context": ctx,
        "rolling_summary": row["rolling_summary"],
        "updated_at": row["updated_at"],
    }
