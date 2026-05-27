"""
PPT Agent：读取 Word（.docx）→ 总结提炼 → 生成 PowerPoint（.pptx）。
LLM 可选（UBOX_LLM_ENABLED=1）；未启用时使用规则分段摘要。
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
PPT_DATA_DIR = BASE_DIR / "data" / "ppt_agent"
UPLOAD_DIR = PPT_DATA_DIR / "uploads"
OUTPUT_DIR = PPT_DATA_DIR / "outputs"

MAX_DOCX_BYTES = 12 * 1024 * 1024
MAX_TEXT_CHARS = 48000
DEFAULT_MAX_SLIDES = 12


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ppt_stack_available() -> dict[str, bool]:
    docx_ok = False
    pptx_ok = False
    try:
        from docx import Document  # noqa: F401

        docx_ok = True
    except ImportError:
        pass
    try:
        from pptx import Presentation  # noqa: F401

        pptx_ok = True
    except ImportError:
        pass
    return {"docx": docx_ok, "pptx": pptx_ok}


def ppt_status_message() -> str:
    st = ppt_stack_available()
    if not st["docx"]:
        return "缺少 python-docx，无法读取 Word。请 pip install python-docx"
    if not st["pptx"]:
        return "缺少 python-pptx，无法生成 PPT。请 pip install python-pptx"
    from literature_llm import llm_enabled

    if llm_enabled():
        return "PPT Agent 已就绪：Word 解析 + LLM 智能总结 + PPT 生成。"
    return "PPT Agent 已就绪（规则摘要模式）。启用 UBOX_LLM_ENABLED=1 可获得更智能的幻灯片结构。"


def ensure_ppt_agent_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ppt_agent_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_uuid TEXT NOT NULL UNIQUE,
            source_filename TEXT NOT NULL,
            deck_title TEXT,
            slide_count INTEGER NOT NULL DEFAULT 0,
            summary_text TEXT,
            outline_json TEXT,
            status TEXT NOT NULL DEFAULT 'queued',
            llm_used INTEGER NOT NULL DEFAULT 0,
            error_text TEXT,
            upload_path TEXT,
            output_path TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            finished_at TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ppt_agent_created ON ppt_agent_jobs(created_at DESC)")


def _heading_level(style_name: str) -> int:
    s = (style_name or "").lower()
    if "title" in s or "heading 1" in s or s == "标题 1" or s == "标题":
        return 1
    if "heading 2" in s or s == "标题 2":
        return 2
    if "heading 3" in s or s == "标题 3":
        return 3
    return 0


def extract_docx(content: bytes) -> dict[str, Any]:
    from docx import Document

    if len(content) > MAX_DOCX_BYTES:
        raise ValueError(f"Word 文件过大（上限 {MAX_DOCX_BYTES // (1024 * 1024)} MB）")
    doc = Document(BytesIO(content))
    blocks: list[dict[str, Any]] = []
    for para in doc.paragraphs:
        text = (para.text or "").strip()
        if not text:
            continue
        style_name = para.style.name if para.style is not None else ""
        blocks.append({"text": text, "level": _heading_level(style_name)})
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if (c.text or "").strip()]
            if cells:
                blocks.append({"text": " · ".join(cells), "level": 0, "from_table": True})
    if not blocks:
        raise ValueError("Word 文档中未提取到有效文本，请确认不是空文档。")
    full_text = "\n".join(b["text"] for b in blocks)
    if len(full_text) > MAX_TEXT_CHARS:
        full_text = full_text[:MAX_TEXT_CHARS] + "\n…（正文已截断）"
        blocks = blocks[: max(1, len(blocks) * MAX_TEXT_CHARS // max(len(full_text), 1))]
    title = blocks[0]["text"][:120]
    for b in blocks:
        if b.get("level") == 1:
            title = b["text"][:120]
            break
    return {
        "title": title,
        "blocks": blocks,
        "full_text": full_text,
        "char_count": len(full_text),
        "paragraph_count": len(blocks),
    }


def _split_bullet(text: str, max_len: int = 220) -> list[str]:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    if len(text) <= max_len:
        return [text]
    parts = re.split(r"(?<=[。；;！!？?])\s*", text)
    out: list[str] = []
    buf = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(buf) + len(p) + 1 <= max_len:
            buf = (buf + " " + p).strip()
        else:
            if buf:
                out.append(buf)
            buf = p[:max_len]
    if buf:
        out.append(buf)
    return out[:6]


def heuristic_slide_plan(doc: dict[str, Any], *, max_slides: int = DEFAULT_MAX_SLIDES) -> dict[str, Any]:
    blocks = doc.get("blocks") or []
    deck_title = (doc.get("title") or "文档摘要").strip()
    slides: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if current and current.get("bullets"):
            slides.append(current)
        current = None

    for b in blocks:
        text = b["text"]
        level = int(b.get("level") or 0)
        if level >= 1 and len(slides) + (1 if current else 0) < max_slides - 1:
            flush()
            current = {"title": text[:100], "bullets": [], "speaker_notes": ""}
            continue
        if current is None:
            current = {"title": "内容概览" if not slides else "续", "bullets": [], "speaker_notes": ""}
        for line in _split_bullet(text):
            if len(current["bullets"]) >= 5:
                flush()
                current = {"title": "续", "bullets": [line], "speaker_notes": ""}
            else:
                current["bullets"].append(line)
        if len(slides) >= max_slides - 1:
            break
    flush()

    if not slides:
        chunks = _split_bullet(doc.get("full_text") or "", max_len=180)
        for i in range(0, min(len(chunks), max_slides - 1), 4):
            slides.append(
                {
                    "title": f"要点 {len(slides) + 1}",
                    "bullets": chunks[i : i + 4],
                    "speaker_notes": "",
                }
            )

    slides = slides[: max(1, max_slides - 1)]
    summary_lines = [f"- {s['title']}: " + "；".join(s["bullets"][:2]) for s in slides[:5]]
    return {
        "deck_title": deck_title,
        "subtitle": f"由 Word 自动提炼 · {doc.get('paragraph_count', 0)} 段",
        "slides": slides,
        "summary_text": "\n".join(summary_lines),
        "llm_used": False,
    }


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    if not raw:
        return None
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.I)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(text[start : end + 1])
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def llm_slide_plan(doc: dict[str, Any], *, max_slides: int = DEFAULT_MAX_SLIDES) -> dict[str, Any] | None:
    from literature_llm import _int_env, _run_chat_non_stream, llm_enabled

    if not llm_enabled():
        return None
    full = (doc.get("full_text") or "").strip()[:14000]
    title_hint = (doc.get("title") or "").strip()
    timeout = float(_int_env("UBOX_LLM_TIMEOUT", 180))
    sys = (
        "你是专业的学术汇报助手。根据用户提供的 Word 文档正文，提炼为演示文稿大纲。\n"
        "只输出一个 JSON 对象，禁止 Markdown 围栏外其它文字。\n"
        "Schema:\n"
        '{"deck_title":"演示总标题","subtitle":"副标题","summary_text":"200字以内中文摘要",'
        '"slides":[{"title":"页标题","bullets":["要点1","要点2"],"speaker_notes":"可选备注"}]}\n'
        f"约束：slides 数量 {max(4, max_slides - 2)} 到 {max_slides} 页；每页 bullets 3–5 条；"
        "语言与原文一致（中文文档用中文）；不得编造原文没有的数据。"
    )
    user = f"文档标题提示：{title_hint}\n\n正文：\n{full}"
    try:
        raw = _run_chat_non_stream([{"role": "system", "content": sys}, {"role": "user", "content": user}], timeout=timeout)
    except Exception:
        return None
    obj = _extract_json_object(raw)
    if not obj or not isinstance(obj.get("slides"), list):
        return None
    slides: list[dict[str, Any]] = []
    for item in obj["slides"][:max_slides]:
        if not isinstance(item, dict):
            continue
        bullets = item.get("bullets") if isinstance(item.get("bullets"), list) else []
        bullets = [str(x).strip() for x in bullets if str(x).strip()][:6]
        t = str(item.get("title") or "未命名").strip()[:100]
        if not bullets and t:
            bullets = [t]
        if not t and not bullets:
            continue
        slides.append(
            {
                "title": t or "内容",
                "bullets": bullets or ["（无要点）"],
                "speaker_notes": str(item.get("speaker_notes") or "")[:500],
            }
        )
    if not slides:
        return None
    return {
        "deck_title": str(obj.get("deck_title") or title_hint or "文档汇报")[:120],
        "subtitle": str(obj.get("subtitle") or "AI 智能总结")[:160],
        "slides": slides,
        "summary_text": str(obj.get("summary_text") or "")[:2000],
        "llm_used": True,
    }


def build_pptx_bytes(plan: dict[str, Any]) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    def _style_title(shape, *, size: int = 32, bold: bool = True) -> None:
        if not shape.has_text_frame:
            return
        for p in shape.text_frame.paragraphs:
            p.font.size = Pt(size)
            p.font.bold = bold
            p.font.color.rgb = RGBColor(0x1e, 0x3a, 0x5f)

    # 封面
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = (plan.get("deck_title") or "演示文稿")[:120]
    sub = slide.placeholders[1]
    sub.text = (plan.get("subtitle") or "")[:200]
    _style_title(slide.shapes.title, size=36)
    for p in sub.text_frame.paragraphs:
        p.font.size = Pt(18)
        p.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    for item in plan.get("slides") or []:
        if not isinstance(item, dict):
            continue
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = str(item.get("title") or "内容")[:100]
        _style_title(s.shapes.title, size=28)
        body = s.placeholders[1].text_frame
        body.clear()
        bullets = item.get("bullets") or []
        for i, b in enumerate(bullets[:6]):
            para = body.paragraphs[0] if i == 0 else body.add_paragraph()
            para.text = str(b)[:300]
            para.level = 0
            para.font.size = Pt(20)
            para.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
        notes = (item.get("speaker_notes") or "").strip()
        if notes:
            s.notes_slide.notes_text_frame.text = notes[:1500]

    bio = BytesIO()
    prs.save(bio)
    return bio.getvalue()


def run_ppt_agent(
    conn: sqlite3.Connection,
    *,
    file_bytes: bytes,
    filename: str,
    created_by: str,
    max_slides: int = DEFAULT_MAX_SLIDES,
) -> dict[str, Any]:
    ensure_ppt_agent_schema(conn)
    st = ppt_stack_available()
    if not st["docx"] or not st["pptx"]:
        return {"ok": False, "error": ppt_status_message()}

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    job_uuid = uuid.uuid4().hex
    safe_name = re.sub(r"[^\w.\-]+", "_", filename or "document.docx")[:120]
    upload_path = UPLOAD_DIR / f"{job_uuid}_{safe_name}"
    output_path = OUTPUT_DIR / f"{job_uuid}.pptx"

    cur = conn.execute(
        """
        INSERT INTO ppt_agent_jobs (job_uuid, source_filename, status, upload_path, output_path, created_by, created_at)
        VALUES (?, ?, 'running', ?, ?, ?, ?)
        """,
        (job_uuid, safe_name, str(upload_path), str(output_path), created_by, _utc_now()),
    )
    job_id = int(cur.lastrowid)

    try:
        upload_path.write_bytes(file_bytes)
        doc = extract_docx(file_bytes)
        max_slides = max(5, min(24, int(max_slides or DEFAULT_MAX_SLIDES)))
        plan = llm_slide_plan(doc, max_slides=max_slides) or heuristic_slide_plan(doc, max_slides=max_slides)
        ppt_bytes = build_pptx_bytes(plan)
        output_path.write_bytes(ppt_bytes)
        outline_json = json.dumps(plan, ensure_ascii=False)
        conn.execute(
            """
            UPDATE ppt_agent_jobs SET
                status = 'completed',
                deck_title = ?,
                slide_count = ?,
                summary_text = ?,
                outline_json = ?,
                llm_used = ?,
                finished_at = ?
            WHERE id = ?
            """,
            (
                plan.get("deck_title"),
                len(plan.get("slides") or []) + 1,
                plan.get("summary_text"),
                outline_json,
                1 if plan.get("llm_used") else 0,
                _utc_now(),
                job_id,
            ),
        )
        conn.commit()
        return {
            "ok": True,
            "job_id": job_id,
            "job_uuid": job_uuid,
            "deck_title": plan.get("deck_title"),
            "slide_count": len(plan.get("slides") or []) + 1,
            "summary_text": plan.get("summary_text"),
            "outline": plan,
            "llm_used": bool(plan.get("llm_used")),
            "download_name": f"{_safe_download_stem(plan.get('deck_title'))}.pptx",
        }
    except Exception as exc:
        conn.execute(
            """
            UPDATE ppt_agent_jobs SET status = 'failed', error_text = ?, finished_at = ? WHERE id = ?
            """,
            (str(exc)[:800], _utc_now(), job_id),
        )
        conn.commit()
        return {"ok": False, "job_id": job_id, "error": str(exc)}


def _safe_download_stem(title: str | None) -> str:
    t = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", (title or "presentation").strip())[:60]
    return t or "presentation"


def list_ppt_jobs(conn: sqlite3.Connection, *, limit: int = 12) -> list[sqlite3.Row]:
    ensure_ppt_agent_schema(conn)
    return conn.execute(
        """
        SELECT id, job_uuid, source_filename, deck_title, slide_count, summary_text,
               status, llm_used, error_text, created_by, created_at, finished_at
        FROM ppt_agent_jobs
        ORDER BY id DESC
        LIMIT ?
        """,
        (max(1, limit),),
    ).fetchall()


def get_ppt_job(conn: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    ensure_ppt_agent_schema(conn)
    return conn.execute("SELECT * FROM ppt_agent_jobs WHERE id = ?", (job_id,)).fetchone()
