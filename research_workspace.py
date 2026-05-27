"""
My Research Workspace：研究项目、科研产物（报告/文献/图谱/Agent 轨迹等）与用户科研画像（个性化助手）。
与 research_sessions 互补：会话负责对话记忆，项目负责长期资产沉淀。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from research_memory import _utc_now


def ensure_workspace_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_projects (
            id TEXT PRIMARY KEY,
            owner_key TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            theme TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rp_owner ON research_projects(owner_key, updated_at)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_artifacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_key TEXT NOT NULL,
            project_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            summary TEXT,
            payload_json TEXT NOT NULL DEFAULT '{}',
            session_id TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ra_proj ON research_artifacts(owner_key, project_id, created_at DESC)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS research_user_profile (
            owner_key TEXT PRIMARY KEY,
            profile_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        )
        """
    )
    try:
        cols = {c["name"] for c in conn.execute("PRAGMA table_info(research_sessions)").fetchall()}
        if "project_id" not in cols:
            conn.execute("ALTER TABLE research_sessions ADD COLUMN project_id TEXT")
    except sqlite3.OperationalError:
        pass
    conn.commit()


def list_projects(conn: sqlite3.Connection, owner_key: str, *, limit: int = 40) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, name, description, theme, created_at, updated_at
        FROM research_projects WHERE owner_key = ?
        ORDER BY datetime(updated_at) DESC LIMIT ?
        """,
        (owner_key, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def create_project(
    conn: sqlite3.Connection,
    owner_key: str,
    *,
    name: str,
    description: str = "",
    theme: str = "",
) -> str:
    pid = str(uuid.uuid4())
    now = _utc_now()
    conn.execute(
        """
        INSERT INTO research_projects (id, owner_key, name, description, theme, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (pid, owner_key, name[:200], (description or "")[:2000], (theme or "")[:500], now, now),
    )
    conn.commit()
    return pid


def get_project(conn: sqlite3.Connection, owner_key: str, project_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM research_projects WHERE id = ? AND owner_key = ?",
        (project_id, owner_key),
    ).fetchone()
    return dict(row) if row else None


def update_project(
    conn: sqlite3.Connection,
    owner_key: str,
    project_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    theme: str | None = None,
) -> bool:
    p = get_project(conn, owner_key, project_id)
    if not p:
        return False
    nm = name if name is not None else p["name"]
    desc = description if description is not None else (p.get("description") or "")
    th = theme if theme is not None else (p.get("theme") or "")
    conn.execute(
        "UPDATE research_projects SET name=?, description=?, theme=?, updated_at=? WHERE id=? AND owner_key=?",
        (nm[:200], desc[:2000], th[:500], _utc_now(), project_id, owner_key),
    )
    conn.commit()
    return True


def link_session_to_project(conn: sqlite3.Connection, owner_key: str, session_id: str, project_id: str | None) -> bool:
    if project_id:
        pr = get_project(conn, owner_key, project_id)
        if not pr:
            return False
    cur = conn.execute(
        "UPDATE research_sessions SET project_id = ?, updated_at = ? WHERE id = ? AND owner_key = ?",
        (project_id, _utc_now(), session_id, owner_key),
    )
    conn.commit()
    return cur.rowcount > 0


def add_artifact(
    conn: sqlite3.Connection,
    owner_key: str,
    project_id: str,
    *,
    kind: str,
    title: str,
    summary: str = "",
    payload: dict[str, Any] | None = None,
    session_id: str | None = None,
) -> int | None:
    if not get_project(conn, owner_key, project_id):
        return None
    conn.execute(
        """
        INSERT INTO research_artifacts (owner_key, project_id, kind, title, summary, payload_json, session_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
        """,
        (
            owner_key,
            project_id,
            kind[:64],
            title[:240],
            (summary or "")[:1200],
            json.dumps(payload or {}, ensure_ascii=False)[:120000],
            session_id,
        ),
    )
    conn.commit()
    rid = int(conn.execute("SELECT last_insert_rowid() AS x").fetchone()["x"])
    conn.execute(
        "UPDATE research_projects SET updated_at = ? WHERE id = ? AND owner_key = ?",
        (_utc_now(), project_id, owner_key),
    )
    conn.commit()
    return rid


def list_artifacts(conn: sqlite3.Connection, owner_key: str, project_id: str, *, limit: int = 80) -> list[dict[str, Any]]:
    if not get_project(conn, owner_key, project_id):
        return []
    rows = conn.execute(
        """
        SELECT id, kind, title, summary, session_id, created_at
        FROM research_artifacts WHERE owner_key = ? AND project_id = ?
        ORDER BY datetime(created_at) DESC LIMIT ?
        """,
        (owner_key, project_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_artifact(conn: sqlite3.Connection, owner_key: str, artifact_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM research_artifacts WHERE id = ? AND owner_key = ?",
        (artifact_id, owner_key),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    try:
        d["payload"] = json.loads(d.get("payload_json") or "{}")
    except json.JSONDecodeError:
        d["payload"] = {}
    return d


def get_user_profile(conn: sqlite3.Connection, owner_key: str) -> dict[str, Any]:
    row = conn.execute("SELECT profile_json FROM research_user_profile WHERE owner_key = ?", (owner_key,)).fetchone()
    if not row:
        return {
            "research_directions": [],
            "preferred_species": "",
            "active_project_id": "",
            "notes": "",
        }
    try:
        p = json.loads(row["profile_json"] or "{}")
    except json.JSONDecodeError:
        p = {}
    if not isinstance(p, dict):
        p = {}
    p.setdefault("research_directions", [])
    p.setdefault("preferred_species", "")
    p.setdefault("active_project_id", "")
    p.setdefault("notes", "")
    return p


def set_user_profile(conn: sqlite3.Connection, owner_key: str, profile: dict[str, Any]) -> None:
    now = _utc_now()
    conn.execute(
        """
        INSERT INTO research_user_profile (owner_key, profile_json, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(owner_key) DO UPDATE SET profile_json = excluded.profile_json, updated_at = excluded.updated_at
        """,
        (owner_key, json.dumps(profile, ensure_ascii=False)[:16000], now),
    )
    conn.commit()


def personalized_profile_prompt_snippet(conn: sqlite3.Connection, owner_key: str) -> str:
    """供 LLM 使用的用户长期科研画像（短文本）。"""
    p = get_user_profile(conn, owner_key)
    lines: list[str] = []
    if p.get("research_directions"):
        lines.append("用户标注的研究方向/关键词：" + "、".join(str(x) for x in p["research_directions"][:12]))
    if (p.get("preferred_species") or "").strip():
        lines.append("偏好物种：" + str(p["preferred_species"]).strip()[:120])
    if (p.get("active_project_id") or "").strip():
        lines.append("当前活跃项目 ID：" + str(p["active_project_id"]).strip()[:80])
    if (p.get("notes") or "").strip():
        lines.append("用户备注：" + str(p["notes"]).strip()[:400])
    return "\n".join(lines).strip()
