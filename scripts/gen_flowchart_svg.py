# -*- coding: utf-8 -*-
"""
根据当前仓库生成系统流程图（白底黑字），一次生成三个文件：

1. system_flowchart.svg          — 纵向详细版（与 app.py / 表结构一致）
2. system_flowchart_horizontal.svg — 横向版：浏览器 → Flask（三栏摘要）→ SQLite
3. system_flowchart_core.svg     — 核心三层：浏览器 → Flask（app.py）→ SQLite（ubox.db）

运行：python scripts/gen_flowchart_svg.py
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "static" / "images"

TABLES = (
    "ubox_genes",
    "users",
    "audit_logs",
    "analysis_jobs",
    "user_gene_favorites",
    "user_gene_views",
    "user_search_history",
    "literature_articles",
    "literature_fts (FTS5)",
    "literature_qa_shares",
)
TABLES_LINE = " · ".join(TABLES)
TABLES_LINE_A = " · ".join(TABLES[:5])
TABLES_LINE_B = " · ".join(TABLES[5:])


def _marker(mid: str) -> str:
    return f"""  <defs>
    <marker id="{mid}" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto">
      <path d="M0,0 L0,6 L9,3 z" fill="#000"/>
    </marker>
  </defs>"""


def svg_vertical() -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 900" width="960" height="900">
""" + _marker(
        "ae"
    ) + """
  <rect width="100%" height="100%" fill="#ffffff"/>

  <text x="480" y="32" text-anchor="middle" fill="#000" font-size="18" font-family="Microsoft YaHei,sans-serif" font-weight="700">植物 U-box 数据库 — 系统流程图（与当前代码一致）</text>
  <text x="480" y="52" text-anchor="middle" fill="#000" font-size="10" font-family="Consolas,monospace">依据：app.py 路由 + ensure_optional_columns() + literature_sync.ensure_literature_schema()</text>

  <rect x="340" y="68" width="280" height="42" rx="6" fill="#fff" stroke="#000" stroke-width="2"/>
  <text x="480" y="94" text-anchor="middle" fill="#000" font-size="13" font-family="Microsoft YaHei,sans-serif" font-weight="600">浏览器（HTTP/HTTPS）</text>

  <line x1="480" y1="110" x2="480" y2="132" stroke="#000" stroke-width="2" marker-end="url(#ae)"/>

  <rect x="230" y="134" width="500" height="50" rx="6" fill="#fff" stroke="#000" stroke-width="2"/>
  <text x="480" y="158" text-anchor="middle" fill="#000" font-size="14" font-family="Microsoft YaHei,sans-serif" font-weight="700">Flask 应用（app.py）</text>
  <text x="480" y="176" text-anchor="middle" fill="#000" font-size="10" font-family="Consolas,monospace">Flask + Jinja2 模板 + session + static/</text>

  <line x1="480" y1="184" x2="480" y2="200" stroke="#000" stroke-width="2"/>
  <line x1="480" y1="200" x2="150" y2="200" stroke="#000" stroke-width="2"/>
  <line x1="150" y1="200" x2="150" y2="210" stroke="#000" stroke-width="2" marker-end="url(#ae)"/>
  <line x1="480" y1="200" x2="480" y2="210" stroke="#000" stroke-width="2" marker-end="url(#ae)"/>
  <line x1="480" y1="200" x2="810" y2="200" stroke="#000" stroke-width="2"/>
  <line x1="810" y1="200" x2="810" y2="210" stroke="#000" stroke-width="2" marker-end="url(#ae)"/>

  <rect x="28" y="212" width="244" height="268" rx="6" fill="#fff" stroke="#000" stroke-width="1.5"/>
  <text x="150" y="236" text-anchor="middle" fill="#000" font-size="12" font-family="Microsoft YaHei,sans-serif" font-weight="700">页面与基因数据（app.py）</text>
  <text x="38" y="256" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /  home</text>
  <text x="38" y="272" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /genes  index</text>
  <text x="38" y="288" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /gene/&lt;id&gt;  detail</text>
  <text x="38" y="304" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /stats</text>
  <text x="38" y="320" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /export/fasta|xlsx|site-data</text>
  <text x="38" y="336" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /topic/source|mechanism|…</text>
  <text x="38" y="352" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /api/genes</text>
  <text x="38" y="376" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">读/写表：ubox_genes（主数据）</text>
  <text x="38" y="392" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">POST /gene/&lt;id&gt;/favorite|delete</text>
  <text x="38" y="408" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">上传：POST /upload、/preview、/commit</text>
  <text x="38" y="432" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">模板：GET /templates/import.csv|.xlsx</text>
  <text x="38" y="452" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">统计导出：/stats/export.json|.csv</text>
  <text x="38" y="468" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">审计：GET/POST /admin/audit、export.csv</text>

  <rect x="292" y="212" width="376" height="268" rx="6" fill="#fff" stroke="#000" stroke-width="1.5"/>
  <text x="480" y="236" text-anchor="middle" fill="#000" font-size="12" font-family="Microsoft YaHei,sans-serif" font-weight="700">分析、文献、图谱（app.py + 模块）</text>
  <text x="302" y="254" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET/POST /my-gene-set</text>
  <text x="302" y="270" fill="#000" font-size="9.5" font-family="Consolas,monospace">POST /api/workbench/heatmap|msa|enrichment|promoter|rows</text>
  <text x="302" y="286" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">  → workbench_backend.py，读 ubox_genes</text>
  <text x="302" y="306" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /integrations  POST /integrations/submit</text>
  <text x="302" y="322" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">  → analysis_jobs；GET /api/jobs/&lt;id&gt;</text>
  <text x="302" y="338" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET …/alphafold/&lt;id&gt;/report|.json|.csv</text>
  <text x="302" y="358" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /cross-species  POST /api/cross-species/analyze</text>
  <text x="302" y="374" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">  → cross_species_compare.py</text>
  <text x="302" y="394" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /knowledge-graph  GET /api/knowledge-graph</text>
  <text x="302" y="410" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">  → knowledge_graph.py</text>
  <text x="302" y="430" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET/POST /literature-qa</text>
  <text x="302" y="446" fill="#000" font-size="9.5" font-family="Consolas,monospace">POST /api/literature-qa/stream|share</text>
  <text x="302" y="462" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /literature-qa/share/&lt;id&gt;</text>
  <text x="302" y="478" fill="#000" font-size="9.5" font-family="Consolas,monospace">POST /admin/literature-sync（管理员）</text>
  <text x="302" y="494" fill="#000" font-size="8.5" font-family="Microsoft YaHei,sans-serif">  → literature_sync.py、literature_llm.py（流式）</text>

  <rect x="688" y="212" width="244" height="268" rx="6" fill="#fff" stroke="#000" stroke-width="1.5"/>
  <text x="810" y="236" text-anchor="middle" fill="#000" font-size="12" font-family="Microsoft YaHei,sans-serif" font-weight="700">账户与治理（app.py）</text>
  <text x="698" y="258" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET/POST /login  GET /logout</text>
  <text x="698" y="276" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET /account + POST …/clear|delete</text>
  <text x="698" y="294" fill="#000" font-size="9.5" font-family="Consolas,monospace">GET/POST /admin/users</text>
  <text x="698" y="314" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">表：users、user_gene_favorites、</text>
  <text x="698" y="328" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">user_gene_views、user_search_history、</text>
  <text x="698" y="342" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">audit_logs</text>

  <line x1="150" y1="480" x2="150" y2="498" stroke="#000" stroke-width="1.5"/>
  <line x1="480" y1="480" x2="480" y2="498" stroke="#000" stroke-width="1.5"/>
  <line x1="810" y1="480" x2="810" y2="498" stroke="#000" stroke-width="1.5"/>
  <line x1="150" y1="498" x2="810" y2="498" stroke="#000" stroke-width="1.5"/>
  <line x1="480" y1="498" x2="480" y2="518" stroke="#000" stroke-width="2" marker-end="url(#ae)"/>

  <rect x="200" y="520" width="560" height="118" rx="6" fill="#fff" stroke="#000" stroke-width="2"/>
  <text x="480" y="546" text-anchor="middle" fill="#000" font-size="13" font-family="Microsoft YaHei,sans-serif" font-weight="700">SQLite（ubox.db）— 当前代码创建的表 / 虚拟表</text>
  <text x="210" y="568" fill="#000" font-size="9" font-family="Consolas,monospace">""" + TABLES_LINE + """</text>
  <text x="210" y="588" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">说明：literature_fts 由 literature_sync.ensure_literature_schema() 创建（FTS5）。</text>
  <text x="210" y="608" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">静态数据：static/data/workbench_expression.json（热图矩阵，由 workbench_backend 读取）。</text>
  <text x="210" y="628" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">前端：static/js/workbench_store.js（键 ubox_workbench_v1，仅浏览器 LocalStorage）。</text>

  <line x1="480" y1="638" x2="480" y2="662" stroke="#000" stroke-width="2" marker-end="url(#ae)"/>

  <rect x="160" y="664" width="640" height="108" rx="6" fill="#fff" stroke="#000" stroke-width="1.5"/>
  <text x="480" y="688" text-anchor="middle" fill="#000" font-size="12" font-family="Microsoft YaHei,sans-serif" font-weight="700">代码中可选 / 外部依赖（非 SQLite 内建）</text>
  <line x1="180" y1="696" x2="780" y2="696" stroke="#000" stroke-width="1" stroke-dasharray="4 3"/>
  <text x="172" y="718" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif">· literature_llm：环境变量配置 Ollama / OpenAI / Azure 时，/api/literature-qa/stream 可走 SSE</text>
  <text x="172" y="736" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif">· literature_sync：PubMed、bioRxiv 联网抓取（管理员 POST /admin/literature-sync）</text>
  <text x="172" y="754" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif">· AlphaFold：POST /integrations/submit 写任务；本机需可执行 muscle 时 MSA 走 muscle（workbench_backend）</text>
  <text x="172" y="772" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif">· 部署：requirements.txt 含 waitress；生产可用 waitress 托管 Flask</text>

  <rect x="708" y="68" width="224" height="58" rx="6" fill="#fff" stroke="#000" stroke-width="1" stroke-dasharray="5 4"/>
  <text x="820" y="92" text-anchor="middle" fill="#000" font-size="10" font-family="Consolas,monospace">LocalStorage</text>
  <text x="718" y="110" fill="#000" font-size="8.5" font-family="Consolas,monospace">ubox_workbench_v1</text>
  <text x="718" y="122" fill="#000" font-size="8" font-family="Microsoft YaHei,sans-serif">（static/js/workbench_store.js）</text>
  <path d="M708 100 L628 92" fill="none" stroke="#000" stroke-width="1" stroke-dasharray="3 3" marker-end="url(#ae)"/>

  <text x="480" y="888" text-anchor="middle" fill="#000" font-size="9" font-family="Consolas,monospace">生成：python scripts/gen_flowchart_svg.py</text>
</svg>
"""


