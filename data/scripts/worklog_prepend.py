#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""worklog_prepend.py — WORKLOG 新條目機械化插入（取代 edit 工具手插）

為什麼存在（.okf/lessons-process.md §7 之機械化升級）：
  同一吞標題事故發生 5 次——每次皆為「edit 插入式 append」：oldString
  邊界含舊條目標題行、newString 忘了原樣保留 → 歷史條目被吞。OKF 記錄
  只降低了事後發現成本（check_worklog 攔截），未降低發生率——知識擋
  不住構造瞬間的注意力盲區。本腳本讓該操作成為唯一路徑：**程式化的
  prepend 不可能吞掉任何既有行**。

用法：
  python data/scripts/worklog_prepend.py <entry.md>          # 從檔案讀新條目
  cat entry.md | python data/scripts/worklog_prepend.py      # 從 stdin
  python data/scripts/worklog_prepend.py <entry.md> --dry    # 只驗不寫
  python data/scripts/worklog_prepend.py <entry.md> --path <wk>  # 測試用路徑

行為（原子性保證）：
  1. 新條目格式檢查：以 '## 2026-' 開頭、含 '｜'、
     不含 U+FFFD / PUA U+E000..U+F8FF（同 check_worklog 規則）——
     任一不過即拒寫。
  2. 插入點 = 檔案第一個 '---' 分隔行（header 之後）；插入
     '<entry> + 空行 + --- + 空行'。既有位元組一律原樣保留。
  3. 寫入後立即跑 check_worklog.py；FAIL → 以記憶體快照回滾並退出非 0。
"""
from __future__ import annotations

import io
import os
import subprocess
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir)
DEFAULT_PATH = os.path.join(ROOT, "docs", "WORKLOG.md")

BAD_CODEPOINTS = set(range(0xE000, 0xF900)) | {0xFFFD}


def read_entry(argv: list[str]) -> str:
    if argv and argv[0] != "-" and os.path.isfile(argv[0]):
        with io.open(argv[0], encoding="utf-8-sig") as fp:   # utf-8-sig：容忍 PowerShell BOM
            return fp.read()
    data = sys.stdin.read()
    return data.lstrip("﻿") if data.startswith("﻿") else data


def validate(entry: str) -> list[str]:
    errs: list[str] = []
    first = entry.strip().splitlines()[0] if entry.strip() else ""
    if not first.startswith("## 2026-"):
        errs.append(f"條目首行必須 '## 2026-' 開頭，實際：{first[:40]!r}")
    if "｜" not in first:
        errs.append("條目首行缺 '｜' 分隔（check_worklog 同規則）")
    for i, ch in enumerate(entry):
        cp = ord(ch)
        if cp in BAD_CODEPOINTS:
            ctx = entry[max(0, i - 20):i + 20].replace("\n", "\\n")
            errs.append(f"條目含損毀字元 U+{cp:04X} @ pos {i}（ctx '{ctx}'）——描述事故用文字，不得字面")
            break
    if "**Commit**" not in entry:
        errs.append("條目缺 '**Commit**' 行（check_worklog 規則）")
    return errs


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    args = [a for a in sys.argv[1:]]
    dry = "--dry" in args
    path = DEFAULT_PATH
    if "--path" in args:
        path = args[args.index("--path") + 1]
        args = [a for a in args if a not in ("--path", path)]
    positional = [a for a in args if a != "--dry" and not a.startswith("--")]

    entry = read_entry(positional).strip()
    errs = validate(entry)
    if errs:
        print("[worklog_prepend] FAIL — 條目未寫入：")
        for e in errs:
            print("  - " + e)
        return 1

    with io.open(path, encoding="utf-8", newline="") as fp:
        original = fp.read()

    lines = original.splitlines(keepends=True)
    insert_at = None
    for i, line in enumerate(lines):
        if line.rstrip("\r\n") == "---":
            insert_at = i + 1
            break
    if insert_at is None:
        print("[worklog_prepend] FAIL — 找不到第一個 '---' 分隔行，放棄寫入")
        return 1

    eol = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    block = entry + eol + eol + "---" + eol + eol
    new_content = "".join(lines[:insert_at]) + block + "".join(lines[insert_at:])

    if dry:
        print(f"[worklog_prepend] DRY PASS（格式 OK，將插入於行 {insert_at + 1}；未寫入）")
        return 0

    with io.open(path, "w", encoding="utf-8", newline="") as fp:
        fp.write(new_content)

    # 原子回滾：寫入後跑 check_worklog，FAIL 還原快照
    r = subprocess.run([sys.executable, os.path.join("data", "scripts", "check_worklog.py")],
                       cwd=ROOT, capture_output=True)
    if r.returncode != 0:
        with io.open(path, "w", encoding="utf-8", newline="") as fp:
            fp.write(original)
        print("[worklog_prepend] FAIL — 插入後 check_worklog 不過，已回滾：")
        print((r.stdout or r.stderr).decode("utf-8", "replace").strip())
        return 1

    print(f"[worklog_prepend] PASS — 條目已插入（行 {insert_at + 1}），check_worklog 全綠")
    return 0


if __name__ == "__main__":
    sys.exit(main())
