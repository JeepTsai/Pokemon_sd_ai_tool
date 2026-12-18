#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""repo_guard.py — repo 完整性守衛（git pre-commit / 手動皆可）

檢查（任何一項失敗即 exit 1，擋下 commit）：
  1. 追蹤檔（含 staged 新檔）不得含損毀字元 U+FFFD 或 PUA U+E000..U+F8FF
     ——歷史三次「編輯管線編碼事故」之機械防線（.okf/lessons-process §1/§7）。
  2. WORKLOG 完整性（委派 check_worklog.py：條目結構、PUA/FFFD、案例數不倒退）。

用法：
  python data/scripts/repo_guard.py          # 掃全 repo（pre-commit 呼叫）
  python data/scripts/repo_guard.py --staged # 僅掃 staged 檔（pre-commit 預設路徑）
"""
from __future__ import annotations

import io
import os
import re
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir)

# 只掃文字檔；二進位與生成物（static/*.bin、案例 dump 等由產生器保證）排除
TEXT_EXT = (
    ".md", ".txt", ".py", ".mjs", ".js", ".ts", ".c", ".h",
    ".json", ".jsonc", ".yml", ".yaml", ".mk", ".toml",
)
EXCLUDE_PATHS = (
    os.path.join("data", "vendor"),           # vendor 快照唯讀，不掃
    os.path.join(".opencode", "plugins", "okf-guard.ts"),  # self 防護腳本本體（掃自己會誤報示範字元）
)

BAD_CODEPOINTS = set(range(0xE000, 0xF900)) | {0xFFFD}


def _git(args: list[str]) -> str:
    """Windows 防呆：git 輸出一律 UTF-8 解碼（cp950 預設會炸——OKF 編碼教訓）。"""
    out = subprocess.run(["git"] + args, capture_output=True, cwd=ROOT,
                         encoding="utf-8", errors="replace")
    return out.stdout or ""


def list_files(staged_only: bool) -> list[str]:
    if staged_only:
        files = _git(["diff", "--cached", "--name-only", "--diff-filter=ACM"]).splitlines()
    else:
        files = _git(["ls-files"]).splitlines()
        files += _git(["ls-files", "--others", "--exclude-standard"]).splitlines()
    return [
        f for f in files
        if os.path.splitext(f)[1].lower() in TEXT_EXT
        and not any(f.replace("\\", "/").startswith(p.replace("\\", "/")) for p in EXCLUDE_PATHS)
        and os.path.isfile(os.path.join(ROOT, f))
    ]


def scan_bad_chars(path: str) -> list[tuple[int, int, str]]:
    """回傳 [(pos, codepoint, context)]；逐字掃描（不信 IndexOf——lessons §7）。"""
    hits: list[tuple[int, int, str]] = []
    try:
        with io.open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as fp:
            text = fp.read()
    except (OSError, UnicodeDecodeError):
        return hits
    for i, ch in enumerate(text):
        cp = ord(ch)
        if cp in BAD_CODEPOINTS:
            ctx = text[max(0, i - 24):i + 24].replace("\n", "\\n")
            hits.append((i, cp, ctx))
            if len(hits) >= 3:
                break
    return hits


def main() -> int:
    staged_only = "--staged" in sys.argv
    failures: list[str] = []

    files = list_files(staged_only)
    for f in files:
        for pos, cp, ctx in scan_bad_chars(f):
            failures.append(
                f"{f}: 損毀字元 U+{cp:04X} @ pos {pos}（ctx '{ctx}'）"
                f"——編輯管線編碼事故；以 byte 級切除重組修復，不得手寫該字元"
            )

    # WORKLOG 完整性（僅全 repo 模式跑；staged 模式交由 check_worklog 全量）
    if not staged_only:
        r = subprocess.run([sys.executable, os.path.join("data", "scripts", "check_worklog.py")],
                            cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            failures.append(f"check_worklog FAIL: {r.stdout.strip()} {r.stderr.strip()}")

    if failures:
        print("[repo_guard] FAIL — 修復後才可 commit：")
        for m in failures:
            print("  - " + m)
        return 1
    print(f"[repo_guard] PASS（掃描 {len(files)} 文字檔）")
    return 0


if __name__ == "__main__":
    # Windows console 防呆：輸出 UTF-8（cp950 編碼 U+FFFD 會炸——本腳本就是要印它）
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(main())
