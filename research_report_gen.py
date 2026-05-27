"""
结构化科研报告生成：基于文献 Agent bundle 与检索摘录，调用 LLM 生成 Markdown 全章；
无 LLM 时回退为模板化 Markdown。
"""
from __future__ import annotations

import sqlite3
from typing import Any


REPORT_SECTIONS = (
    "Introduction",
    "Literature Review",
    "Functional Annotation",
    "Pathway Analysis",
    "Research Trends",
    "Potential Mechanism",
    "Experimental Suggestions",
    "References",
)


def _refs_block(cite_list: list[dict]) -> str:
    lines = []
    for c in cite_list or []:
        idx = c.get("idx")
        lines.append(
            f"- [{idx}] {c.get('title', '')} — {c.get('journal', '')} {c.get('year', '')} PMID:{c.get('pmid', '')} {c.get('url', '')}"
        )
    return "\n".join(lines)


def generate_research_report_markdown(
    conn: sqlite3.Connection,
    theme: str,
    *,
    year_min: int | None = None,
    year_max: int | None = None,
    topic_filter: str = "",
    memory_retrieval_blob: str | None = None,
    personalized_snippet: str = "",
) -> tuple[str, dict[str, Any]]:
    from research_agent import prepare_research_agent_bundle
    from literature_llm import llm_enabled, _run_chat_non_stream, _int_env

    bundle = prepare_research_agent_bundle(
        conn,
        (theme or "").strip(),
        year_min=year_min,
        year_max=year_max,
        topic_filter=topic_filter,
        memory_retrieval_blob=memory_retrieval_blob,
    )
    if not bundle.get("ok"):
        return "", bundle

    cite_list = bundle.get("cite_list") or []
    ctx = (bundle.get("context_corpus") or "")[:24000]
    agent_ctx = (bundle.get("agent_context_text") or "")[:12000]
    refs = _refs_block(cite_list)
    n = len(cite_list)

    if not llm_enabled() or not cite_list:
        md = [
            f"# Research Report: {theme.strip()[:120]}",
            "## Introduction",
            "（未启用 LLM：以下为基于工具输出的简要占位。）",
            bundle.get("extractive", "")[:2000],
            "## Literature Review",
            "请启用 UBOX_LLM_ENABLED 后重新生成以获得基于摘录的综述。",
            "## References",
            refs,
        ]
        return "\n\n".join(md), bundle

    timeout = float(_int_env("UBOX_LLM_TIMEOUT", 180))
    sys = (
        "你是植物功能基因组学写作助手。请基于「工具输出 JSON」与「文献摘录」撰写完整科研报告，使用 **Markdown**。"
        "所有与文献相关的论断须在句末使用 [1]…[n] 引用编号，且 n 不得超过 "
        + str(n)
        + "。不得引用摘录外的知识。\n"
        "必须包含以下二级标题（英文，顺序一致）：\n"
        + "\n".join(f"## {s}" for s in REPORT_SECTIONS)
        + "\n\n## References 中列出编号文献条目（可与正文 [n] 对应）。\n"
        "GO/KEGG 若为演示富集须明确标注 demo。不要使用 Markdown 代码围栏包裹全文。"
    )
    user_parts = [
        "研究主题：\n" + (theme or "").strip()[:2000],
        "【Agent 工具输出 JSON】\n" + agent_ctx,
        "【文献摘录】\n" + ctx,
        "【参考文献元数据】\n" + refs[:12000],
    ]
    if personalized_snippet.strip():
        user_parts.insert(1, "【用户科研画像】\n" + personalized_snippet.strip()[:2000])
    user = "\n\n".join(user_parts)
    try:
        body = _run_chat_non_stream([{"role": "system", "content": sys}, {"role": "user", "content": user}], timeout=timeout)
    except Exception as exc:
        body = f"# Report generation error\n\n{exc}\n\n## References\n\n{refs}"
    return (body or "").strip(), bundle


def markdown_to_docx_bytes(markdown_text: str) -> bytes | None:
    """将 Markdown 粗解析为 Word（按 ## 分段）。需 python-docx。"""
    try:
        from docx import Document
        from docx.shared import Pt
    except ImportError:
        return None
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    text = markdown_text.replace("\r\n", "\n")
    for block in text.split("\n\n"):
        lines = block.strip().split("\n")
        if not lines:
            continue
        first = lines[0].strip()
        if first.startswith("# "):
            doc.add_heading(first[2:].strip(), level=0)
            doc.add_paragraph("\n".join(lines[1:]).strip())
        elif first.startswith("## "):
            doc.add_heading(first[3:].strip(), level=1)
            doc.add_paragraph("\n".join(lines[1:]).strip())
        elif first.startswith("### "):
            doc.add_heading(first[4:].strip(), level=2)
            doc.add_paragraph("\n".join(lines[1:]).strip())
        else:
            doc.add_paragraph(block.strip())
    bio = __import__("io").BytesIO()
    doc.save(bio)
    return bio.getvalue()


def markdown_to_html_document(title: str, markdown_text: str) -> str:
    """极简 HTML（白底黑字、适合打印 PDF）。"""
    import html as _html

    t = _html.escape(title or "Research Report")
    body = _html.escape(markdown_text or "")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"/><title>{t}</title>
<style>
body {{ font-family: system-ui, Segoe UI, Roboto, sans-serif; max-width: 880px; margin: 24px auto; padding: 24px;
background:#fff; color:#111; line-height:1.55; }}
h1,h2,h3 {{ color:#000; }}
pre {{ margin: 0.6em 0; }}
</style></head><body><article><h1>{t}</h1><pre style="white-space:pre-wrap;font-family:inherit">{body}</pre></article>
<p style="margin-top:2rem;color:#666;font-size:12px">导出自 Plant U-box 科研报告 · 请使用浏览器「打印 → 另存为 PDF」生成 PDF。</p>
</body></html>"""
