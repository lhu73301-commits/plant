# -*- coding: utf-8 -*-
"""
黑盒测试：仅通过 URL/方法/请求体访问应用，不断言内部函数。
运行：在项目根目录执行  python scripts/blackbox_test.py
输出：reports/blackbox_report.json、reports/blackbox_summary.md、reports/blackbox_*.png
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, asdict
from pathlib import Path

# 项目根目录
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

REPORTS = ROOT / "reports"
REPORTS.mkdir(exist_ok=True)


def write_svg_charts(results: list[CaseResult], passed: int, total: int, out_dir: Path) -> None:
    """生成白底图表 SVG，便于论文/报告直接嵌入。"""
    # 1) 横向条形图：响应时间
    max_t = max((x.elapsed_ms for x in results if x.elapsed_ms > 0), default=1.0)
    row_h = 18
    margin_l, margin_t = 120, 36
    w = 720
    h = margin_t + len(results) * row_h + 40
    bar_max = w - margin_l - 24
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{w // 2}" y="22" text-anchor="middle" font-size="14" font-weight="bold" fill="#111" font-family="Microsoft YaHei,sans-serif">黑盒测试 — 响应时间 (ms)</text>',
    ]
    for i, x in enumerate(results):
        y = margin_t + i * row_h
        bw = max(2, (x.elapsed_ms / max_t) * bar_max) if max_t else 0
        col = "#16a34a" if x.ok else "#dc2626"
        parts.append(f'<text x="8" y="{y + 13}" font-size="10" fill="#333" font-family="Consolas,monospace">{x.case_id}</text>')
        parts.append(
            f'<rect x="{margin_l}" y="{y + 2}" width="{bw:.1f}" height="12" fill="{col}" stroke="#222" stroke-width="0.3"/>'
        )
        parts.append(
            f'<text x="{margin_l + bw + 6}" y="{y + 13}" font-size="9" fill="#555" font-family="Consolas,monospace">{x.elapsed_ms}</text>'
        )
    parts.append("</svg>")
    (out_dir / "blackbox_chart_latency.svg").write_text("\n".join(parts), encoding="utf-8")

    # 2) 通过率环形示意（两扇形近似用矩形条 + 图例）
    fail = total - passed
    pct = (100.0 * passed / total) if total else 0
    w2, h2 = 400, 220
    svg2 = f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{w2}" height="{h2}" viewBox="0 0 {w2} {h2}">
  <rect width="100%" height="100%" fill="#ffffff"/>
  <text x="{w2 // 2}" y="28" text-anchor="middle" font-size="14" font-weight="bold" fill="#111" font-family="Microsoft YaHei,sans-serif">用例通过情况</text>
  <rect x="60" y="60" width="280" height="28" fill="#e5e7eb" stroke="#333" stroke-width="1"/>
  <rect x="60" y="60" width="{280 * pct / 100:.1f}" height="28" fill="#16a34a" stroke="none"/>
  <text x="200" y="118" text-anchor="middle" font-size="12" fill="#111" font-family="Microsoft YaHei,sans-serif">通过 {passed} / {total}（{pct:.1f}%）</text>
  <rect x="60" y="132" width="14" height="14" fill="#16a34a"/><text x="80" y="144" font-size="11" font-family="Microsoft YaHei,sans-serif">通过</text>
  <rect x="160" y="132" width="14" height="14" fill="#dc2626"/><text x="180" y="144" font-size="11" font-family="Microsoft YaHei,sans-serif">失败 {fail}</text>
</svg>
"""
    (out_dir / "blackbox_chart_pass_rate.svg").write_text(svg2, encoding="utf-8")

    # 3) 状态码柱状
    codes: dict[int, int] = {}
    for x in results:
        codes[x.status_code] = codes.get(x.status_code, 0) + 1
    keys = sorted(codes.keys())
    max_c = max(codes.values(), default=1)
    bw3 = 48
    gap = 16
    w3 = 80 + len(keys) * (bw3 + gap)
    h3 = 260
    parts3 = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w3}" height="{h3}" viewBox="0 0 {w3} {h3}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="' + str(w3 // 2) + '" y="26" text-anchor="middle" font-size="14" font-weight="bold" fill="#111" font-family="Microsoft YaHei,sans-serif">HTTP 状态码分布</text>',
    ]
    base_y = 200
    for i, k in enumerate(keys):
        cx = 40 + i * (bw3 + gap)
        bh = max(4, (codes[k] / max_c) * 120)
        parts3.append(
            f'<rect x="{cx}" y="{base_y - bh:.0f}" width="{bw3}" height="{bh:.0f}" fill="#2563eb" stroke="#1e3a8a" stroke-width="1"/>'
        )
        parts3.append(
            f'<text x="{cx + bw3 // 2}" y="{base_y + 18}" text-anchor="middle" font-size="11" fill="#111" font-family="Consolas,monospace">{k}</text>'
        )
        parts3.append(
            f'<text x="{cx + bw3 // 2}" y="{base_y - bh - 6:.0f}" text-anchor="middle" font-size="10" fill="#333" font-family="Consolas,monospace">{codes[k]}</text>'
        )
    parts3.append("</svg>")
    (out_dir / "blackbox_chart_status_codes.svg").write_text("\n".join(parts3), encoding="utf-8")


@dataclass
class CaseResult:
    case_id: str
    method: str
    path: str
    expected: str
    status_code: int
    ok: bool
    elapsed_ms: float
    note: str = ""


