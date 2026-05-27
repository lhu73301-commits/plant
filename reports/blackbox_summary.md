# 黑盒测试报告

- 通过：26 / 26
- 失败：0

| 编号 | 方法 | 路径 | 期望 | 状态码 | 耗时(ms) | 通过 | 备注 |
|------|------|------|------|--------|----------|------|------|
| P01 | GET | `/` | 200 | 200 | 30.14 | 是 |  |
| P02 | GET | `/genes` | 200 | 200 | 32.32 | 是 |  |
| P03 | GET | `/login` | 200 | 200 | 2.2 | 是 |  |
| P04 | GET | `/my-gene-set` | 200 | 200 | 4.56 | 是 |  |
| P05 | GET | `/literature-qa` | 200 | 200 | 11.18 | 是 |  |
| P06 | GET | `/knowledge-graph` | 200 | 200 | 3.46 | 是 |  |
| P07 | GET | `/cross-species` | 200 | 200 | 7.44 | 是 |  |
| P08 | GET | `/integrations` | 200 | 200 | 18.97 | 是 |  |
| P09 | GET | `/stats` | 200 | 200 | 14.93 | 是 |  |
| P10 | GET | `/topic/source` | 200 | 200 | 3.22 | 是 |  |
| P11 | GET | `/topic/mechanism` | 200 | 200 | 2.91 | 是 |  |
| P12 | GET | `/topic/significance` | 200 | 200 | 3.15 | 是 |  |
| P13 | GET | `/topic/value` | 200 | 200 | 2.06 | 是 |  |
| P14 | GET | `/export/fasta` | 200 | 200 | 1.1 | 是 |  |
| P15 | GET | `/static/style.css` | 200 | 200 | 0.66 | 是 |  |
| A01 | GET | `/account` | 3xx 重定向 | 302 | 0.32 | 是 | 未登录→login |
| J01 | GET | `/api/genes?limit=3` | 200 | 200 | 0.92 | 是 |  |
| G01 | GET | `/gene/25` | 200 | 200 | 11.8 | 是 | gene_pk=25 |
| B01 | POST | `/api/workbench/heatmap` | 400 | 400 | 3.45 | 是 |  |
| B02 | POST | `/api/workbench/msa` | 400 | 400 | 0.47 | 是 |  |
| B03 | POST | `/api/workbench/enrichment` | 400 | 400 | 0.35 | 是 |  |
| B04 | POST | `/api/workbench/promoter` | 400 | 400 | 0.32 | 是 |  |
| B05 | POST | `/api/workbench/rows` | 400 | 400 | 0.32 | 是 |  |
| B06 | POST | `/api/cross-species/analyze` | 400 | 400 | 1.23 | 是 |  |
| K01 | GET | `/api/knowledge-graph` | 200 | 200 | 726.39 | 是 |  |
| L01 | POST | `/api/literature-qa/stream` | 非5xx | 400 | 1.22 | 是 | 空查询体验证 |