def svg_horizontal() -> str:
    # 主流程从左到右；Flask 内三栏与纵向版信息等价
    return """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1320 400" width="1320" height="400">
""" + _marker(
        "ah"
    ) + """
  <rect width="100%" height="100%" fill="#ffffff"/>
  <text x="660" y="28" text-anchor="middle" fill="#000" font-size="17" font-family="Microsoft YaHei,sans-serif" font-weight="700">植物 U-box 数据库 — 横向流程图（与代码一致）</text>
  <text x="660" y="48" text-anchor="middle" fill="#000" font-size="9.5" font-family="Consolas,monospace">app.py + SQLite（ubox.db）+ literature_sync；白底黑字</text>

  <!-- 浏览器 -->
  <rect x="40" y="100" width="130" height="88" rx="8" fill="#fff" stroke="#000" stroke-width="2"/>
  <text x="105" y="138" text-anchor="middle" fill="#000" font-size="12" font-family="Microsoft YaHei,sans-serif" font-weight="700">浏览器</text>
  <text x="105" y="158" text-anchor="middle" fill="#000" font-size="9" font-family="Consolas,monospace">HTTP/HTTPS</text>
  <text x="105" y="176" text-anchor="middle" fill="#000" font-size="8" font-family="Microsoft YaHei,sans-serif">Jinja2 页面 + JS</text>

  <line x1="170" y1="144" x2="208" y2="144" stroke="#000" stroke-width="2" marker-end="url(#ah)"/>

  <!-- Flask 外框 + 三栏 -->
  <rect x="210" y="78" width="620" height="200" rx="8" fill="#fff" stroke="#000" stroke-width="2"/>
  <text x="520" y="100" text-anchor="middle" fill="#000" font-size="13" font-family="Microsoft YaHei,sans-serif" font-weight="700">Flask（app.py）</text>

  <rect x="222" y="110" width="188" height="156" rx="4" fill="#fff" stroke="#000" stroke-width="1"/>
  <text x="316" y="128" text-anchor="middle" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif" font-weight="700">数据与页面</text>
  <text x="228" y="146" fill="#000" font-size="7.5" font-family="Consolas,monospace">/ /genes /gene/&lt;id&gt;</text>
  <text x="228" y="158" fill="#000" font-size="7.5" font-family="Consolas,monospace">/stats /export/* /topic/*</text>
  <text x="228" y="170" fill="#000" font-size="7.5" font-family="Consolas,monospace">/api/genes /upload*</text>
  <text x="228" y="190" fill="#000" font-size="7.5" font-family="Microsoft YaHei,sans-serif">主表 ubox_genes</text>

  <rect x="418" y="110" width="204" height="156" rx="4" fill="#fff" stroke="#000" stroke-width="1"/>
  <text x="520" y="128" text-anchor="middle" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif" font-weight="700">分析 · 文献 · 图谱</text>
  <text x="426" y="146" fill="#000" font-size="7.5" font-family="Consolas,monospace">/my-gene-set</text>
  <text x="426" y="158" fill="#000" font-size="7.5" font-family="Consolas,monospace">/api/workbench/*</text>
  <text x="426" y="170" fill="#000" font-size="7.5" font-family="Consolas,monospace">/integrations*</text>
  <text x="426" y="182" fill="#000" font-size="7.5" font-family="Consolas,monospace">/cross-species + API</text>
  <text x="426" y="194" fill="#000" font-size="7.5" font-family="Consolas,monospace">/knowledge-graph + API</text>
  <text x="426" y="206" fill="#000" font-size="7.5" font-family="Consolas,monospace">/literature-qa + API</text>
  <text x="426" y="224" fill="#000" font-size="7" font-family="Microsoft YaHei,sans-serif">workbench_* · cross_* · knowledge_* · literature_*</text>

  <rect x="630" y="110" width="188" height="156" rx="4" fill="#fff" stroke="#000" stroke-width="1"/>
  <text x="724" y="128" text-anchor="middle" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif" font-weight="700">账户与审计</text>
  <text x="638" y="146" fill="#000" font-size="7.5" font-family="Consolas,monospace">/login /logout /account</text>
  <text x="638" y="158" fill="#000" font-size="7.5" font-family="Consolas,monospace">/admin/users</text>
  <text x="638" y="170" fill="#000" font-size="7.5" font-family="Consolas,monospace">/admin/audit*</text>
  <text x="638" y="190" fill="#000" font-size="7.5" font-family="Microsoft YaHei,sans-serif">users · favorites · views</text>
  <text x="638" y="202" fill="#000" font-size="7.5" font-family="Microsoft YaHei,sans-serif">· search_history · audit_logs</text>

  <line x1="830" y1="144" x2="888" y2="144" stroke="#000" stroke-width="2" marker-end="url(#ah)"/>

  <!-- SQLite -->
  <rect x="890" y="88" width="390" height="190" rx="8" fill="#fff" stroke="#000" stroke-width="2"/>
  <text x="1085" y="118" text-anchor="middle" fill="#000" font-size="13" font-family="Microsoft YaHei,sans-serif" font-weight="700">SQLite：ubox.db</text>
  <text x="902" y="136" fill="#000" font-size="7.5" font-family="Consolas,monospace">""" + TABLES_LINE_A + """</text>
  <text x="902" y="148" fill="#000" font-size="7.5" font-family="Consolas,monospace">""" + TABLES_LINE_B + """</text>
  <text x="902" y="164" fill="#000" font-size="8" font-family="Microsoft YaHei,sans-serif">literature_fts：FTS5（ensure_literature_schema）</text>
  <text x="902" y="180" fill="#000" font-size="8" font-family="Microsoft YaHei,sans-serif">静态：static/data/workbench_expression.json</text>
  <text x="902" y="196" fill="#000" font-size="8" font-family="Microsoft YaHei,sans-serif">LocalStorage：ubox_workbench_v1（workbench_store.js）</text>

  <rect x="1020" y="100" width="280" height="52" rx="6" fill="#fff" stroke="#000" stroke-width="1" stroke-dasharray="5 3"/>
  <text x="1160" y="122" text-anchor="middle" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif" font-weight="600">可选外部</text>
  <text x="1030" y="140" fill="#000" font-size="7.5" font-family="Microsoft YaHei,sans-serif">LLM SSE · PubMed/bioRxiv · AlphaFold · muscle · waitress</text>
  <path d="M1050 100 L920 108" fill="none" stroke="#000" stroke-width="1" stroke-dasharray="3 2" marker-end="url(#ah)"/>

  <text x="660" y="378" text-anchor="middle" fill="#000" font-size="8.5" font-family="Consolas,monospace">另存：system_flowchart_horizontal.svg · python scripts/gen_flowchart_svg.py</text>
</svg>
"""


