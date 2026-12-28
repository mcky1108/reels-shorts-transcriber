"""화면 자막으로 받아쓰기를 바로잡는다. 글자 읽기는 윈도우에 들어 있는 기능(ocr.ps1)을 쓴다.
화면 글자가 그 순간 들린 말과 비슷할 때만 자막으로 보고, 간판이나 효과 글자는 무시한다.
글자마다 '눈으로 헷갈리는 정도'와 '귀로 헷갈리는 정도'를 더해 가장 그럴듯한 글자를 고른다."""
import os, re, json, subprocess, tempfile, itertools, functools, threading, queue, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
NOWIN = 0x08000000
FPS = 3
CHO, JUNG = 'ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ', 'ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
JONG = ['', *'ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ']
LETTER = re.compile(r'[0-9A-Za-z가-힣]')


def pairs(s):
    return {frozenset(p) for p in s.split()}


# 자리마다(첫소리, 가운뎃소리, 받침) 눈으로 헷갈리는 짝과 귀로 헷갈리는 짝
SEE = (pairs('ㅇㅁ ㅅㅊ ㅈㅊ ㅅㅈ ㅁㅂ ㅁㄸ ㅃㅍ ㅊㅎ'),
       pairs('ㅏㅑ ㅓㅕ ㅗㅛ ㅜㅠ ㅐㅒ ㅔㅖ ㅐㅔ ㅗㅡ ㅜㅡ ㅣㅏ ㅣㅓ ㅏㅐ ㅓㅔ'), pairs('ㅅㅈ ㅅㅊ ㄱㅋ ㄱㄲ ㄷㅌ ㅂㅍ ㅅㅆ'))
BIT = pairs('ㄱㅋ ㄷㅌ ㄱㄲ ㄷㄸ ㅂㅃ ㅅㅆ ㅈㅉ ㅂㅍ ㄷㄹ ㅌㄹ')          # 조금 닮은 첫소리
HEAR = (pairs('ㄱㄲ ㄱㅋ ㄲㅋ ㄷㄸ ㄷㅌ ㄸㅌ ㅂㅃ ㅂㅍ ㅃㅍ ㅅㅆ ㅈㅉ ㅈㅊ ㅉㅊ ㅇㅎ'),
        pairs('ㅡㅢ ㅢㅣ ㅓㅗ ㅡㅜ ㅡㅓ ㅕㅖ ㅕㅛ ㅑㅏ ㅕㅓ ㅠㅜ'), pairs('ㄴㅁ ㄴㅇ ㅁㅇ'))
SAME = pairs('ㅐㅔ ㅒㅖ ㅙㅚ ㅙㅞ ㅚㅞ')
TAIL = {'ㅅ': 'ㄷ', 'ㅆ': 'ㄷ', 'ㅈ': 'ㄷ', 'ㅊ': 'ㄷ', 'ㅌ': 'ㄷ', 'ㅎ': 'ㄷ', 'ㄲ': 'ㄱ', 'ㅋ': 'ㄱ', 'ㄳ': 'ㄱ', 'ㄺ': 'ㄱ', 'ㅍ': 'ㅂ',
        'ㅄ': 'ㅂ', 'ㄵ': 'ㄴ', 'ㄶ': 'ㄴ', 'ㄼ': 'ㄹ', 'ㄽ': 'ㄹ', 'ㄾ': 'ㄹ', 'ㅀ': 'ㄹ', 'ㄻ': 'ㅁ', 'ㄿ': 'ㅂ'}


