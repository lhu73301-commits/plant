"""
将本地 literature_articles 记录导出为 PDF（标题、元数据、摘要等；中文需系统字体或 fpdf2 支持的 TTF/TTC）。
"""
from __future__ import annotations

import os
import re
import sqlite3
import sys
from typing import Any

# 延迟加载：避免进程启动时 fpdf 尚未就绪则整进程永久判为不可用；
# 也支持「先启动服务、后 pip install」无需重启即可生效（下一次点下载会再尝试导入）。
_FPDF2_LOAD_DIAG: str | None = None
FPDF: Any = None


def _try_import_fpdf() -> bool:
    """尝试导入 fpdf2（PyPI 名 fpdf2，模块名 fpdf）。成功则缓存 FPDF 类。"""
    global FPDF, _FPDF2_LOAD_DIAG
    if FPDF is not None:
        return True
    try:
        from fpdf import FPDF as _FPDF

        FPDF = _FPDF
        _FPDF2_LOAD_DIAG = None
        return True
    except Exception as exc:  # noqa: BLE001 — 含子依赖、DLL 等
        FPDF = None
        _FPDF2_LOAD_DIAG = f"{type(exc).__name__}: {exc}"
        return False


def pdf_backend_available() -> bool:
    return _try_import_fpdf()


def pdf_backend_install_hint() -> str:
    """供 501 响应说明。"""
    diag = _FPDF2_LOAD_DIAG or "无法导入 fpdf 模块"
    exe = sys.executable
    extra = ""
    low = diag.lower()
    if "pil" in low or "pillow" in low:
        extra = "\n疑似 Pillow 问题：请执行 " + f'"{exe}" -m pip install --upgrade Pillow\n'
    elif "fonttools" in low or "defusedxml" in low:
        extra = "\n请尝试：" + f'"{exe}" -m pip install --upgrade fonttools defusedxml\n'
    elif "dll" in low or "win32" in low:
        extra = "\n若为 Windows DLL 加载失败，可尝试安装/修复 VC++ 运行库，并升级 Pillow：pip install -U Pillow\n"
    return (
        "PDF 功能无法加载 fpdf2 或其依赖。\n"
        f"本进程 Python：{exe}\n"
        f"导入报错：{diag}\n"
        + extra
        + "\n请执行："
        + f'"{exe}" -m pip install --upgrade fpdf2\n'
        "若已安装仍失败，请完全停止本程序后重新运行（Flask debug=True 会启父子双进程，请关掉所有相关窗口）。\n"
        "注意：PyPI 包名是 fpdf2，代码里是 from fpdf import FPDF。"
    )


def _font_candidates() -> list[str]:
    return [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
        r"C:\Windows\Fonts\simfang.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]


def _register_unicode_font(pdf: Any) -> str:
    """返回已注册字体名；失败则 Helvetica（中文可能显示为方块）。"""
    for path in _font_candidates():
        if path and os.path.isfile(path):
            try:
                pdf.add_font("UboxUni", "", path)
                return "UboxUni"
            except Exception:
                continue
    return "Helvetica"


def _article_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def build_literature_pdf_bytes(articles: list[dict[str, Any]], *, title: str = "Literature export") -> bytes:
    if not _try_import_fpdf():
        raise RuntimeError("未安装或无法加载 fpdf2，请执行: pip install fpdf2")
    if not articles:
        raise ValueError("empty articles")

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    font = _register_unicode_font(pdf)
    pdf.set_font(font, size=11)

    pdf.add_page()
    pdf.set_font(font, size=16)
    pdf.multi_cell(0, 10, title)
    pdf.ln(4)
    pdf.set_font(font, size=10)
    pdf.multi_cell(0, 6, f"共 {len(articles)} 条 · 由 Plant U-box 本地库导出（非出版商原排版 PDF）。")
    pdf.ln(6)

    for i, art in enumerate(articles, start=1):
        if i > 1:
            pdf.add_page()
        lid = art.get("id", "")
        pdf.set_font(font, size=14)
        tit = (art.get("title") or "（无标题）").strip()
        pdf.multi_cell(0, 8, f"[{i}] {tit}")
        pdf.ln(2)
        pdf.set_font(font, size=10)
        meta_bits = [
            f"本地 ID: {lid}",
            f"来源: {art.get('source') or ''}",
            f"PMID: {art.get('pmid') or '—'}",
            f"DOI: {art.get('doi') or '—'}",
            f"期刊: {art.get('journal') or '—'}",
            f"年份: {art.get('pub_year') or '—'}",
            f"链接: {art.get('url') or ''}",
            f"抓取: {art.get('fetched_at') or '—'}",
        ]
        pdf.multi_cell(0, 5, "\n".join(meta_bits))
        pdf.ln(3)
        pdf.set_font(font, size=11)
        pdf.multi_cell(0, 6, "摘要：")
        pdf.ln(1)
        abst = (art.get("abstract_text") or "").strip() or "（无摘要）"
        pdf.set_font(font, size=10)
        pdf.multi_cell(0, 5, abst)
        pxt = (art.get("pdf_extracted_text") or "").strip()
        if pxt:
            pdf.ln(3)
            pdf.set_font(font, size=11)
            pdf.multi_cell(0, 6, "PDF 入库摘录（节选）：")
            pdf.ln(1)
            pdf.set_font(font, size=9)
            tail = "…" if len(pxt) > 12000 else ""
            pdf.multi_cell(0, 4, pxt[:12000] + tail)

    return bytes(pdf.output())


def fetch_articles_by_ids(conn: sqlite3.Connection, liter_ids: list[int]) -> list[dict[str, Any]]:
    if not liter_ids:
        return []
    lim = min(len(liter_ids), 40)
    ids = [int(x) for x in liter_ids[:lim]]
    qmarks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT * FROM literature_articles WHERE id IN ({qmarks}) ORDER BY id ASC",
        tuple(ids),
    ).fetchall()
    return [_article_from_row(r) for r in rows]


def safe_download_filename(article_title: str, liter_id: int) -> str:
    base = re.sub(r"[^\w\-]+", "_", (article_title or "").strip(), flags=re.UNICODE)[:60]
    return (base or f"literature_{liter_id}") + ".pdf"
