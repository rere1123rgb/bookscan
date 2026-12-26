"""쪽 번호 읽기.

책마다 쪽 번호 위치·모양이 다르고, 쪽 번호가 없는 페이지(표지·간지·빈 쪽)도 있다. 그래서
1) 페이지 위·아래 여백 띠에서 숫자가 든 글자 덩어리를 모두 후보로 읽어 두고(read_candidates),
2) 책 전체를 보고 '스캔 순서에 따라 1씩 늘어나는' 후보가 가장 많이 나오는 띠를 그 책의 쪽 번호 자리로
   고른 뒤 페이지마다 번호를 정한다(assign). 본문 속 번호·연도처럼 다른 숫자는 이 규칙에 덜 맞아 걸러진다.
글자 위치 찾기는 OCR 엔진의 검출 단계가 느려서(띠 하나 1초 이상) 잉크 덩어리로 직접 찾고,
OCR 은 잘라낸 조각을 읽는 데만 쓴다.
"""
import re
from collections import Counter

import cv2
import numpy as np

BAND = 0.10         # 위·아래 여백 띠 높이(페이지 높이 대비)
_ocr = None


def _reader():
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR(intra_op_num_threads=1, use_cls=False)
    return _ocr


def _text_boxes(band, dpi):
    """여백 띠에서 글자 줄(단어) 덩어리 상자들."""
    g = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    ink = (g < np.median(g) - 60).astype(np.uint8)
    px = dpi / 25.4                                   # 1mm 당 픽셀
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(int(2.5 * px), 3), max(int(0.6 * px), 1)))
    merged = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, k)  # 글자끼리 이어 단어로
    n, _, stats, _ = cv2.connectedComponentsWithStats(merged)
    boxes = []
    for x, y, w, h, area in stats[1:]:
        # 글자 높이 1.2~8mm, 너비는 띠의 절반 미만(긴 선·그림 제외)
        if 1.2 * px <= h <= 8 * px and w < band.shape[1] * 0.5 and area > 0.15 * w * h * 0 + 4:
            boxes.append((x, y, w, h))
    boxes.sort(key=lambda b: -b[2] * b[3])
    return boxes[:8]


def read_candidates(page_img, dpi, bands=('top', 'bottom')):
    """바로 세운 페이지 이미지에서 여백의 숫자 후보 [(띠, 가로위치 0~1, 숫자)].
    bands: 읽을 띠. 책의 쪽 번호 자리가 이미 정해졌으면 그 띠만 읽어 시간을 아낀다."""
    h, w = page_img.shape[:2]
    out = []
    ocr = _reader()
    for name, y0, y1 in (('top', 0, int(h * BAND)), ('bottom', int(h * (1 - BAND)), h)):
        if name not in bands:
            continue
        band = page_img[y0:y1]
        for x, y, bw, bh in _text_boxes(band, dpi):
            m = max(int(bh * 0.4), 4)
            crop = band[max(y - m, 0):y + bh + m, max(x - m, 0):x + bw + m]
            res, _ = ocr(crop, use_det=False, use_cls=False, use_rec=True)
            if not res:
                continue
            text = res[0][0] if isinstance(res[0], (list, tuple)) else str(res[0])
            for num in re.findall(r'(?<!\d)(\d{1,4})(?!\d)', text):
                out.append((name, round((x + bw / 2) / w, 3), int(num)))
    return out


def _cands(p, rot):
    """실제 결과 방향(rot)으로 세웠을 때 읽은 후보. 분석 때 두 방향(자기 판단·180°)으로 읽어 둔다.
    90° 어긋난 방향이면 읽은 게 없다고 본다."""
    c = p.get('pno_cands') or {}
    return c.get(str(rot % 360), []) if isinstance(c, dict) else []


def assign(pages, rots=None):
    """자동으로 읽은 번호를 정한 뒤, 사용자가 정한 것을 우선 적용한다:
    표지(cover='front') = 0쪽, 뒷표지(cover='back') = 마지막 번호 + 1, 직접 입력한 번호(pno_manual),
    '번호 없는 쪽'(no_pno). 반환은 _assign_auto 와 같다."""
    res = _assign_auto(pages, rots)
    for p in pages:
        if p.get('cover') == 'front':
            p['pno'] = 0                      # 표지 = 0쪽
        elif p.get('no_pno'):
            p['pno'] = None
        elif p.get('pno_manual') is not None:
            p['pno'] = p['pno_manual']
    # 뒷표지 = 책의 마지막 번호 + 1 (페이지가 늘어도 항상 맨 끝을 따라간다)
    backs = [p for p in pages if p.get('cover') == 'back']
    if backs:
        last = max((p['pno'] for p in pages if p.get('pno') is not None and p.get('cover') != 'back'), default=0)
        for p in backs:
            p['pno'] = last + 1
    return res


def suggest(pages, i):
    """i 번째 페이지의 쪽 번호 추측: 가장 가까운 앞(없으면 뒤) 번호 페이지에서 위치 차이만큼."""
    for j in range(i - 1, -1, -1):
        if pages[j].get('pno') is not None:
            return pages[j]['pno'] + (i - j)
    for j in range(i + 1, len(pages)):
        if pages[j].get('pno') is not None:
            return max(pages[j]['pno'] - (j - i), 1)
    return i + 1


