# 系统测试报告

植物 U-box 蛋白综合信息数据库 — 端到端 HTTP 系统测试。

- 通过：39 / 42
- 失败：3
- 跳过：0
- 错误：0
- 断言失败：3

## 用例明细

| 用例 | 类 | 方法 | 耗时(ms) | 结果 | 备注 |
|------|-----|------|----------|------|------|
| TestAuthAndSession.test_account_redirects_when_anonymous | TestAuthAndSession | test_account_redirects_when_anonymous | 5.64 | 通过 |  |
| TestAuthAndSession.test_admin_login_and_account | TestAuthAndSession | test_admin_login_and_account | 73.67 | 通过 |  |
| TestAuthAndSession.test_login_page | TestAuthAndSession | test_login_page | 0.97 | 失败 | 302 != 200 |
| TestAuthAndSession.test_logout | TestAuthAndSession | test_logout | 11.23 | 通过 |  |
| TestGeneApi.test_api_genes_list | TestGeneApi | test_api_genes_list | 1.62 | 通过 |  |
| TestGeneApi.test_api_genes_search | TestGeneApi | test_api_genes_search | 1.89 | 通过 |  |
| TestGeneApi.test_api_genes_sort_and_limit | TestGeneApi | test_api_genes_sort_and_limit | 1.94 | 通过 |  |
| TestIntegrations.test_api_job_not_found | TestIntegrations | test_api_job_not_found | 1.87 | 通过 |  |
| TestIntegrations.test_integrations_page | TestIntegrations | test_integrations_page | 31.44 | 通过 |  |
| TestIntegrations.test_submit_alphafold_job_as_editor | TestIntegrations | test_submit_alphafold_job_as_editor | 42.3 | 通过 |  |
| TestLiteratureAndGraph.test_cross_species_api_success | TestLiteratureAndGraph | test_cross_species_api_success | 9.38 | 失败 | 'species' not found in {'circle_links': [], 'disclaimer': '同源关系由本地基因命名亚家族（如 PUB 编号）启发式推断，仅供参考；正式发表请结合 OrthoMCL、gene phylogeny 与实验验证。', 'domain_blocks': [], 'family_trends': [{'highlight_species': ['Ac |
| TestLiteratureAndGraph.test_cross_species_api_validation | TestLiteratureAndGraph | test_cross_species_api_validation | 0.86 | 通过 |  |
| TestLiteratureAndGraph.test_cross_species_page | TestLiteratureAndGraph | test_cross_species_page | 9.86 | 通过 |  |
| TestLiteratureAndGraph.test_knowledge_graph_api | TestLiteratureAndGraph | test_knowledge_graph_api | 1103.47 | 通过 |  |
| TestLiteratureAndGraph.test_knowledge_graph_page | TestLiteratureAndGraph | test_knowledge_graph_page | 8.88 | 通过 |  |
| TestLiteratureAndGraph.test_literature_qa_page | TestLiteratureAndGraph | test_literature_qa_page | 93.2 | 通过 |  |
| TestLiteratureAndGraph.test_literature_stream_empty_not_5xx | TestLiteratureAndGraph | test_literature_stream_empty_not_5xx | 14.05 | 通过 |  |
| TestLiteratureAndGraph.test_research_agent_trace_page | TestLiteratureAndGraph | test_research_agent_trace_page | 4.13 | 通过 |  |
| TestPortalAndBrowse.test_gene_browse_page | TestPortalAndBrowse | test_gene_browse_page | 5.07 | 通过 |  |
| TestPortalAndBrowse.test_gene_browse_with_filters | TestPortalAndBrowse | test_gene_browse_with_filters | 4.8 | 通过 |  |
| TestPortalAndBrowse.test_gene_detail_from_list | TestPortalAndBrowse | test_gene_detail_from_list | 16.44 | 通过 |  |
| TestPortalAndBrowse.test_home_page | TestPortalAndBrowse | test_home_page | 18.58 | 通过 |  |
| TestPortalAndBrowse.test_static_assets | TestPortalAndBrowse | test_static_assets | 2.17 | 通过 |  |
| TestResearchWorkspace.test_create_project_api | TestResearchWorkspace | test_create_project_api | 10.91 | 通过 |  |
| TestResearchWorkspace.test_expression_atlas_page | TestResearchWorkspace | test_expression_atlas_page | 15.27 | 通过 |  |
| TestResearchWorkspace.test_list_projects_api | TestResearchWorkspace | test_list_projects_api | 3.64 | 通过 |  |
| TestResearchWorkspace.test_profile_save_api | TestResearchWorkspace | test_profile_save_api | 10.81 | 通过 |  |
| TestResearchWorkspace.test_workspace_home | TestResearchWorkspace | test_workspace_home | 20.18 | 通过 |  |
| TestResearchWorkspace.test_workspace_report_page | TestResearchWorkspace | test_workspace_report_page | 8.41 | 通过 |  |
| TestStatsExportAndTopics.test_api_docs_page | TestStatsExportAndTopics | test_api_docs_page | 3.59 | 通过 |  |
| TestStatsExportAndTopics.test_export_fasta | TestStatsExportAndTopics | test_export_fasta | 2.27 | 通过 |  |
| TestStatsExportAndTopics.test_my_gene_set_page | TestStatsExportAndTopics | test_my_gene_set_page | 10.69 | 通过 |  |
| TestStatsExportAndTopics.test_stats_export_json | TestStatsExportAndTopics | test_stats_export_json | 8.37 | 通过 |  |
| TestStatsExportAndTopics.test_stats_page | TestStatsExportAndTopics | test_stats_page | 17.4 | 通过 |  |
| TestStatsExportAndTopics.test_topic_pages | TestStatsExportAndTopics | test_topic_pages | 17.47 | 通过 |  |
| TestWorkbenchApi.test_enrichment_empty_body | TestWorkbenchApi | test_enrichment_empty_body | 6.03 | 通过 |  |
| TestWorkbenchApi.test_heatmap_requires_gene_pks | TestWorkbenchApi | test_heatmap_requires_gene_pks | 0.89 | 通过 |  |
| TestWorkbenchApi.test_heatmap_success | TestWorkbenchApi | test_heatmap_success | 2.85 | 通过 |  |
| TestWorkbenchApi.test_msa_requires_two_genes | TestWorkbenchApi | test_msa_requires_two_genes | 0.54 | 通过 |  |
| TestWorkbenchApi.test_promoter_empty_body | TestWorkbenchApi | test_promoter_empty_body | 0.45 | 通过 |  |
| TestWorkbenchApi.test_rows_empty_body | TestWorkbenchApi | test_rows_empty_body | 0.62 | 通过 |  |
| TestWorkbenchApi.test_rows_success | TestWorkbenchApi | test_rows_success | 3.2 | 失败 | {'rows': [{'chromosome': 'Chr1_EL10_PGA_scaffold3', 'description': '(1 of 1) PTHR22849:SF163 - OS05G0439400 PROTEIN', 'dna_sequence': None, 'end_pos': 24513096, 'gene_id': 'EL10Ac1g01497.1', 'gene_nam |

## 模块覆盖

| 编号 | 模块 | 测试类 |
|------|------|--------|
| ST-01/02 | 门户与基因浏览 | TestPortalAndBrowse |
| ST-03 | 基因 REST API | TestGeneApi |
| ST-04 | 认证与会话 | TestAuthAndSession |
| ST-05 | 基因工作台 API | TestWorkbenchApi |
| ST-06 | 分析集成 | TestIntegrations |
| ST-07/08 | 文献与知识图谱 | TestLiteratureAndGraph |
| ST-09 | 科研工作台 | TestResearchWorkspace |
| ST-10 | 统计与导出 | TestStatsExportAndTopics |