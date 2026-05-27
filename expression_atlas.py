"""
Expression Atlas（演示）：胁迫条件下 PUB 相关基因表达热图与曲线（基于基因 ID 的确定性伪数据，非真实实验矩阵）。
后续可替换为真实 TPM/FPKM 表或外部 API。
"""
from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

CONDITIONS = ("control", "drought", "salt", "ABA", "cold")


def _gene_seed(gene_id: str, cond: str) -> float:
    h = hashlib.sha256(f"{gene_id}|{cond}".encode()).hexdigest()
    return int(h[:8], 16) / 0xFFFFFFFF


def fetch_pub_candidate_genes(conn: sqlite3.Connection, *, limit: int = 18) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT gene_id, gene_name, species
        FROM ubox_genes
        WHERE UPPER(gene_id) LIKE '%PUB%' OR UPPER(IFNULL(gene_name,'')) LIKE '%PUB%'
        ORDER BY protein_length DESC, gene_id ASC
        LIMIT ?
        """,
        (max(4, min(limit, 40)),),
    ).fetchall()
    if len(rows) >= 4:
        return [dict(r) for r in rows]
    rows = conn.execute(
        """
        SELECT gene_id, gene_name, species FROM ubox_genes
        ORDER BY protein_length DESC, gene_id ASC
        """,
        (max(4, min(limit, 40)),),
    ).fetchall()
    return [dict(r) for r in rows]


def build_expression_matrix(gene_ids: list[str]) -> tuple[list[list[float]], list[str], list[str]]:
    conds = list(CONDITIONS)
    matrix: list[list[float]] = []
    for gid in gene_ids:
        row: list[float] = []
        base = 2.0 + 10.0 * _gene_seed(gid, "base")
        for c in conds:
            if c == "control":
                row.append(round(base, 3))
            else:
                fold = 0.35 + 1.65 * _gene_seed(gid, c)
                row.append(round(base * fold, 3))
        matrix.append(row)
    return matrix, gene_ids, conds


def _color_for_value(v: float, vmin: float, vmax: float) -> str:
    if vmax <= vmin:
        t = 0.5
    else:
        t = max(0.0, min(1.0, (v - vmin) / (vmax - vmin)))
    # white -> deep blue
    r = int(255 - t * 220)
    g = int(255 - t * 200)
    b = int(255 - t * 40)
    return f"rgb({r},{g},{b})"


def heatmap_svg(matrix: list[list[float]], row_labels: list[str], col_labels: list[str], *, cell: int = 22, pad: int = 120) -> str:
    if not matrix:
        return "<svg xmlns='http://www.w3.org/2000/svg' width='400' height='120'><text x='10' y='30'>无数据</text></svg>"
    flat = [x for r in matrix for x in r]
    vmin, vmax = min(flat), max(flat)
    nrows, ncols = len(matrix), len(matrix[0])
    w = pad + ncols * cell + 40
    h = 48 + nrows * cell + 40
    parts: list[str] = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{w}' height='{h}' font-family='system-ui,sans-serif' font-size='11'>",
        "<text x='8' y='20' fill='#111'>Expression heatmap (demo log-scale style)</text>",
    ]
    for j, lab in enumerate(col_labels):
        parts.append(
            f"<text x='{pad + j * cell + cell // 2}' y='38' text-anchor='middle' fill='#111'>{lab}</text>"
        )
    for i, lab in enumerate(row_labels):
        parts.append(f"<text x='4' y='{48 + i * cell + cell // 2 + 4}' fill='#334155' font-size='10'>{lab[:14]}</text>")
        for j in range(ncols):
            v = matrix[i][j]
            fill = _color_for_value(v, vmin, vmax)
            x = pad + j * cell
            y = 44 + i * cell
            parts.append(f"<rect x='{x}' y='{y}' width='{cell - 2}' height='{cell - 2}' rx='3' fill='{fill}' stroke='#e5e7eb'><title>{lab} / {col_labels[j]} = {v}</title></rect>")
    parts.append("</svg>")
    return "\n".join(parts)


def multi_line_curves_svg(matrix: list[list[float]], gene_labels: list[str], col_labels: list[str], *, max_genes: int = 6) -> str:
    if not matrix:
        return ""
    n = min(len(matrix), max_genes)
    w, h = 520, 80 + n * 56
    parts = [
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{w}' height='{h}' font-family='system-ui,sans-serif' font-size='10'>",
        "<text x='8' y='16' fill='#111'>Expression profiles (demo)</text>",
    ]
    xs = list(range(len(col_labels)))
    flat = [x for r in matrix[:n] for x in r]
    vmin, vmax = min(flat), max(flat) or 1.0
    colors = ("#2563eb", "#dc2626", "#16a34a", "#ca8a04", "#9333ea", "#0891b2")
    for i in range(n):
        row = matrix[i]
        y0 = 36 + i * 56
        pts = []
        for k, v in enumerate(row):
            px = 60 + k * (w - 100) / max(1, len(col_labels) - 1)
            py = y0 + 40 - (v - vmin) / (vmax - vmin) * 36
            pts.append(f"{px:.1f},{py:.1f}")
        color = colors[i % len(colors)]
        pts_str = " ".join(pts)
        parts.append(f"<polyline fill='none' stroke='{color}' stroke-width='2' points='{pts_str}'/>")
        parts.append(f"<text x='4' y='{y0 + 26}' fill='#334155'>{gene_labels[i][:12]}</text>")
    for k, lab in enumerate(col_labels):
        px = 60 + k * (w - 100) / max(1, len(col_labels) - 1)
        parts.append(f"<text x='{px - 8}' y='{h - 8}' fill='#64748b' font-size='9'>{lab}</text>")
    parts.append("</svg>")
    return "\n".join(parts)


def build_atlas_bundle(conn: sqlite3.Connection, *, gene_ids: list[str] | None = None, limit: int = 16) -> dict[str, Any]:
    genes_rows = fetch_pub_candidate_genes(conn, limit=limit)
    gids = gene_ids or [str(r["gene_id"]) for r in genes_rows]
    gids = [g for g in gids if g][: limit]
    if not gids:
        return {"ok": False, "reason": "no_genes", "genes": []}
    labels = []
    for gid in gids:
        m = next((r for r in genes_rows if str(r["gene_id"]) == gid), None)
        labels.append(gid if not m else f"{gid}")
    mat, rows, cols = build_expression_matrix(gids)
    return {
        "ok": True,
        "genes": genes_rows[: len(gids)],
        "gene_ids": gids,
        "conditions": cols,
        "matrix": mat,
        "heatmap_svg": heatmap_svg(mat, gids, cols),
        "curves_svg": multi_line_curves_svg(mat, gids, cols),
        "disclaimer": "演示数据：由基因 ID 与条件名哈希生成的伪表达矩阵，仅用于 UI/流程验证，不得用于真实生物学结论。",
    }
