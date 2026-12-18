import re
src = open(r'data\vendor\pokemon-showdown\data\abilities.ts', encoding='utf-8').read()
lines = src.split('\n')
starts = [(i, l) for i, l in enumerate(lines) if re.match(r'\t\w+: \{', l)]
for t, line in enumerate(lines):
    if 'onTryHit' not in line:
        continue
    nm = None
    for i, l in reversed(starts):
        if i < t:
            nm = l.strip().rstrip(': {')
            break
    # 印出 onTryHit 前後 6 行
    ctx = '\n'.join(x.strip() for x in lines[t:t + 7])
    print('=== %s (line %d)' % (nm, t + 1))
    print(ctx)
    print()