def main() -> int:
    from app import app, ensure_optional_columns

    ensure_optional_columns()
    client = app.test_client()
    client.testing = True

    results: list[CaseResult] = []

    def run(
        case_id: str,
        method: str,
        path: str,
        *,
        data=None,
        json_body=None,
        content_type=None,
        expected_codes: tuple[int, ...] | None = None,
        expect_redirect: bool = False,
        note: str = "",
    ) -> None:
        t0 = time.perf_counter()
        kwargs: dict = {}
        if json_body is not None:
            kwargs["json"] = json_body
            kwargs["content_type"] = "application/json"
        elif data is not None:
            kwargs["data"] = data
            if content_type:
                kwargs["content_type"] = content_type
        if method.upper() == "GET":
            resp = client.get(path)
        elif method.upper() == "POST":
            resp = client.post(path, **kwargs)
        else:
            raise ValueError(method)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        code = resp.status_code
        if expect_redirect:
            ok = code in (301, 302, 303, 307, 308)
            exp = "3xx 重定向"
        elif expected_codes:
            ok = code in expected_codes
            exp = "或".join(str(c) for c in expected_codes)
        else:
            ok = code == 200
            exp = "200"
        results.append(
            CaseResult(
                case_id=case_id,
                method=method.upper(),
                path=path,
                expected=exp,
                status_code=code,
                ok=ok,
                elapsed_ms=round(elapsed_ms, 2),
                note=note,
            )
        )

    # —— 公开页面（期望 200）——
    for cid, path in [
        ("P01", "/"),
        ("P02", "/genes"),
        ("P03", "/login"),
        ("P04", "/my-gene-set"),
        ("P05", "/literature-qa"),
        ("P06", "/knowledge-graph"),
        ("P07", "/cross-species"),
        ("P08", "/integrations"),
        ("P09", "/stats"),
        ("P10", "/topic/source"),
        ("P11", "/topic/mechanism"),
        ("P12", "/topic/significance"),
        ("P13", "/topic/value"),
        ("P14", "/export/fasta"),
        ("P15", "/static/style.css"),
    ]:
        run(cid, "GET", path)

    # —— 未登录访问需登录页（期望重定向）——
    run("A01", "GET", "/account", expect_redirect=True, note="未登录→login")

    # —— JSON API：列表 ——
    run("J01", "GET", "/api/genes?limit=3")

    # —— 从 HTML 解析首个 gene 主键 ——
    r = client.get("/genes")
    m = re.search(r'href="/gene/(\d+)"', r.get_data(as_text=True))
    gene_pk = m.group(1) if m else None
    if gene_pk:
        run("G01", "GET", f"/gene/{gene_pk}", note=f"gene_pk={gene_pk}")
    else:
        results.append(
            CaseResult(
                case_id="G01",
                method="GET",
                path="/gene/<pk>",
                expected="200",
                status_code=0,
                ok=False,
                elapsed_ms=0.0,
                note="库中无基因，跳过详情",
            )
        )

    # —— API：非法/空体期望 400 ——
    run("B01", "POST", "/api/workbench/heatmap", json_body={}, expected_codes=(400,))
    run("B02", "POST", "/api/workbench/msa", json_body={"gene_pks": [1]}, expected_codes=(400,))
    run("B03", "POST", "/api/workbench/enrichment", json_body={}, expected_codes=(400,))
    run("B04", "POST", "/api/workbench/promoter", json_body={}, expected_codes=(400,))
    run("B05", "POST", "/api/workbench/rows", json_body={}, expected_codes=(400,))
    run("B06", "POST", "/api/cross-species/analyze", json_body={}, expected_codes=(400,))

    # —— 知识图谱 API（GET，无参也可）——
    run("K01", "GET", "/api/knowledge-graph")

    # —— 文献流式接口：空体应非 5xx ——
    t0 = time.perf_counter()
    resp = client.post(
        "/api/literature-qa/stream",
        json={},
        content_type="application/json",
    )
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    ok = resp.status_code < 500
    results.append(
        CaseResult(
            case_id="L01",
            method="POST",
            path="/api/literature-qa/stream",
            expected="非5xx",
            status_code=resp.status_code,
            ok=ok,
            elapsed_ms=ms,
            note="空查询体验证",
        )
    )

    # —— 报告写入 ——
    passed = sum(1 for x in results if x.ok)
    total = len(results)
    payload = {
        "summary": {"passed": passed, "failed": total - passed, "total": total},
        "results": [asdict(x) for x in results],
    }
    (REPORTS / "blackbox_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    md_lines = [
        "# 黑盒测试报告",
        "",
        f"- 通过：{passed} / {total}",
        f"- 失败：{total - passed}",
        "",
        "| 编号 | 方法 | 路径 | 期望 | 状态码 | 耗时(ms) | 通过 | 备注 |",
        "|------|------|------|------|--------|----------|------|------|",
    ]
    for x in results:
        md_lines.append(
            f"| {x.case_id} | {x.method} | `{x.path}` | {x.expected} | {x.status_code} | {x.elapsed_ms} | {'是' if x.ok else '否'} | {x.note} |"
        )
    (REPORTS / "blackbox_summary.md").write_text("\n".join(md_lines), encoding="utf-8")

    # —— 图表（纯 SVG，无第三方依赖）——
    write_svg_charts(results, passed, total, REPORTS)
    chart_msg = "已生成 blackbox_chart_latency.svg、blackbox_chart_pass_rate.svg、blackbox_chart_status_codes.svg"

    print(json.dumps(payload["summary"], ensure_ascii=False))
    print(chart_msg)
    print(f"报告目录: {REPORTS}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
