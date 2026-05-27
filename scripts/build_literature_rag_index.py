"""
构建文献向量索引（FAISS）。需已安装 requirements-rag.txt。
用法：在项目根目录执行  python scripts/build_literature_rag_index.py
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from literature_rag import rebuild_literature_rag_index  # noqa: E402

DB_PATH = ROOT / "ubox.db"


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        stats = rebuild_literature_rag_index(conn)
        print(stats)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
