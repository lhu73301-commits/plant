# 审计功能测试报告（自动化）

- 通过：11 / 11
- 通过率：100.0%

| 用例 | 模块 | 测试方法 | 耗时(ms) | 结果 | 备注 |
|------|------|----------|----------|------|------|
| TestAuditAccessControl.test_admin_can_export_csv | AT-01～AT-03 访问控制与导出 | test_admin_can_export_csv | 68.87 | 通过 |  |
| TestAuditAccessControl.test_admin_can_view_audit_page | AT-01～AT-03 访问控制与导出 | test_admin_can_view_audit_page | 18.55 | 通过 |  |
| TestAuditAccessControl.test_anonymous_redirects_to_login | AT-01～AT-03 访问控制与导出 | test_anonymous_redirects_to_login | 2.73 | 通过 |  |
| TestAuditAccessControl.test_export_denied_for_readonly | AT-01～AT-03 访问控制与导出 | test_export_denied_for_readonly | 3.49 | 通过 |  |
| TestAuditAccessControl.test_readonly_denied | AT-01～AT-03 访问控制与导出 | test_readonly_denied | 2.16 | 通过 |  |
| TestAuditFilter.test_filter_by_action | AT-07～AT-09 列表筛选 | test_filter_by_action | 3.01 | 通过 |  |
| TestAuditFilter.test_filter_by_actor | AT-07～AT-09 列表筛选 | test_filter_by_actor | 3.12 | 通过 |  |
| TestAuditFilter.test_filter_by_keyword | AT-07～AT-09 列表筛选 | test_filter_by_keyword | 2.86 | 通过 |  |
| TestAuditSchema.test_audit_table_columns | AT-10 数据表结构 | test_audit_table_columns | 1.14 | 通过 |  |
| TestAuditUiEntry.test_admin_users_page_has_audit_link | AT-04 管理端入口 | test_admin_users_page_has_audit_link | 11.25 | 通过 |  |
| TestAuditWriteOnAdminAction.test_user_upsert_writes_audit_log | AT-05～AT-06 写操作落库 | test_user_upsert_writes_audit_log | 29.22 | 通过 |  |