"""노래(보컬)에서 멜로디 악보 만들기 — 커버 B 방식(멜로디 추출 → 내 모델로 다시 부르기)용.

흐름: 보컬 음높이(f0, 10ms 간격) -> 음표 나누기(음높이 변화·소리 끊김·세기 골짜기) -> 가사 음절 배정 -> 악보 JSON.

- 음높이: Applio 의 RMVPE(runners/rmvpe_runner.py, Applio python 으로 실행) 또는 엔진 안의 YIN(labeling.estimate_f0).
- 결과는 "처음 안"입니다. 자동으로 나눈 음표·가사 배정은 틀릴 수 있으니 악보 화면에서 확인·수정하도록 안내합니다.
- 원곡 가수의 음높이 곡선(꺾기·비브라토)은 악보에 넣지 않습니다. 음표 높이만 넘기고, 부르는 방식은
  내 DiffSinger variance 모델(또는 보이스뱅크의 음높이 예측)이 정하게 해서 원곡과 다르게 부르도록 합니다.
"""
import math
import re

import numpy as np

import audio
from korean_g2p import is_hangul_syllable

FRAME = 0.01              # f0 프레임 간격(초)
SR = 16000                # 분석 샘플레이트
MIN_NOTE = 0.08           # 이보다 짧은 음표는 이웃에 합침
BRIDGE_GAP = 0.06         # 이보다 짧은 무성음(자음 등)은 같은 소리로 이어 봄
PITCH_JUMP = 0.8          # 반음 — 이만큼 벗어난 상태가
JUMP_FRAMES = 5           #   이 프레임 수(50ms) 이상 이어지면 새 음표
DIP_DB = 6.0              # 같은 높이 안에서 세기가 이만큼 떨어졌다 오르면 새 음표(같은 음 반복)
PHRASE_GAP = 0.30         # 이 이상 쉬면 다른 소절로 봄
PITCH_LO, PITCH_HI = 24, 108


class MelodyError(ValueError):
    pass


# ---------------- 음높이 ----------------

def load_mono(path, sr=SR):
    data, file_sr = audio.read(path)
    y = data.mean(axis=1) if data.ndim > 1 else data
    if file_sr != sr:
        y = audio.resample(y[:, None], file_sr, sr)[:, 0]
    return np.asarray(y, np.float64)


def yin_f0(y, sr=SR):
    import labeling
    f0, step = labeling.estimate_f0(y, sr, hop=int(round(sr * FRAME)), fmin=65.0, fmax=1100.0)
    return f0, step


def frame_rms_db(y, n_frames, sr=SR):
    hop = int(round(sr * FRAME))
    out = np.full(n_frames, -120.0)
    for i in range(n_frames):
        a = max(0, i * hop - hop)
        seg = y[a:i * hop + hop]
        if len(seg):
            out[i] = 20 * math.log10(max(1e-9, float(np.sqrt(np.mean(seg ** 2)))))
    return out


# ---------------- 음표 나누기 ----------------

def _runs(mask):
    """True 구간 [(시작, 끝(미포함)), ...]"""
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _median_filter(x, k=5):
    if len(x) < k:
        return x.copy()
    pad = k // 2
    xp = np.pad(x, pad, mode='edge')
    return np.array([np.median(xp[i:i + k]) for i in range(len(x))])


VIBRATO_WIN = 15          # 150ms 평균 — 비브라토(초당 4~7번 떨림)를 걸러 낸 곡선으로 경계를 찾음


def _moving_avg(x, k):
    if len(x) < 3:
        return x.copy()
    k = min(k, len(x) - (1 - len(x) % 2))
    k = max(1, k | 1)
    pad = k // 2
    xp = np.pad(x, pad, mode='edge')
    return np.convolve(xp, np.ones(k) / k, mode='valid')


