# -*- coding: utf-8 -*-
"""
运行审计功能测试并生成论文用报告。

用法（项目根目录）：
  python scripts/audit_test.py
  python scripts/audit_test.py -v

输出：
  reports/audit_test_report.json
  reports/audit_test_summary.md
"""
from __future__ import annotations

import json
import sys
import time
import unittest
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
REPORTS = ROOT / "reports"
REPORTS.mkdir(exist_ok=True)


@dataclass
class CaseRow:
    case_id: str
    module: str
    method: str
    ok: bool
    elapsed_ms: float
    note: str = ""


MODULE_MAP = {
    "TestAuditAccessControl": "AT-01～AT-03 访问控制与导出",
    "TestAuditUiEntry": "AT-04 管理端入口",
    "TestAuditWriteOnAdminAction": "AT-05～AT-06 写操作落库",
    "TestAuditFilter": "AT-07～AT-09 列表筛选",
    "TestAuditSchema": "AT-10 数据表结构",
}


class _TimingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows: list[CaseRow] = []

    def startTest(self, test) -> None:
        self._t0 = time.perf_counter()
        super().startTest(test)

    def _record(self, test, ok: bool, note: str = "") -> None:
        parts = test.id().split(".")
        cls = parts[-2] if len(parts) >= 2 else ""
        method = parts[-1] if parts else test.id()
        elapsed = (time.perf_counter() - getattr(self, "_t0", time.perf_counter())) * 1000.0
        self.rows.append(
            CaseRow(
                case_id=f"{cls}.{method}",
                module=MODULE_MAP.get(cls, cls),
                method=method,
                ok=ok,
                elapsed_ms=round(elapsed, 2),
                note=note,
            )
        )

    def addSuccess(self, test) -> None:
        self._record(test, True)
        super().addSuccess(test)

    def addFailure(self, test, err) -> None:
        self._record(test, False, str(err[1])[:180] if err and err[1] else "")
        super().addFailure(test, err)

    def addError(self, test, err) -> None:
        self._record(test, False, str(err[1])[:180] if err and err[1] else "")
        super().addError(test, err)

    def addSkip(self, test, reason) -> None:
        self._record(test, True, f"跳过: {reason}")
        super().addSkip(test, reason)


def main() -> int:
    suite = unittest.TestLoader().loadTestsFromName("tests.test_audit")
    runner = unittest.TextTestRunner(
        verbosity=2 if "-v" in sys.argv else 1,
        resultclass=_TimingResult,
    )
    result = runner.run(suite)
    rows: list[CaseRow] = result.rows  # type: ignore[attr-defined]
    passed = sum(1 for r in rows if r.ok)
    total = len(rows)

    payload = {
        "summary": {
            "passed": passed,
            "failed": total - passed,
            "total": total,
            "success_rate_pct": round(100.0 * passed / total, 1) if total else 0,
        },
        "results": [asdict(r) for r in rows],
    }
    (REPORTS / "audit_test_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    md = [
        "# 审计功能测试报告（自动化）",
        "",
        f"- 通过：{passed} / {total}",
        f"- 通过率：{payload['summary']['success_rate_pct']}%",
        "",
        "| 用例 | 模块 | 测试方法 | 耗时(ms) | 结果 | 备注 |",
        "|------|------|----------|----------|------|------|",
    ]
    for r in rows:
        md.append(
            f"| {r.case_id} | {r.module} | {r.method} | {r.elapsed_ms} | "
            f"{'通过' if r.ok else '失败'} | {r.note} |"
        )
    (REPORTS / "audit_test_summary.md").write_text("\n".join(md), encoding="utf-8")

    print(json.dumps(payload["summary"], ensure_ascii=False))
    print(f"报告: {REPORTS / 'audit_test_summary.md'}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
