# -*- coding: utf-8 -*-
"""
审计功能测试：权限、页面入口、日志写入、筛选与 CSV 导出。

运行（项目根目录）：
  python -m unittest tests.test_audit -v
  python scripts/audit_test.py
"""
from __future__ import annotations

import re
import unittest
import uuid

from app import app, ensure_optional_columns, get_db_connection


def _login_admin(client):
    return client.post(
        "/login",
        data={"username": "admin", "password": "admin123"},
        follow_redirects=True,
    )


def _latest_audit_row(action: str | None = None, entity_type: str | None = None):
    conn = get_db_connection()
    try:
        sql = "SELECT action, entity_type, entity_id, details, actor, created_at FROM audit_logs WHERE 1=1"
        params: list[object] = []
        if action:
            sql += " AND action = ?"
            params.append(action)
        if entity_type:
            sql += " AND entity_type = ?"
            params.append(entity_type)
        sql += " ORDER BY id DESC LIMIT 1"
        return conn.execute(sql, params).fetchone()
    finally:
        conn.close()


def _count_audit(**where: str) -> int:
    conn = get_db_connection()
    try:
        sql = "SELECT COUNT(*) AS n FROM audit_logs WHERE 1=1"
        params: list[object] = []
        for col, val in where.items():
            sql += f" AND {col} = ?"
            params.append(val)
        return int(conn.execute(sql, params).fetchone()["n"])
    finally:
        conn.close()


class AuditTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_optional_columns()
        cls.client = app.test_client()
        cls.client.testing = True
        cls.test_username = f"audit_ut_{uuid.uuid4().hex[:8]}"


class TestAuditAccessControl(AuditTestBase):
    """AT-01～AT-03：访问控制."""

    def test_anonymous_redirects_to_login(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        r = self.client.get("/admin/audit", follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login", r.headers.get("Location", ""))

    def test_readonly_denied(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
            sess["username"] = "readonly_user"
            sess["role"] = "readonly"
        r = self.client.get("/admin/audit", follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))
        loc = r.headers.get("Location", "")
        self.assertTrue("/" in loc or "index" in loc)

    def test_admin_can_view_audit_page(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
        _login_admin(self.client)
        r = self.client.get("/admin/audit")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("审计日志", body)
        self.assertIn("日志记录", body)

    def test_admin_can_export_csv(self) -> None:
        _login_admin(self.client)
        r = self.client.get("/admin/audit/export.csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", (r.mimetype or ""))
        self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
        text = r.get_data(as_text=True)
        self.assertIn("action", text.splitlines()[0].lower())

    def test_export_denied_for_readonly(self) -> None:
        with self.client.session_transaction() as sess:
            sess.clear()
            sess["username"] = "readonly_user"
            sess["role"] = "readonly"
        r = self.client.get("/admin/audit/export.csv", follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))


class TestAuditUiEntry(AuditTestBase):
    """AT-04：管理端入口."""

    def test_admin_users_page_has_audit_link(self) -> None:
        _login_admin(self.client)
        r = self.client.get("/admin/users")
        self.assertEqual(r.status_code, 200)
        self.assertIn("审计日志", r.get_data(as_text=True))
        self.assertIn("/admin/audit", r.get_data(as_text=True))


class TestAuditWriteOnAdminAction(AuditTestBase):
    """AT-05～AT-06：关键写操作落库."""

    def test_user_upsert_writes_audit_log(self) -> None:
        _login_admin(self.client)
        uname = self.test_username
        before = _count_audit(action="upsert", entity_type="user")
        r = self.client.post(
            "/admin/users",
            data={"username": uname, "password": "testpass123", "role": "readonly"},
            follow_redirects=True,
        )
        self.assertEqual(r.status_code, 200)
        after = _count_audit(action="upsert", entity_type="user")
        self.assertGreater(after, before)
        row = _latest_audit_row(action="upsert", entity_type="user")
        self.assertIsNotNone(row)
        self.assertEqual(row["entity_id"], uname)
        self.assertEqual(row["actor"], "admin")
        self.assertIn("create_or_update_user", row["details"])


class TestAuditFilter(AuditTestBase):
    """AT-07～AT-09：列表筛选."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        _login_admin(cls.client)
        cls.client.post(
            "/admin/users",
            data={
                "username": cls.test_username,
                "password": "testpass123",
                "role": "editor",
            },
            follow_redirects=True,
        )

    def test_filter_by_action(self) -> None:
        r = self.client.get("/admin/audit?action=upsert")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("upsert", body)

    def test_filter_by_actor(self) -> None:
        r = self.client.get("/admin/audit?actor=admin")
        self.assertEqual(r.status_code, 200)
        self.assertIn("admin", r.get_data(as_text=True))

    def test_filter_by_keyword(self) -> None:
        r = self.client.get(f"/admin/audit?q={self.test_username}")
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.test_username, r.get_data(as_text=True))


class TestAuditSchema(AuditTestBase):
    """AT-10：表结构与字段完整性."""

    def test_audit_table_columns(self) -> None:
        conn = get_db_connection()
        try:
            cols = {c["name"] for c in conn.execute("PRAGMA table_info(audit_logs)").fetchall()}
        finally:
            conn.close()
        required = {"id", "action", "entity_type", "entity_id", "details", "actor", "created_at"}
        self.assertTrue(required.issubset(cols))


if __name__ == "__main__":
    unittest.main(verbosity=2)
