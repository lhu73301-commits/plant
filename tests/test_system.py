# -*- coding: utf-8 -*-
"""
Plant U-box 数据库平台 — 系统测试（端到端，经 HTTP 测试客户端）。

覆盖模块：
  门户首页、基因浏览、REST API、登录与会话、基因工作台 API、
  分析集成、文献问答、知识图谱、跨物种比较、科研工作台、统计与导出。

运行（项目根目录 新建文件夹/植物2）：
  python -m unittest tests.test_system -v
  python scripts/system_test.py
"""
from __future__ import annotations

import json
import re
import unittest
from typing import Any

from app import app, ensure_optional_columns, get_db_connection


def _login(client, username: str = "admin", password: str = "admin123"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )


def _sample_gene_pks(limit: int = 3) -> list[int]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT id FROM ubox_genes ORDER BY id LIMIT ?",
            (max(1, limit),),
        ).fetchall()
        return [int(r["id"]) for r in rows]
    finally:
        conn.close()


def _sample_species(count: int = 2) -> list[str]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT DISTINCT species FROM ubox_genes
            WHERE species IS NOT NULL AND TRIM(species) != ''
            ORDER BY species LIMIT ?
            """,
            (max(2, count),),
        ).fetchall()
        return [str(r["species"]) for r in rows]
    finally:
        conn.close()


def _has_genes() -> bool:
    conn = get_db_connection()
    try:
        n = conn.execute("SELECT COUNT(*) AS n FROM ubox_genes").fetchone()["n"]
        return int(n or 0) > 0
    finally:
        conn.close()


class SystemTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_optional_columns()
        cls.app = app
        cls.client = app.test_client()
        cls.client.testing = True
        cls.gene_pks = _sample_gene_pks(3)
        cls.species_list = _sample_species(2)
        cls.has_data = _has_genes()


class TestPortalAndBrowse(SystemTestBase):
    """ST-01/02：门户与基因浏览页面."""

    def test_home_page(self) -> None:
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("植物 U-box", body)

    def test_gene_browse_page(self) -> None:
        r = self.client.get("/genes")
        self.assertEqual(r.status_code, 200)
        self.assertIn("基因", r.get_data(as_text=True))

    def test_gene_browse_with_filters(self) -> None:
        r = self.client.get("/genes?sort_by=gene_id&sort_dir=asc&page=1")
        self.assertEqual(r.status_code, 200)

    def test_static_assets(self) -> None:
        r = self.client.get("/static/style.css")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/css", (r.content_type or ""))

    @unittest.skipUnless(_has_genes(), "需要 ubox.db 中有基因数据")
    def test_gene_detail_from_list(self) -> None:
        r = self.client.get("/genes")
        m = re.search(r'href="/gene/(\d+)"', r.get_data(as_text=True))
        self.assertIsNotNone(m, "浏览页应包含基因详情链接")
        pk = m.group(1)
        d = self.client.get(f"/gene/{pk}")
        self.assertEqual(d.status_code, 200)
        self.assertIn("核心信息", d.get_data(as_text=True))


class TestGeneApi(SystemTestBase):
    """ST-03：基因 REST API."""

    def test_api_genes_list(self) -> None:
        r = self.client.get("/api/genes?limit=5")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertIsInstance(data, list)
        if self.has_data:
            self.assertGreater(len(data), 0)
            self.assertIn("gene_id", data[0])

    def test_api_genes_search(self) -> None:
        r = self.client.get("/api/genes?q=PUB&limit=10")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.get_json(), list)

    @unittest.skipUnless(_has_genes(), "需要基因数据")
    def test_api_genes_sort_and_limit(self) -> None:
        r = self.client.get("/api/genes?sort_by=protein_length&sort_dir=desc&limit=3")
        self.assertEqual(r.status_code, 200)
        rows = r.get_json()
        self.assertLessEqual(len(rows), 3)


class TestAuthAndSession(SystemTestBase):
    """ST-04：认证与会话."""

    def test_login_page(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        r = self.client.get("/login")
        self.assertEqual(r.status_code, 200)

    def test_account_redirects_when_anonymous(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        r = self.client.get("/account")
        self.assertIn(r.status_code, (301, 302, 303, 307, 308))
        self.assertIn("/login", r.headers.get("Location", ""))

    def test_admin_login_and_account(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        r = _login(self.client)
        self.assertEqual(r.status_code, 200)
        acc = self.client.get("/account")
        self.assertEqual(acc.status_code, 200)

    def test_logout(self) -> None:
        _login(self.client)
        r = self.client.get("/logout", follow_redirects=True)
        self.assertEqual(r.status_code, 200)


class TestWorkbenchApi(SystemTestBase):
    """ST-05：定制基因集工作台 API."""

    def test_heatmap_requires_gene_pks(self) -> None:
        r = self.client.post("/api/workbench/heatmap", json={})
        self.assertEqual(r.status_code, 400)

    def test_msa_requires_two_genes(self) -> None:
        r = self.client.post("/api/workbench/msa", json={"gene_pks": [1]})
        self.assertEqual(r.status_code, 400)

    def test_enrichment_empty_body(self) -> None:
        r = self.client.post("/api/workbench/enrichment", json={})
        self.assertEqual(r.status_code, 400)

    def test_promoter_empty_body(self) -> None:
        r = self.client.post("/api/workbench/promoter", json={})
        self.assertEqual(r.status_code, 400)

    def test_rows_empty_body(self) -> None:
        r = self.client.post("/api/workbench/rows", json={})
        self.assertEqual(r.status_code, 400)

    @unittest.skipUnless(_has_genes(), "需要基因数据")
    def test_heatmap_success(self) -> None:
        pks = self.gene_pks[:2]
        r = self.client.post("/api/workbench/heatmap", json={"gene_pks": pks})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertIn("matrix", body)
        self.assertIn("gene_ids", body)

    @unittest.skipUnless(len(_sample_gene_pks(2)) >= 2, "至少需要 2 条基因")
    def test_rows_success(self) -> None:
        pks = _sample_gene_pks(2)
        r = self.client.post("/api/workbench/rows", json={"gene_pks": pks})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertIn("rows", body)
        self.assertIsInstance(body["rows"], list)
        self.assertGreater(len(body["rows"]), 0)


class TestIntegrations(SystemTestBase):
    """ST-06：BLAST / InterPro / AlphaFold 集成."""

    def test_integrations_page(self) -> None:
        r = self.client.get("/integrations")
        self.assertEqual(r.status_code, 200)

    def test_api_job_not_found(self) -> None:
        r = self.client.get("/api/jobs/999999999")
        self.assertEqual(r.status_code, 404)

    @unittest.skipUnless(_has_genes(), "需要基因数据")
    def test_submit_alphafold_job_as_editor(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        _login(self.client)
        conn = get_db_connection()
        try:
            gene_id_row = conn.execute(
                """
                SELECT gene_id FROM ubox_genes
                WHERE protein_sequence IS NOT NULL AND TRIM(protein_sequence) != ''
                LIMIT 1
                """
            ).fetchone()
        finally:
            conn.close()
        if not gene_id_row:
            self.skipTest("无含蛋白序列的基因")
        gid = gene_id_row["gene_id"]
        r = self.client.post(
            "/integrations/submit",
            data={
                "tool": "alphafold",
                "input_type": "gene_id",
                "input_value": gid,
                "params": "{}",
            },
            follow_redirects=True,
        )
        self.assertEqual(r.status_code, 200)
        self.assertIn("任务", r.get_data(as_text=True))


class TestLiteratureAndGraph(SystemTestBase):
    """ST-07/08：文献、知识图谱."""

    def test_literature_qa_page(self) -> None:
        r = self.client.get("/literature-qa")
        self.assertEqual(r.status_code, 200)

    def test_literature_stream_empty_not_5xx(self) -> None:
        r = self.client.post("/api/literature-qa/stream", json={})
        self.assertLess(r.status_code, 500)

    def test_research_agent_trace_page(self) -> None:
        r = self.client.get("/research-agent/trace")
        self.assertEqual(r.status_code, 200)

    def test_knowledge_graph_page(self) -> None:
        r = self.client.get("/knowledge-graph")
        self.assertEqual(r.status_code, 200)

    def test_knowledge_graph_api(self) -> None:
        r = self.client.get("/api/knowledge-graph")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertIn("nodes", data)
        self.assertIn("edges", data)

    def test_cross_species_page(self) -> None:
        r = self.client.get("/cross-species")
        self.assertEqual(r.status_code, 200)

    def test_cross_species_api_validation(self) -> None:
        r = self.client.post("/api/cross-species/analyze", json={})
        self.assertEqual(r.status_code, 400)

    @unittest.skipUnless(len(_sample_species(2)) >= 2, "至少需要 2 个物种")
    def test_cross_species_api_success(self) -> None:
        species = _sample_species(2)
        r = self.client.post("/api/cross-species/analyze", json={"species": species})
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(
            any(k in data for k in ("family_trends", "circle_links", "ortholog_table", "msa_preview")),
            "响应应包含跨物种比较结果字段",
        )


class TestResearchWorkspace(SystemTestBase):
    """ST-09：科研工作台."""

    def test_workspace_home(self) -> None:
        r = self.client.get("/workspace")
        self.assertEqual(r.status_code, 200)

    def test_workspace_report_page(self) -> None:
        r = self.client.get("/workspace/report")
        self.assertEqual(r.status_code, 200)

    def test_expression_atlas_page(self) -> None:
        r = self.client.get("/expression-atlas")
        self.assertEqual(r.status_code, 200)

    def test_create_project_api(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        r = self.client.post(
            "/api/workspace/project",
            json={"name": "系统测试项目", "theme": "test", "description": "unittest"},
        )
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data.get("ok"))
        self.assertTrue(data.get("project_id"))

    def test_list_projects_api(self) -> None:
        r = self.client.get("/api/workspace/projects")
        self.assertEqual(r.status_code, 200)
        self.assertIn("projects", r.get_json())

    def test_profile_save_api(self) -> None:
        r = self.client.post(
            "/api/workspace/profile",
            json={"profile": {"research_directions": ["drought"], "preferred_species": "Oryza sativa"}},
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json().get("ok"))


class TestStatsExportAndTopics(SystemTestBase):
    """ST-10：统计、导出与专题页."""

    def test_stats_page(self) -> None:
        r = self.client.get("/stats")
        self.assertEqual(r.status_code, 200)

    def test_stats_export_json(self) -> None:
        r = self.client.get("/stats/export.json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/json")

    def test_api_docs_page(self) -> None:
        r = self.client.get("/docs/api")
        self.assertEqual(r.status_code, 200)

    def test_topic_pages(self) -> None:
        for path in ("/topic/source", "/topic/mechanism", "/topic/significance", "/topic/value"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)

    def test_export_fasta(self) -> None:
        r = self.client.get("/export/fasta?type=protein")
        self.assertIn(r.status_code, (200, 302))

    def test_my_gene_set_page(self) -> None:
        r = self.client.get("/my-gene-set")
        self.assertEqual(r.status_code, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
