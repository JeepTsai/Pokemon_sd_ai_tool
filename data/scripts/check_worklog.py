# -*- coding: utf-8 -*-
"""WORKLOG 完整性驗證（防呆；違規即 exit 1）：
   1. 每個條目標題以 '## 2026-' 開頭且含 '｜'
   2. 含驗證段之條目必含 **Commit** 行
   3. 不得出現 PUA/UFFFD 亂碼（PowerShell 編碼輪迴之痕跡）
   4. 案例數（數千位數字）於新版不減少（最新條目之 turn 檢查數 >= 歷史最大值）
   可從任意 cwd 執行（make / 手動）。"""
import io, os, re, sys

p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                 os.pardir, os.pardir, 'docs', 'WORKLOG.md')
s = io.open(p, encoding='utf-8').read()
errs = []

if '\uf03c' in s or '\ufffd' in s:
    errs.append('亂碼：偵測到 PUA/FFFD 字元（編碼輪迴痕跡）')

blocks = re.split(r'\n(?=## 2026-)', s)
header, entries = blocks[0], blocks[1:]
if header.strip() == '':
    errs.append('檔頭遺失')
if len(entries) == 0:
    errs.append('無條目')

for e in entries:
    first = e.split('\n')[0]
    if not first.startswith('## 2026-12'):
        errs.append('標題格式異常：%r' % first[:40])
    if '｜' not in first:
        errs.append('標題缺 ｜ 分隔：%r' % first[:40])
    if '**驗證**' in e and '**Commit**' not in e:
        errs.append('條目缺 Commit 行：%r' % first[:40])
    if e.count('## 2026') != 1:
        errs.append('條目內嵌套標題：%r' % first[:40])

# 案例數單調性：最新（最上）條目之 turn 檢查數 >= 全檔最大
flat = [int(b) for a, b in re.findall(r'turn (\d{3,5}) ?[^/]*/(\d{3,5}) ?', s)]
if flat and flat[0] < max(flat[1:], default=0):
    errs.append('最新條目 turn 檢查數 %d < 歷史最大 %d' % (flat[0], max(flat[1:])))

if errs:
    for e in errs:
        print('[FAIL]', e)
    sys.exit(1)
print('[PASS] WORKLOG 完整性：條目 %d、亂碼 0、Commit 行齊、案例數單調（%s）' % (len(entries), flat[0] if flat else '-'))
