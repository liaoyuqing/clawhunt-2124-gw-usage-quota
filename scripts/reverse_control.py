"""反向对照：故意把实现改坏，检查必须变红。

做法：把工程整体复制到临时目录，在副本上分别注入四类缺陷，重跑验收检查脚本，
要求对应的 AC 状态项「期望值 != 实测值」且脚本以非 0 退出。
原工程目录不受影响（缺陷只注入副本）。

五类缺陷：
- AC1：daily 不再为缺数据的日期补 0（直接把那天从序列里去掉）。
- AC2：把区间上限从 92 天放宽到 1000 天。
- AC3：把 cost_fen / used_cost_fen / limit_cost_fen 从整数改成浮点数。
- AC4：把 sales_rep 加进可读角色集合。
- AC5：把 IAM 默认模式改成 fail-open（无条件启用请求头角色桩）。

用法：python scripts/reverse_control.py
退出码：0 表示五类缺陷都如期让检查变红；1 表示有缺陷没被抓到。
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CHECK_DIR = ROOT / "docs" / "checks"
WORK_ROOT = CHECK_DIR / "tmp" / "reverse"

#: 每类缺陷：(名称, 期望变红的 AC, [(相对路径, 原文, 替换文本), ...])
DEFECTS: list[tuple[str, str, list[tuple[str, str, str]]]] = [
    (
        "AC1-去掉缺数据补零",
        "AC1",
        [
            (
                "app/services/usage_service.py",
                "        for day in span.dates():\n            bucket = by_day.get(day, _Bucket())",
                "        for day in [d for d in span.dates() if d in by_day]:\n            bucket = by_day.get(day, _Bucket())",
            ),
        ],
    ),
    (
        "AC2-放宽区间上限",
        "AC2",
        [
            (
                "scripts/_harness.py",
                "        max_range_days=92,",
                "        max_range_days=1000,",
            ),
        ],
    ),
    (
        "AC3-金额改成浮点数",
        "AC3",
        [
            ("app/schemas.py", "    cost_fen: int = Field(ge=0", "    cost_fen: float = Field(ge=0"),
            ("app/schemas.py", "    used_cost_fen: int = Field(ge=0", "    used_cost_fen: float = Field(ge=0"),
            ("app/schemas.py", "    limit_cost_fen: int = Field(ge=0", "    limit_cost_fen: float = Field(ge=0"),
        ],
    ),
    (
        "AC4-禁用角色校验（is_allowed_role 恒真）",
        "AC4",
        [
            (
                "app/security/iam.py",
                "    return identity.has_any(allowed)",
                "    return True",
            ),
        ],
    ),
    (
        "AC5-IAM 默认改为 fail-open（无条件启用请求头角色桩）",
        "AC5",
        [
            (
                "app/security/iam.py",
                '    if _iam_mode() != IAM_MODE_STUB:\n        return DenyAllRoleResolver()',
                '    if False:\n        return DenyAllRoleResolver()',
            ),
        ],
    ),
]


def _apply_defect(target: Path, patches: list[tuple[str, str, str]]) -> list[str]:
    """在副本里注入缺陷，返回实际改动的文件列表。"""
    touched: list[str] = []
    for relative, old_text, new_text in patches:
        path = target / relative
        content = path.read_text(encoding="utf-8")
        if old_text not in content:
            raise RuntimeError("缺陷注入点没找到：" + relative + " / " + old_text[:60])
        path.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
        touched.append(relative)
    return touched


def _run_checks(target: Path) -> tuple[int, str]:
    """在副本里跑验收检查脚本，返回（退出码, 输出）。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    completed = subprocess.run(
        [sys.executable, str(target / "scripts" / "run_checks.py")],
        cwd=str(target), capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env,
    )
    return completed.returncode, completed.stdout + completed.stderr


def _mismatched_rows(output: str, ac: str) -> list[str]:
    """从检查脚本输出里取出某个 AC 的期望值与实测值不一致的行。"""
    bad: list[str] = []
    for line in output.splitlines():
        if not line.startswith(ac + "|"):
            continue
        parts = line.split("|")
        if len(parts) >= 4 and parts[2] != parts[3]:
            bad.append(line)
    return bad


def main() -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    if WORK_ROOT.exists():
        shutil.rmtree(WORK_ROOT)
    WORK_ROOT.mkdir(parents=True, exist_ok=True)

    log_lines: list[str] = []
    all_caught = True

    for index, (name, ac, patches) in enumerate(DEFECTS, start=1):
        target = WORK_ROOT / f"case{index}"
        shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache",
                                                              ".mypy_cache", "tmp", "docs"))
        (target / "docs" / "checks").mkdir(parents=True, exist_ok=True)
        touched = _apply_defect(target, patches)
        code, output = _run_checks(target)
        bad_rows = _mismatched_rows(output, ac)
        caught = (code != 0) and bool(bad_rows)
        all_caught = all_caught and caught

        log_lines.append(f"case={index} defect={name} expect_red_ac={ac}")
        log_lines.append("  patched_files=" + ",".join(touched))
        log_lines.append(f"  checks_exit_code={code}")
        log_lines.append(f"  mismatched_rows_for_{ac}=" + str(len(bad_rows)))
        for row in bad_rows:
            log_lines.append("    " + row)
        verdict = "RED_AS_EXPECTED" if caught else "NOT_CAUGHT"
        log_lines.append("  verdict=" + verdict)
        log_lines.append("")

    log_lines.append("summary=" + ("ALL_DEFECTS_CAUGHT" if all_caught else "SOME_DEFECTS_NOT_CAUGHT"))
    (CHECK_DIR / "reverse-control.log").write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    print("\n".join(log_lines))
    print("RESULT: " + ("PASS" if all_caught else "FAIL"))
    return 0 if all_caught else 1


if __name__ == "__main__":
    raise SystemExit(main())