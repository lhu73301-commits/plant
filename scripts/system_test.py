# -*- coding: utf-8 -*-
"""
运行系统测试并生成报告。

用法（项目根目录）：
  python scripts/system_test.py
  python scripts/system_test.py -v

输出：
  reports/system_test_report.json
  reports/system_test_summary.md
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
    class_name: str
    method: str
    ok: bool
    elapsed_ms: float
    note: str = ""


class _TimingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rows: list[CaseRow] = []
        self._starts: dict[str, float] = {}

    def startTest(self, test) -> None:
        self._starts[test.id()] = time.perf_counter()
        super().startTest(test)

    def _record(self, test, ok: bool, note: str = "") -> None:
        t0 = self._starts.pop(test.id(), time.perf_counter())
        elapsed = (time.perf_counter() - t0) * 1000.0
        parts = test.id().split(".")
        method = parts[-1] if parts else test.id()
        cls = parts[-2] if len(parts) >= 2 else ""
        self.rows.append(
            CaseRow(
                case_id=f"{cls}.{method}",
                class_name=cls,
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
        self._record(test, False, self._exc_note(err))
        super().addFailure(test, err)

    def addError(self, test, err) -> None:
        self._record(test, False, self._exc_note(err))
        super().addError(test, err)

    def addSkip(self, test, reason) -> None:
        self._record(test, True, f"跳过: {reason}")
        super().addSkip(test, reason)

    @staticmethod
    def _exc_note(err) -> str:
        return str(err[1])[:200] if err and err[1] else "error"


def main() -> int:
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromName("tests.test_system")
    runner = unittest.TextTestRunner(verbosity=2 if "-v" in sys.argv else 1, resultclass=_TimingResult)
    result = runner.run(suite)

    rows: list[CaseRow] = result.rows  # type: ignore[attr-defined]
    passed = sum(1 for r in rows if r.ok)
    total = len(rows)
    failed = total - passed

    payload = {
        "summary": {
            "passed": passed,
            "failed": failed,
            "skipped": len(result.skipped),
            "errors": len(result.errors),
            "failures": len(result.failures),
            "total": total,
        },
        "results": [asdict(r) for r in rows],
    }
    (REPORTS / "system_test_report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    md = [
        "# 系统测试报告",
        "",
        "植物 U-box 蛋白综合信息数据库 — 端到端 HTTP 系统测试。",
        "",
        f"- 通过：{passed} / {total}",
        f"- 失败：{failed}",
        f"- 跳过：{len(result.skipped)}",
        f"- 错误：{len(result.errors)}",
        f"- 断言失败：{len(result.failures)}",
        "",
        "## 用例明细",
        "",
        "| 用例 | 类 | 方法 | 耗时(ms) | 结果 | 备注 |",
        "|------|-----|------|----------|------|------|",
    ]
    for r in rows:
        md.append(
            f"| {r.case_id} | {r.class_name} | {r.method} | {r.elapsed_ms} | "
            f"{'通过' if r.ok else '失败'} | {r.note} |"
        )
    md.extend(
        [
            "",
            "## 模块覆盖",
            "",
            "| 编号 | 模块 | 测试类 |",
            "|------|------|--------|",
            "| ST-01/02 | 门户与基因浏览 | TestPortalAndBrowse |",
            "| ST-03 | 基因 REST API | TestGeneApi |",
            "| ST-04 | 认证与会话 | TestAuthAndSession |",
            "| ST-05 | 基因工作台 API | TestWorkbenchApi |",
            "| ST-06 | 分析集成 | TestIntegrations |",
            "| ST-07/08 | 文献与知识图谱 | TestLiteratureAndGraph |",
            "| ST-09 | 科研工作台 | TestResearchWorkspace |",
            "| ST-10 | 统计与导出 | TestStatsExportAndTopics |",
        ]
    )
    (REPORTS / "system_test_summary.md").write_text("\n".join(md), encoding="utf-8")

    print(json.dumps(payload["summary"], ensure_ascii=False))
    print(f"报告: {REPORTS / 'system_test_summary.md'}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