def jamo(c):
    n = ord(c) - 0xAC00
    return (CHO[n // 588], JUNG[n // 28 % 21], JONG[n % 28]) if 0 <= n < 11172 else None


def join(a, b, c):
    return chr(0xAC00 + CHO.index(a) * 588 + JUNG.index(b) * 28 + JONG.index(c))


@functools.lru_cache(None)
def see(a, b):
    """두 글자가 눈으로 얼마나 달라 보이나"""
    x, y = jamo(a), jamo(b)
    if not x or not y:
        return 0 if a.lower() == b.lower() else 2
    return sum(0 if p == q else .25 if frozenset((p, q)) in SEE[k] else .35 if not k and frozenset((p, q)) in BIT else 1 for k, (p, q) in enumerate(zip(x, y)))


@functools.lru_cache(None)
def hear(a, b):
    """두 글자가 귀로 얼마나 달리 들리나"""
    x, y = jamo(a), jamo(b)
    if not x or not y:
        return 0 if a.lower() == b.lower() else 1.6
    d = 0
    for k, (p, q) in enumerate(zip(x, y)):
        if k == 1 and x[0] in 'ㅈㅉㅊ' and y[0] in 'ㅈㅉㅊ':   # 쳐 = 처
            p, q = (dict(zip('ㅑㅕㅛㅠ', 'ㅏㅓㅗㅜ')).get(v, v) for v in (p, q))
        if k == 2:
            p, q = TAIL.get(p, p), TAIL.get(q, q)
        s = frozenset((p, q))
        d += 0 if p == q else .1 if s in SAME else .3 if s in HEAR[k] else .9
    return d


def differ(a, b):
    return min(1, see(a, b) / 2, hear(a, b) / 1.6)


def align(a, b, free, gap=1):
    """a의 글자마다 b의 어느 글자와 짝인지. free면 b의 앞뒤가 남아도 된다. → (비용, [(i, j)]), 짝이 없으면 None"""
    n, m = len(a), len(b)
    D = [[0 if free else j * gap for j in range(m + 1)]]
    B = [[(0, -1)] * (m + 1)]
    for i in range(1, n + 1):
        row, back = [i * gap], [(-1, 0)]
        for j in range(1, m + 1):
            c = min((D[i - 1][j - 1] + differ(a[i - 1], b[j - 1]), (-1, -1)), (D[i - 1][j] + gap, (-1, 0)), (row[j - 1] + gap, (0, -1)))
            row.append(c[0])
            back.append(c[1])
        D.append(row)
        B.append(back)
    j = min(range(m + 1), key=lambda k: (round(D[n][k], 6), -k)) if free else m
    cost, i, out = D[n][j], n, []
    while i or (j and not free):
        di, dj = B[i][j]
        out.append((i - 1 if di else None, j - 1 if dj else None))
        i, j = i + di, j + dj
    return cost, out[::-1]


# ---------- 화면 읽기 ----------
def read_screen(path, ffmpeg, stop=None, workers=2):
    """[(시각, 글, 가운데 x, 위 y, 높이)]. 영상이 없거나 글자 읽기를 못 쓰면 빈 목록."""
    import numpy as np
    p = subprocess.run([ffmpeg, '-hide_banner', '-i', path], capture_output=True, stdin=subprocess.DEVNULL, creationflags=NOWIN)
    m = re.search(r'Video:.*? (\d{2,5})x(\d{2,5})', p.stderr.decode('utf-8', 'replace'))
    if not m:
        return []
    w, h = int(m[1]), int(m[2])
    if re.search(r'rotation of -?90', p.stderr.decode('utf-8', 'replace')):
        w, h = h, w
    k = 720 / min(w, h)
    w, h = int(w * k) // 4 * 4, int(h * k) // 2 * 2
    out, old, todo = [], [], queue.Queue(6)
    with tempfile.TemporaryDirectory(prefix='reels_ocr_', ignore_cleanup_errors=True) as tmp:
        def reader(n):
            q = None
            try:
                q = subprocess.Popen(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', os.path.join(HERE, 'ocr.ps1')],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=NOWIN)
                ok = q.stdout.readline().strip() == b'READY'
                while ok and (item := todo.get()) is not None:
                    t, gray, num = item
                    f = os.path.join(tmp, f'{num}.bmp')      # 읽는 쪽이 늦게 놓을 수 있어 이름을 매번 바꾼다
                    save_bmp(f, gray)
                    q.stdin.write((f + '\n').encode())
                    q.stdin.flush()
                    line = q.stdout.readline()
                    ok = bool(line)
                    for text, x, y, x2, y2 in json.loads(line or b'[]'):
                        out.append((t, text, (x + x2) / 2, y, y2 - y))
                    old.append(f)
                    for g in old[:]:
                        try:
                            os.remove(g)
                            old.remove(g)
                        except (OSError, ValueError):
                            pass
            except Exception:
                traceback.print_exc()
            finally:
                if q:
                    q.kill()
        th = [threading.Thread(target=reader, args=(n,), daemon=True) for n in range(workers)]
        [t.start() for t in th]
        v = subprocess.Popen([ffmpeg, '-v', 'error', '-i', path, '-vf', f'fps={FPS},scale={w}:{h}', '-an', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                             stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=NOWIN)
        n = 0

        def give(item):
            while any(t.is_alive() for t in th):
                try:
                    return todo.put(item, timeout=1)
                except queue.Full:
                    pass
        while not (stop and stop.is_set()) and any(t.is_alive() for t in th) and len(b := v.stdout.read(w * h * 3)) == w * h * 3:
            a = np.frombuffer(b, np.uint8).reshape(h, w, 3)
            give((n / FPS, np.where(a.min(2) > 215, 0, 255).astype(np.uint8), f'{n}a'))   # 흰 글자만 남긴 그림
            give((n / FPS, a.max(2), f'{n}b'))
            n += 1
        v.kill()
        [give(None) for _ in th]
        [t.join() for t in th]
    return sorted(out, key=lambda r: r[0])


def save_bmp(path, a):
    import struct
    h, w = a.shape
    with open(path, 'wb') as f:
        f.write(b'BM' + struct.pack('<IHHI', 1078 + w * h, 0, 0, 1078) + struct.pack('<IiiHHIIiiII', 40, w, -h, 1, 8, 0, w * h, 2835, 2835, 256, 0))
        f.write(b''.join(bytes((i, i, i, 0)) for i in range(256)))
        f.write(a.tobytes())      # 폭이 4의 배수여야 한다


# ---------- 바로잡기 ----------
def tracks(rows):
    """같은 자리에 이어서 나온 비슷한 글을 한 자막으로 묶는다."""
    live, done = [], []
    for t, text, x, y, h in rows:
        s = LETTER.findall(text)
        if len(s) < 2 or len(re.findall('[가-힣A-Za-z]', text)) < len(s) / 2:
            continue
        done += [k for k in live if t - k['e'] > 1.1]
        live = [k for k in live if t - k['e'] <= 1.1]
        for k in live:
            if abs(k['y'] - y) < 40 and align(s, LETTER.findall(k['r'][-1]), False)[0] <= .45 * max(len(s), len(LETTER.findall(k['r'][-1]))):
                k['r'].append(text)
                k['e'] = t
                break
        else:
            live.append({'s': t, 'e': t, 'y': y, 'h': h, 'x': x, 'r': [text]})
    return done + live


def merge(reads):
    """여러 번 읽은 것을 한 줄로: [(그 자리에서 읽힌 글자들, 앞에 띄어쓰기)]"""
    L = [LETTER.findall(r) for r in reads]
    size = sorted(map(len, L))[len(L) // 2]
    some = L[:: max(1, len(L) // 12)]
    best = min((i for i in range(len(L)) if len(L[i]) == size), key=lambda i: sum(align(L[i], b, False)[0] for b in some))
    base, votes = L[best], [[c] for c in L[best]]
    space = [0] * len(base)
    for r, l in zip(reads, L):
        gaps, i, sp = set(), 0, False
        for c in r:
            if LETTER.match(c):
                if sp and i:
                    gaps.add(i)
                i, sp = i + 1, False
            elif c not in "'’":
                sp = True
        for i, j in align(base, l, False)[1]:
            if i is not None and j is not None:
                votes[i].append(l[j])
                space[i] += j in gaps
    keep = [i for i, v in enumerate(votes) if len(v) - 1 >= len(L) * .4]
    return [(votes[i][1:], space[i] / max(1, len(votes[i]) - 1)) for i in keep]


def pick(seen, heard):
    """화면에서 읽힌 글자들과 들린 글자로 가장 그럴듯한 글자를 고른다."""
    top = max(set(seen), key=seen.count)
    if jamo(heard) and not jamo(top):
        return heard
    if not jamo(heard) or not jamo(top):
        return top
    if seen.count(heard) >= len(seen) * .25:
        return heard
    if seen.count(top) < 2 or max(seen.count(top), sum(see(c, top) <= .3 for c in seen)) < len(seen) * .6:
        return heard                                       # 화면에서 읽힌 글자가 제각각이면 들은 대로 둔다
    js = [jamo(c) for c in {*seen, heard} if jamo(c)]
    cand = {join(*c) for c in itertools.product(*(set(k) for k in zip(*js)))}
    n = len(seen)
    ear = 1.15 if n >= 6 else 1.3                             # 잠깐 나온 자막은 귀를 더 믿는다
    return min(cand, key=lambda c: (round(sum(see(c, s) for s in seen) / n + ear * hear(c, heard), 3), -seen.count(c), c != heard, c))


def clear(k):
    """여섯 번 넘게 읽혔거나, 읽을 때마다 똑같았나"""
    return len(k['r']) >= 6 or len(k['r']) >= 3 and len({''.join(LETTER.findall(r)) for r in k['r']}) == 1


def firm(m, path, j):
    """들린 글자 j의 양옆이 또렷하게 읽혔나(그래야 자막에 없는 말로 보고 뺀다)"""
    p = next(n for n, x in enumerate(path) if x == (None, j))
    side = [next((x[0] for x in q if x[0] is not None), None) for q in (path[p::-1], path[p:])]
    return all(i is not None and len(m[i][0]) >= 3 and max(map(m[i][0].count, m[i][0])) >= len(m[i][0]) * .7 for i in side)


def korean(text):
    return len(re.findall('[가-힣]', text)) * 2 >= len(LETTER.findall(text))


def fix(words, rows, min_score=.62):
    """words: [(낱말, 시작, 끝)] 전체. → (고친 words, 쓰인 자막 수)"""
    slot = []          # 글자 하나씩: [글자, 시각, 낱말 번호, 낱말 안 자리]
    for n, (w, s, e) in enumerate(words):
        for k, c in enumerate(w):
            if LETTER.match(c):
                slot.append([c, s + (e - s) * (k + .5) / len(w), n, k])
    head = {next(i for i, s in enumerate(slot) if s[2] == n) for n in {s[2] for s in slot}}
    if not slot or not korean(''.join(w[0] for w in words)):   # 영어는 I와 l, O와 0을 헷갈려 오히려 나빠졌다
        return words, 0
    caps = []
    for k in tracks(rows):
        if len(k['r']) < 2:
            continue
        k['m'] = merge(k['r'])
        if len(k['m']) < 2:
            continue
        k['top'] = [max(set(v), key=v.count) for v, _ in k['m']]
        k['idx'] = [i for i, s in enumerate(slot) if k['s'] - 1.2 <= s[1] <= k['e'] + 1.2]
        cost, k['path'] = align(k['top'], [slot[i][0] for i in k['idx']], True) if k['idx'] else (99, [])
        k['score'] = 1 - cost / len(k['m'])
        k['text'] = ''.join((' ' if g > .5 else '') + c for c, (_, g) in zip(k['top'], k['m'])).strip()
        caps.append(k)
    sure = sorted(k['y'] for k in caps if k['score'] >= .8 and len(k['m']) >= 5)
    if len(sure) < 3:                                      # 말과 맞는 자막이 거의 없으면 손대지 않는다
        return words, 0
    band = sure[len(sure) // 2]                            # 자막이 나오는 높이
    new, more, used, ok, best = {}, {}, 0, [], {}
    for k in caps:
        near = abs(k['y'] - band) < 130
        n = len(k['m'])
        if k['score'] < (min_score if n >= 3 else .85) or not near and (k['score'] < .9 or n < 6):
            continue
        ok.append(k)
        for i, j in k['path']:
            if i is not None and j is not None:
                d = differ(k['top'][i], slot[k['idx'][j]][0])
                best[k['idx'][j]] = min(d, best.get(k['idx'][j], 9))
    for k in ok:
        path, idx = k['path'], k['idx']
        for end in (-1, 0):                                # 옆 자막의 말까지 침범한 양 끝은 버린다
            while path:
                i, j = path[end]
                if i is not None and j is not None and differ(k['top'][i], slot[idx[j]][0]) <= min(.9, best[idx[j]] + .3):
                    break
                path.pop(end)
        if not path:
            continue
        used += 1
        m, score = k['m'], k['score']
        hit = [j for i, j in path if i is not None and j is not None]
        first, last, prev = min(hit), max(hit), None
        for i, j in path:
            if i is None:                                  # 들렸지만 자막에 없는 글자
                if first < j < last and clear(k) and firm(m, path, j):
                    new.setdefault(idx[j], []).append((score, '', None, 1))
            elif j is None:                                # 자막에만 있는 글자
                if prev is not None and prev < last and jamo(k['top'][i]) and clear(k) and m[i][0].count(k['top'][i]) >= len(m[i][0]) * .7:
                    more.setdefault(idx[prev], []).append((score, (' ' if m[i][1] > .5 else '') + k['top'][i]))
            else:
                gap = m[i][1] > (0 if idx[j] in head and len(k['r']) >= 6 else -1 if idx[j] in head else .5) if j > first else None
                new.setdefault(idx[j], []).append((score, c := pick(m[i][0], slot[idx[j]][0]), gap, m[i][0].count(c) / len(m[i][0])))
                prev = j
    # 같은 말이 여러 번 나오면 자막에서 확인된 표기로 맞춘다(개처 → 개쳐)
    seen = {}
    for i in range(len(slot) - 1):
        if slot[i][2] == slot[i + 1][2] and i in new and i + 1 in new:
            now = tuple(max(new[k], key=lambda v: v[0])[1] for k in (i, i + 1))
            seen.setdefault((slot[i][0], slot[i + 1][0]), []).append(now)
    for i in range(len(slot) - 1):
        old = slot[i][0], slot[i + 1][0]
        v = seen.get(old, [])
        if slot[i][2] != slot[i + 1][2] or len(v) < 3 or all(max(new[k], key=lambda v: v[0])[3] > .6 for k in (i, i + 1) if k in new) and i in new and i + 1 in new:
            continue
        to = max(set(v), key=v.count)
        if to != old and v.count(to) >= len(v) * .6 and all(map(jamo, to)) and sum(map(hear, old, to)) < .5:
            for k, c in zip((i, i + 1), to):
                new.setdefault(k, []).append((2, c, None, 1))
    out = rebuild(words, slot, new, more)
    return [(re.sub(r'^엔데(?=\W*$)', '앤데', w), s, e) for w, s, e in out], used


def rebuild(words, slot, new, more):
    by = {(s[2], s[3]): i for i, s in enumerate(slot)}
    out = []           # (글자, 시작, 끝) 띄어쓰기 포함
    for n, (w, s, e) in enumerate(words):
        lead = n > 0
        for k, c in enumerate(w):
            t = s + (e - s) * k / max(1, len(w)), s + (e - s) * (k + 1) / max(1, len(w))
            i = by.get((n, k))
            sp = lead and k == 0
            if i is not None and i in new:
                _, c, g, _ = max(new[i], key=lambda v: v[0])
                g = next((v[2] for v in new[i] if v[2] is not None), None) if g is None else g
                if g is not None and not (k and not LETTER.match(w[k - 1])):
                    sp = g
            if sp or out and out[-1][0] in '.?!' and LETTER.match(c or ' '):
                out.append((' ', t[0], t[0]))
            if c:
                out.append((c, *t))
            if i is not None and i in more:
                sc = max(v[0] for v in more[i])
                out += [(x, t[1], t[1]) for v, a in more[i] if v == sc for x in a]
    res, cur = [], []
    for c in out + [(' ', 0, 0)]:
        if c[0] == ' ':
            if cur:
                res.append((''.join(x[0] for x in cur), cur[0][1], cur[-1][2]))
            cur = []
        else:
            cur.append(c)
    return res