def _split_by_pitch(m):
    """한 소리 구간 안의 반음 값 배열 -> 음표 경계 [(a,b), ...] (구간 기준 프레임)."""
    sm = _moving_avg(m, VIBRATO_WIN)
    bounds, start, i, n = [], 0, 0, len(m)
    while i < n:
        ref = np.median(sm[max(start, i - 30):i]) if i > start else sm[i]
        if abs(sm[i] - ref) > PITCH_JUMP:
            j = i
            while j < n and j - i < JUMP_FRAMES and abs(sm[j] - ref) > PITCH_JUMP:
                j += 1
            if j - i >= JUMP_FRAMES:
                # 정확한 경계: 원래 곡선이 새 높이에 더 가까워지는 첫 프레임
                new = np.median(m[i:min(n, i + VIBRATO_WIN)])
                cut = i
                for k in range(max(start + 1, i - VIBRATO_WIN // 2 - 2), min(n, i + VIBRATO_WIN)):
                    if abs(m[k] - new) < abs(m[k] - ref):
                        cut = k
                        break
                bounds.append((start, cut))
                start = cut
                i = max(i, cut) + JUMP_FRAMES   # 새 음표 — 다음 경계는 새 기준으로 찾음
            else:
                i = j
        else:
            i += 1
    bounds.append((start, n))
    return [(a, b) for a, b in bounds if b > a]


def _split_by_dips(a, b, db):
    """세기 골짜기에서 나누기 (같은 높이로 반복해서 부른 음절)."""
    min_f = int(round(MIN_NOTE / FRAME))
    if b - a < 2 * min_f:
        return [(a, b)]
    sm = np.convolve(db[a:b], np.ones(3) / 3, mode='same')
    w = int(round(0.15 / FRAME))
    cuts = []
    for i in range(min_f, b - a - min_f):
        if sm[i] > sm[i - 1] or sm[i] > sm[i + 1]:
            continue
        left = sm[max(0, i - w):i].max()
        right = sm[i + 1:i + 1 + w].max()
        if left - sm[i] >= DIP_DB and right - sm[i] >= DIP_DB:
            if not cuts or i - cuts[-1] >= min_f:
                cuts.append(i)
    edges = [0] + cuts + [b - a]
    return [(a + x, a + y) for x, y in zip(edges, edges[1:])]


def segment_notes(f0, db=None):
    """f0(Hz, 10ms, 0=무성) -> [{'start','end'(초),'pitch'(반음 정수),'strength'}]"""
    f0 = np.asarray(f0, np.float64)
    n = len(f0)
    if db is None:
        db = np.zeros(n)
    voiced = f0 > 0
    # 짧은 무성음 메우기
    bridge = int(round(BRIDGE_GAP / FRAME))
    filled = voiced.copy()
    for a, b in _runs(~voiced):
        if a > 0 and b < n and b - a <= bridge:
            filled[a:b] = True
    midi = np.full(n, np.nan)
    midi[voiced] = 69 + 12 * np.log2(f0[voiced] / 440.0)
    notes = []
    for a, b in _runs(filled):
        seg = midi[a:b].copy()
        idx = np.arange(len(seg))
        ok = ~np.isnan(seg)
        if ok.sum() < 2:
            continue
        seg = np.interp(idx, idx[ok], seg[ok])
        seg = _median_filter(seg, 5)
        for pa, pb in _split_by_pitch(seg):
            for da, db_ in _split_by_dips(a + pa, a + pb, db):
                part = seg[da - a:db_ - a]
                core = part[len(part) // 5:len(part) - len(part) // 5] if len(part) >= 10 else part
                pitch = int(round(float(np.median(core))))
                notes.append({'start': da * FRAME, 'end': db_ * FRAME, 'pitch': pitch,
                              'strength': float(np.max(db[da:db_])) if db_ > da else 0.0})
    return _merge_short(notes)


def _merge_short(notes):
    out = []
    for nt in notes:
        if out and nt['end'] - nt['start'] < MIN_NOTE and abs(nt['start'] - out[-1]['end']) < 1e-6:
            out[-1]['end'] = nt['end']          # 앞 음표에 붙임
            continue
        out.append(dict(nt))
    # 맨 앞 등 붙일 곳이 없던 짧은 음은 뒤 음표와 합치거나 뺌
    res = []
    for i, nt in enumerate(out):
        if nt['end'] - nt['start'] >= MIN_NOTE:
            res.append(nt)
        elif i + 1 < len(out) and abs(out[i + 1]['start'] - nt['end']) < 1e-6:
            out[i + 1]['start'] = nt['start']
    for nt in res:
        nt['pitch'] = min(PITCH_HI, max(PITCH_LO, nt['pitch']))
    return res


# ---------------- 가사 배정 ----------------

def parse_lyrics(text):
    """가사 -> 줄(소절) 목록, 줄마다 [{'syll','ws'}]. 한글 음절만 씀. (줄들, 뺀 글자 수)"""
    lines, skipped = [], 0
    for raw in str(text or '').splitlines():
        raw = re.sub(r'\[[^\]]*\]', ' ', raw)        # [Verse] 같은 구간 표시는 뺌
        line, space = [], False
        for ch in raw:
            if is_hangul_syllable(ch):
                line.append({'syll': ch, 'ws': space and bool(line)})
                space = False
            elif ch.isspace():
                space = True
            else:
                if ch.isalnum():          # 영어·숫자 등 (문장부호는 세지 않음)
                    skipped += 1
                space = True
        if line:
            lines.append(line)
    return lines, skipped


def phrases_of(notes):
    groups = []
    for nt in notes:
        if groups and nt['start'] - groups[-1][-1]['end'] < PHRASE_GAP:
            groups[-1].append(nt)
        else:
            groups.append([nt])
    return groups


def _onset_score(notes, i):
    if i == 0:
        return 1e9
    prev, cur = notes[i - 1], notes[i]
    gap = cur['start'] - prev['end']
    s = 0.0
    if gap > 1e-6:
        s += 10 + gap * 10
    if cur['pitch'] != prev['pitch']:
        s += 3
    s += max(0.0, cur.get('strength', 0) - prev.get('strength', 0)) * 0.1
    s += (cur['end'] - cur['start'])            # 긴 음표일수록 새 음절일 가능성
    return s


def _split_longest(notes):
    k = max(range(len(notes)), key=lambda i: notes[i]['end'] - notes[i]['start'])
    nt = notes[k]
    if nt['end'] - nt['start'] < 2 * MIN_NOTE:
        return False
    mid = round((nt['start'] + nt['end']) / 2, 4)
    a = dict(nt, end=mid)
    b = dict(nt, start=mid, strength=nt.get('strength', 0) + 100)   # 나눈 뒤쪽은 새 음절로
    notes[k:k + 1] = [a, b]
    return True


def assign_lyrics(notes, sylls, warnings):
    """음표 목록(한 소절 또는 전체)에 음절 배정. notes 는 바뀔 수 있음(나누기·늘리기)."""
    notes = [dict(n) for n in notes]
    if not notes:
        if sylls:
            warnings.append(f'부를 음표가 없어서 가사 {len(sylls)}글자를 쓰지 못했습니다')
        return notes
    if not sylls:
        for n in notes:
            n['lyric'] = '라'
        return notes
    while len(notes) < len(sylls) and _split_longest(notes):
        pass
    if len(notes) < len(sylls):
        warnings.append(f'음표보다 가사가 많아서 {len(sylls) - len(notes)}글자를 뺐습니다 ("{sylls[len(notes)]["syll"]}…")')
        sylls = sylls[:len(notes)]
    chosen = {0}
    if len(sylls) > 1:
        order = sorted(range(1, len(notes)), key=lambda i: -_onset_score(notes, i))
        chosen |= set(order[:len(sylls) - 1])
    k = 0
    for i, n in enumerate(notes):
        if i in chosen:
            n['lyric'] = sylls[k]['syll']
            if sylls[k]['ws']:
                n['ws'] = True
            k += 1
        else:
            prev = notes[i - 1]
            prev['end'] = n['start'] if n['start'] > prev['end'] else prev['end']   # 틈을 메워 이어 부름
            n['lyric'] = '-'
    return notes


def lyrics_to_notes(notes, lyrics_text, warnings):
    lines, skipped = parse_lyrics(lyrics_text)
    if skipped:
        warnings.append(f'한글이 아닌 글자 {skipped}개는 가사에서 뺐습니다 (영어는 한글 발음으로 적어 주세요)')
    groups = phrases_of(notes)
    if lines and len(lines) == len(groups):
        out = []
        for g, line in zip(groups, lines):
            out += assign_lyrics(g, line, warnings)
        return out
    if lines and len(lines) != len(groups):
        warnings.append(f'가사 줄 수({len(lines)})와 찾은 소절 수({len(groups)})가 달라서 전체를 한 줄로 이어 배정했습니다')
    flat = []
    for li, line in enumerate(lines):
        for si, s in enumerate(line):
            # 줄이 바뀌는 곳은 단어 경계로
            flat.append({**s, 'ws': s['ws'] or (si == 0 and li > 0)})
    out = []
    # 소절마다 글자 수를 음표 길이 비율로 나눠서, 한 소절에 가사가 몰리지 않게 함
    total = sum(g[-1]['end'] - g[0]['start'] for g in groups) or 1.0
    k = 0
    for gi, g in enumerate(groups):
        if gi == len(groups) - 1:
            take = len(flat) - k
        else:
            dur = g[-1]['end'] - g[0]['start']
            take = min(len(flat) - k, max(1 if k < len(flat) else 0, int(round(len(flat) * dur / total))))
        out += assign_lyrics(g, flat[k:k + take], warnings)
        k += take
    return out


# ---------------- 악보 ----------------

def to_score(notes, bpm=120.0):
    if not 20 <= bpm <= 300:
        raise MelodyError('BPM은 20~300 이어야 합니다')
    per = bpm / 60.0
    out = []
    for n in notes:
        if n['end'] - n['start'] < 0.03:
            continue
        item = {'start': round(n['start'] * per, 6), 'length': round((n['end'] - n['start']) * per, 6),
                'pitch': int(n['pitch']), 'lyric': n.get('lyric', '라')}
        if n.get('ws'):
            item['ws'] = True
        out.append(item)
    # 반올림으로 생긴 아주 작은 겹침 정리
    for a, b in zip(out, out[1:]):
        if a['start'] + a['length'] > b['start']:
            a['length'] = round(b['start'] - a['start'], 6)
    if out and out[0]['lyric'] == '-':
        out[0]['lyric'] = '라'
    return {'bpm': float(bpm), 'korean_rules': True, 'korean_morph': True, 'notes': out}


def transpose(notes, semis):
    for n in notes:
        n['pitch'] = min(PITCH_HI, max(PITCH_LO, n['pitch'] + int(semis)))
    return notes


def extract(f0, db, lyrics='', bpm=120.0, transpose_semis=0, max_notes=2000):
    """f0/세기 -> {'score', 'warnings', 'notes': 음표 수}"""
    warnings = []
    notes = segment_notes(f0, db)
    if not notes:
        raise MelodyError('보컬에서 음높이를 찾지 못했습니다 (보컬 분리 결과가 비었거나 너무 작습니다)')
    notes = lyrics_to_notes(notes, lyrics, warnings)
    if not str(lyrics or '').strip():
        warnings.append('가사를 넣지 않아 모든 음표 가사를 "라"로 넣었습니다')
    if transpose_semis:
        transpose(notes, transpose_semis)
    if len(notes) > max_notes:
        warnings.append(f'음표가 많아서 앞의 {max_notes}개만 넣었습니다')
        notes = notes[:max_notes]
    score = to_score(notes, bpm)
    return {'score': score, 'warnings': warnings, 'notes': len(score['notes'])}