_RAW = re.compile(r'^(.+)-(?:imp)?(\d{4})\.\w+$')
NEAR = 15           # 번호가 이어지는지 볼 앞뒤 범위(스캔 순번)


def _batches(pages):
    """[(묶음 이름, [(스캔 순번, 목록 위치)...])]. 목록에서 순서를 바꿔도 스캔 순번은 그대로라 번호가 흔들리지 않는다."""
    out = {}
    for i, p in enumerate(pages):
        m = _RAW.match(p.get('raw') or '')
        key, n = (m.group(1), int(m.group(2))) if m else ('', i)
        out.setdefault(key, []).append((n, i))
    return [(k, sorted(v)) for k, v in out.items()]


def _support(batch, cands, band, step):
    """{목록 위치: {번호: 앞뒤에서 이어지는 페이지 수}} — 스캔 순번이 1 늘 때 번호가 step(+1/-1)씩 바뀌는지."""
    vals = [(n, i, {v for b, _, v in cands[i] if b == band}) for n, i in batch]
    res = {}
    for a, (n, i, vs) in enumerate(vals):
        for v in vs:
            c = 0
            for k in range(max(a - NEAR, 0), min(a + NEAR + 1, len(vals))):
                m, _, other = vals[k]
                if k != a and v + step * (m - n) in other:
                    c += 1
            res.setdefault(i, {})[v] = c
    return res


def _assign_auto(pages, rots=None):
    """pages(목록 순서)의 'pno_cands' 로 쪽 번호 자리를 정하고 page['pno'] 를 채운다(못 읽으면 None).
    한 번에 스캔한 묶음마다 번호가 1씩 커지는지(앞에서부터) 작아지는지(뒤에서부터 거꾸로) 따로 본다.
    앞뒤 번호가 이어지는데 그 쪽만 못 읽었으면 순서로 채운다.
    rots: 페이지마다 실제 결과 방향(없으면 OCR 때 방향 그대로).
    'pno_est' 에는 번호 없는 쪽(표지·간지)의 자리 추정값을 넣는다(정렬용).
    반환: (고른 띠 이름 또는 None(쪽 번호가 있는 책으로 보기 어려울 때), 규칙에 맞은 페이지 수)."""
    rots = rots or [p.get('pno_rot', 0) for p in pages]
    cands = [_cands(p, r) for p, r in zip(pages, rots)]
    for p in pages:
        p['pno'] = p['pno_est'] = None
    batches = _batches(pages)
    best = (0, None, None)
    for band in ('top', 'bottom'):
        plan, total = [], 0
        for _, b in batches:
            opts = []
            for step in (1, -1):
                sup = _support(b, cands, band, step)
                sure = {}
                for i, vs in sup.items():
                    v = max(vs, key=vs.get)
                    if vs[v] >= 2:
                        sure[i] = v
                opts.append((len(sure), step, sure))
            top = max(opts, key=lambda o: o[0])
            plan.append((b, top[1], top[2]))
            total += top[0]
        if total > best[0]:
            best = (total, band, plan)
    n, band, plan = best
    if n < max(3, len(pages) * 0.2):                # 규칙에 맞는 페이지가 너무 적으면 쪽 번호 없는 책
        return None, n
    spots = [x for b, _, sure in plan for _, i in b if i in sure
             for bd, x, v in cands[i] if bd == band and v == sure[i]]

    def at_spot(x):
        """다른 페이지에서 쪽 번호가 있던 가로 자리인가(본문 속 숫자·연도를 거른다)."""
        return sum(abs(x - s) < 0.03 for s in spots) >= max(2, len(spots) * 0.05)

    votes = Counter(v - i for i, c in enumerate(cands) for b, _, v in c if b == band)
    offset = votes.most_common(1)[0][0] if votes else 0
    for b, step, sure in plan:
        for a, (num, i) in enumerate(b):
            p = pages[i]
            if i in sure:
                p['pno'] = sure[i]
                continue
            prev = next(((m, sure[k]) for m, k in reversed(b[:a]) if k in sure), None)
            nxt = next(((m, sure[k]) for m, k in b[a + 1:] if k in sure), None)
            here = [v + step * (num - m) for m, v in (x for x in (prev, nxt) if x)]
            vals = [(x, v) for bd, x, v in cands[i] if bd == band]
            spot = [v for x, v in vals if at_spot(x)]
            # '131' 이 '1','31' 로 떨어져 읽히기도 한다: 같은 자리 숫자를 이으면 앞뒤 번호에 맞는지 본다
            joined = {}
            for x, v in vals:
                joined[x] = joined.get(x, '') + str(v)
            whole = [h for h in here if str(h) in joined.values()]
            if whole:
                p['pno'] = whole[0]
            elif len(here) == 2 and here[0] == here[1]:
                p['pno'] = here[0]                 # 앞뒤가 딱 이어진다: 못 읽었거나 잘못 읽은 쪽
            elif len(here) == 2:                   # 사이에 빠진 쪽이 있거나 다른 쪽이 끼어 있다
                lo, hi = sorted((prev[1], nxt[1]))
                ok = [v for v in spot if lo < v < hi] or spot
                p['pno'] = ok[0] if ok else None
            elif here:                             # 묶음의 맨 앞·맨 뒤(표지일 수 있다)
                p['pno'] = here[0] if here[0] in spot else spot[0] if spot else None
            elif vals:                             # 몇 장만 다시 스캔한 묶음: 견줄 앞뒤가 없다
                pool = spot or [v for _, v in vals]
                p['pno'] = min(pool, key=lambda v: abs(v - (i + offset)))
            if here:
                near = min((x for x in (prev, nxt) if x), key=lambda x: abs(x[0] - num))
                p['pno_est'] = near[1] + step * (num - near[0])
    return band, n


