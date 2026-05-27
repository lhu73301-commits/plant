#!/usr/bin/env python3
"""
将 PDF 文本抽取写入 literature_articles.pdf_extracted_text，供向量索引 chunk 使用（见 literature_rag.rebuild）。

示例：
  python scripts/literature_pdf_ingest.py --db ubox.db --liter-id 12 --pdf ./paper.pdf

写入后请在管理界面执行「重建向量索引」，或运行 scripts/build_literature_rag_index.py。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path


def _extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except ImportError as e:
            raise RuntimeError("请安装 pypdf：pip install pypdf") from e
    reader = PdfReader(str(path))
    parts: list[str] = []
    for page in reader.pages:
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        t = t.strip()
        if t:
            parts.append(t)
    return "\n\n".join(parts).strip()


def main() -> int:
    ap = argparse.ArgumentParser(description="PDF → literature_articles.pdf_extracted_text")
    ap.add_argument("--db", type=Path, required=True, help="SQLite 数据库路径（如 ubox.db）")
    ap.add_argument("--liter-id", type=int, required=True, help="literature_articles.id")
    ap.add_argument("--pdf", type=Path, required=True, help="PDF 文件路径")
    args = ap.parse_args()
    if not args.db.is_file():
        print("数据库不存在:", args.db, file=sys.stderr)
        return 2
    if not args.pdf.is_file():
        print("PDF 不存在:", args.pdf, file=sys.stderr)
        return 2

    text = _extract_pdf_text(args.pdf)
    if len(text) < 80:
        print("警告：抽取文本过短（", len(text), "字符），仍写入。", file=sys.stderr)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from literature_sync import ensure_literature_schema

    conn = sqlite3.connect(str(args.db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_literature_schema(conn)
        cur = conn.execute("SELECT id, title FROM literature_articles WHERE id = ?", (args.liter_id,))
        row = cur.fetchone()
        if row is None:
            print("未找到 liter_id:", args.liter_id, file=sys.stderr)
            return 3
        conn.execute(
            "UPDATE literature_articles SET pdf_extracted_text = ? WHERE id = ?",
            (text[:500000], args.liter_id),
        )
        conn.commit()
    finally:
        conn.close()
    print("已写入 pdf_extracted_text，liter_id=", args.liter_id, "，字符数=", len(text))
    print("请重建向量索引以使 FAISS 收录 PDF 摘录。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
