"""科研 Agent 轻量图表：纯 SVG，无 matplotlib 依赖。"""
from __future__ import annotations

import html
import math
import re
from typing import Any


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def go_enrichment_bubble_svg(terms: list[dict[str, Any]], *, width: int = 680, height: int = 360) -> str:
    """
    简易「气泡」图：x 为序号，y 为 -log10(p)，r 与 gene_ratio 成正比。
    terms: workbench_backend.enrichment_demo 风格条目。
    """
    if not terms:
        return ""
    margin_l, margin_r, margin_t, margin_b = 72, 24, 28, 48
    plot_w = width - margin_l - margin_r
    plot_h = height - margin_t - margin_b
    xs: list[float] = []
    ys: list[float] = []
    rs: list[float] = []
    labels: list[str] = []
    n_t = min(14, len(terms))
    for i, t in enumerate(terms[:14]):
        try:
            p = float(t.get("pvalue") or 1e-3)
        except (TypeError, ValueError):
            p = 1e-3
        p = max(p, 1e-20)
        y = -math.log10(p)
        gr = float(t.get("gene_ratio") or 0.2)
        if n_t <= 1:
            x = margin_l + plot_w / 2
        else:
            x = margin_l + (i / (n_t - 1)) * plot_w
        xs.append(x)
        ys.append(margin_t + plot_h - min(y / 12.0, 1.0) * plot_h)
        rs.append(10 + gr * 36)
        term = str(t.get("term") or "")[:42]
        src = str(t.get("source") or "")
        labels.append(f"{term} ({src})")

    axis_x0 = margin_l
    axis_y0 = margin_t + plot_h
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="GO-KEGG bubble">',
        '<rect x="0" y="0" width="100%" height="100%" fill="#ffffff" stroke="#000000" stroke-width="1"/>',
        f'<line x1="{axis_x0}" y1="{margin_t}" x2="{axis_x0}" y2="{axis_y0}" stroke="#000000" stroke-width="1"/>',
        f'<line x1="{axis_x0}" y1="{axis_y0}" x2="{width - margin_r}" y2="{axis_y0}" stroke="#000000" stroke-width="1"/>',
        f'<text x="{margin_l}" y="18" font-size="13" font-weight="700" fill="#000000" '
        f'font-family="Microsoft YaHei,SimHei,sans-serif">'
        f"{_esc('富集项气泡（演示数据；-log10(p) 越高越显著）')}</text>",
        f'<text x="{margin_l - 8}" y="{margin_t + plot_h / 2}" font-size="11" fill="#000000" '
        f'text-anchor="end" font-family="Microsoft YaHei,SimHei,sans-serif">{_esc("-log10(p)")}</text>',
        f'<text x="{margin_l + plot_w / 2}" y="{height - 8}" text-anchor="middle" font-size="11" fill="#000000" '
        f'font-family="Microsoft YaHei,SimHei,sans-serif">{_esc("富集项序号")}</text>',
    ]
    for x, y, r, lab in zip(xs, ys, rs, labels):
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="#000000" fill-opacity="0.12" '
            f'stroke="#000000" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{x:.1f}" y="{y + r + 12:.1f}" text-anchor="middle" font-size="10" fill="#000000" '
            f'font-family="Microsoft YaHei,SimHei,sans-serif">{_esc(lab)}</text>'
        )
    parts.append(
        f'<text x="8" y="{height - 22}" font-size="10" fill="#000000" '
        f'font-family="Microsoft YaHei,SimHei,sans-serif">'
        f'{_esc("X：项序；Y：显著性；气泡大小：gene_ratio")}</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def literature_year_bar_svg(year_counts: list[tuple[str, int]], *, width: int = 640, height: int = 280) -> str:
    """年份–篇数柱状图（来自当前命中文献 meta）。"""
    if not year_counts:
        return ""
    pairs = [(str(y), int(c)) for y, c in year_counts if re.match(r"^\d{4}$", str(y))]
    if not pairs:
        return ""
    margin_l, margin_r, margin_t, margin_b = 44, 16, 32, 40
    n = len(pairs)
    bar_w = max(8, (width - margin_l - margin_r) / max(n, 1) - 4)
    max_c = max(c for _, c in pairs) or 1
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff" stroke="#e5e7eb"/>',
        f'<text x="{margin_l}" y="20" font-size="13" font-weight="700" fill="#0f172a">{_esc("文献年份分布（当前检索命中）")}</text>',
    ]
    for i, (yr, cnt) in enumerate(pairs):
        x0 = margin_l + i * (bar_w + 6)
        h = (cnt / max_c) * (height - margin_t - margin_b - 10)
        y1 = height - margin_b - h
        parts.append(
            f'<rect x="{x0:.1f}" y="{y1:.1f}" width="{bar_w:.1f}" height="{max(h, 2):.1f}" rx="3" fill="#111827" fill-opacity="0.85"/>'
        )
        parts.append(
            f'<text x="{x0 + bar_w / 2:.1f}" y="{height - 12}" text-anchor="middle" font-size="9" fill="#4b5563">{_esc(yr)}</text>'
        )
        parts.append(
            f'<text x="{x0 + bar_w / 2:.1f}" y="{y1 - 4:.1f}" text-anchor="middle" font-size="9" fill="#111827">{cnt}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)