def svg_core() -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 260" width="960" height="260">
""" + _marker(
        "ac"
    ) + """
  <rect width="100%" height="100%" fill="#ffffff"/>
  <text x="480" y="32" text-anchor="middle" fill="#000" font-size="16" font-family="Microsoft YaHei,sans-serif" font-weight="700">植物 U-box 数据库 — 核心三层（简化）</text>
  <text x="480" y="52" text-anchor="middle" fill="#000" font-size="10" font-family="Consolas,monospace">Browser → Flask app.py → SQLite ubox.db</text>

  <rect x="48" y="95" width="200" height="100" rx="10" fill="#fff" stroke="#000" stroke-width="2.5"/>
  <text x="148" y="138" text-anchor="middle" fill="#000" font-size="14" font-family="Microsoft YaHei,sans-serif" font-weight="700">浏览器</text>
  <text x="148" y="162" text-anchor="middle" fill="#000" font-size="10" font-family="Microsoft YaHei,sans-serif">HTML / CSS / JS</text>

  <line x1="248" y1="145" x2="318" y2="145" stroke="#000" stroke-width="2.5" marker-end="url(#ac)"/>

  <rect x="318" y="85" width="260" height="120" rx="10" fill="#fff" stroke="#000" stroke-width="2.5"/>
  <text x="448" y="128" text-anchor="middle" fill="#000" font-size="14" font-family="Microsoft YaHei,sans-serif" font-weight="700">Flask 服务端</text>
  <text x="448" y="152" text-anchor="middle" fill="#000" font-size="11" font-family="Consolas,monospace">app.py</text>
  <text x="448" y="174" text-anchor="middle" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">路由 · 模板 · Session</text>

  <line x1="578" y1="145" x2="648" y2="145" stroke="#000" stroke-width="2.5" marker-end="url(#ac)"/>

  <rect x="648" y="85" width="270" height="120" rx="10" fill="#fff" stroke="#000" stroke-width="2.5"/>
  <text x="783" y="128" text-anchor="middle" fill="#000" font-size="14" font-family="Microsoft YaHei,sans-serif" font-weight="700">SQLite</text>
  <text x="783" y="152" text-anchor="middle" fill="#000" font-size="11" font-family="Consolas,monospace">ubox.db</text>
  <text x="783" y="174" text-anchor="middle" fill="#000" font-size="8.5" font-family="Consolas,monospace">ubox_genes + users + jobs + …</text>

  <text x="480" y="238" text-anchor="middle" fill="#000" font-size="9" font-family="Microsoft YaHei,sans-serif">完整表名见 system_flowchart.svg 或运行 gen_flowchart_svg.py</text>
</svg>
"""


if __name__ == "__main__":
    IMG.mkdir(parents=True, exist_ok=True)
    files = [
        (IMG / "system_flowchart.svg", svg_vertical()),
        (IMG / "system_flowchart_horizontal.svg", svg_horizontal()),
        (IMG / "system_flowchart_core.svg", svg_core()),
    ]
    for path, content in files:
        path.write_text(content, encoding="utf-8")
        print("OK", path.name)