def sort_order(pages):
    """쪽 번호 순서로 놓은 목록 위치들. 번호 없는 쪽(표지·간지·빈 면)은 스캔 때 이웃하던 쪽 옆에 둔다."""
    key, last = [], None
    for i, p in enumerate(pages):
        v = p['pno'] if p.get('pno') is not None else p.get('pno_est')
        if v is None:
            v = last if last is not None else float('-inf')
        last = v
        key.append((v, 0 if p.get('pno') is not None else (-1 if p.get('pno_est') is not None and v <= 0 else 1), i))
    return [k[2] for k in sorted(key)]


def is_reversed(pages):
    """번호가 뒤에서부터 거꾸로 놓인 구간이 있나(6쪽 이상 이어서 1씩 작아짐)."""
    run = 0
    for a, b in zip(pages, pages[1:]):
        x, y = a.get('pno'), b.get('pno')
        run = run + 1 if x is not None and y is not None and y == x - 1 else 0
        if run >= 5:
            return True
    return False


def check(pages):
    """목록 순서에서 쪽 번호로 본 문제: (빠진 구간 [(앞 번호, 뒤 번호, 빠진 수)], 중복 번호 [..]).
    번호 없는 페이지가 사이에 있으면 그만큼은 빠진 게 아니라고 본다(표지·간지 등)."""
    nums = [(i, p['pno']) for i, p in enumerate(pages) if p.get('pno') is not None]
    missing = []
    for (i, a), (j, b) in zip(nums, nums[1:]):
        lost = (b - a - 1) - (j - i - 1)
        if b > a and lost > 0:
            missing.append((a, b, lost))
    dup = sorted(v for v, c in Counter(v for _, v in nums).items() if c > 1)
    return missing, dup


def _runs(nums):
    """번호 있는 페이지마다, 앞뒤로 번호가 1씩 이어지는 길이(본문 속에 있는지 가늠).
    nums: [(목록 위치, 번호)] 목록 순서."""
    n = len(nums)
    back, fwd = [0] * n, [0] * n
    for k in range(1, n):
        if nums[k][1] == nums[k - 1][1] + 1:
            back[k] = back[k - 1] + 1
    for k in range(n - 2, -1, -1):
        if nums[k + 1][1] == nums[k][1] + 1:
            fwd[k] = fwd[k + 1] + 1
    return [b + f for b, f in zip(back, fwd)]


def place_index(pages, pno):
    """쪽 번호 pno 인 페이지가 들어갈 자리(pages 순서 기준 0..len).
    번호가 가장 가까운 앞 번호(없으면 뒤 번호) 페이지 옆. 같은 번호가 여러 장이면(복사본·재스캔본이
    끝에 따로 있는 등) 앞뒤 번호가 이어지는 쪽, 즉 본문 속에 있는 페이지를 기준으로 삼는다.
    (예전엔 '작은 번호 중 목록에서 가장 뒤에 있는 페이지 뒤'라, 끝에 몰려 있는 복사본 옆으로 가서
    옮겼다고 하고도 그 자리에 머무는 일이 있었다)"""
    nums = [(i, p['pno']) for i, p in enumerate(pages) if p.get('pno') is not None]
    if not nums:
        return len(pages)
    run = _runs(nums)
    lower = [k for k, (_, v) in enumerate(nums) if v < pno]
    upper = [k for k, (_, v) in enumerate(nums) if v > pno]
    pred = succ = None
    if lower:
        best = max(nums[k][1] for k in lower)
        pred = max((k for k in lower if nums[k][1] == best), key=lambda k: run[k])
    if upper:
        best = min(nums[k][1] for k in upper)
        succ = max((k for k in upper if nums[k][1] == best), key=lambda k: run[k])
    if pred is not None and succ is not None:
        if nums[pred][0] < nums[succ][0]:      # 앞뒤 번호가 순서대로 있다: 앞 번호 바로 뒤
            return nums[pred][0] + 1
        # 앞뒤 번호가 서로 엇갈린 곳에 있다: 본문 속에 있는(이어지는 길이가 긴) 쪽 옆
        return nums[pred][0] + 1 if run[pred] >= run[succ] else nums[succ][0]
    if pred is not None:
        return nums[pred][0] + 1
    return nums[succ][0]

