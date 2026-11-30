"""악보(음표+가사) 처리: 검증, DiffSinger .ds 생성, MIDI 내보내기.

악보 JSON 형식 (UI가 보내는 값):
{
  "bpm": 120,                                  # 처음 템포
  "tempos": [[16, 90], ...],                   # (선택) 박 위치에서 바뀌는 템포 — tempo.py
  "korean_rules": true, "korean_morph": true,  # 음운 변동 / 형태소 분석 규칙
  "notes": [
    {"start": 0.0, "length": 1.0, "pitch": 60, "lyric": "가"},   # start/length 단위: 박(beat)
    {"start": 1.0, "length": 1.0, "pitch": 62, "lyric": "-"}     # "-" = 앞 음절을 이어서 부름(슬러)
  ]
}
"""
import copy
import math
import struct

import korean_morph
from curves import ScoreCurves, clean_curves
from korean_g2p import is_hangul_syllable, pronounce, syllable_to_phonemes
from tempo import TempoError, TempoMap

MAX_NOTES = 2000
MAX_SECONDS = 600
SLUR = '-'
SPLIT_REST_SEC = 1.0      # 이 길이 이상 쉼표에서 구간을 나눔
LEAD_SEC = 0.3            # 구간 앞 쉼(SP) 길이
TAIL_SEC = 0.2            # 구간 뒤 쉼(SP) 길이
F0_TIMESTEP = 0.005
NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


class ScoreError(ValueError):
    pass


def midi_to_name(m):
    return f'{NOTE_NAMES[m % 12]}{m // 12 - 1}'


def midi_to_hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _num(v, name):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ScoreError(f'{name} 값이 숫자가 아닙니다')
    return float(v)


def tempo_map(score):
    try:
        return TempoMap(score)
    except TempoError as exc:
        raise ScoreError(str(exc)) from exc


def validate_score(score):
    """검증 후 초 단위 음표 목록 반환: [{start, end, pitch, lyric, pron, ws, idx, said}] (시간순).
    idx = 원래 음표 번호, said = 엔진이 미리 계산해 넣은 발음 (외부 렌더러용, 없으면 None)."""
    if not isinstance(score, dict):
        raise ScoreError('악보 형식이 올바르지 않습니다')
    tm = tempo_map(score)
    notes = score.get('notes')
    if not isinstance(notes, list) or not 1 <= len(notes) <= MAX_NOTES:
        raise ScoreError(f'음표는 1~{MAX_NOTES}개여야 합니다')
    out = []
    for i, n in enumerate(notes):
        if not isinstance(n, dict):
            raise ScoreError(f'{i + 1}번째 음표 형식 오류')
        b0 = _num(n.get('start'), f'{i + 1}번째 음표 시작')
        bl = _num(n.get('length'), f'{i + 1}번째 음표 길이')
        if b0 < 0 or bl <= 0:
            raise ScoreError(f'{i + 1}번째 음표 시간이 올바르지 않습니다')
        start = tm.to_sec(b0)
        length = tm.to_sec(b0 + bl) - start
        pitch = n.get('pitch')
        if not isinstance(pitch, int) or isinstance(pitch, bool) or not 24 <= pitch <= 108:
            raise ScoreError(f'{i + 1}번째 음표 음높이는 24~108 정수여야 합니다')
        lyric = str(n.get('lyric', '')).strip()
        if lyric != SLUR and not is_hangul_syllable(lyric):
            raise ScoreError(f'{i + 1}번째 음표 가사는 한글 한 글자 또는 "-"여야 합니다: {lyric!r}')
        pron = str(n.get('pron') or '').strip()
        if pron and (lyric == SLUR or not is_hangul_syllable(pron)):
            raise ScoreError(f'{i + 1}번째 음표 발음은 한글 한 글자여야 합니다 ("-" 음표에는 넣을 수 없음): {pron!r}')
        if start < 0 or length < 0.03:
            raise ScoreError(f'{i + 1}번째 음표 시간이 올바르지 않습니다')
        vib = n.get('vib')
        if vib is not None:
            if not isinstance(vib, dict):
                raise ScoreError(f'{i + 1}번째 음표 비브라토 형식 오류')
            for key, (lo, hi) in (('depth', (0, 2)), ('rate', (3, 10)), ('start', (0, 0.95))):
                if key in vib and not (isinstance(vib[key], (int, float)) and lo <= vib[key] <= hi):
                    raise ScoreError(f'{i + 1}번째 음표 비브라토 {key} 값은 {lo}~{hi} 이어야 합니다')
        said = str(n.get('said') or '').strip()
        if said and (lyric == SLUR or not is_hangul_syllable(said)):
            raise ScoreError(f'{i + 1}번째 음표 계산된 발음 값이 올바르지 않습니다: {said!r}')
        out.append({'start': start, 'end': start + length, 'pitch': pitch, 'lyric': lyric,
                    'pron': pron or None, 'ws': bool(n.get('ws')), 'idx': i, 'said': said or None})
    out.sort(key=lambda x: x['start'])
    for a, b in zip(out, out[1:]):
        if b['start'] < a['end'] - 1e-6:
            raise ScoreError(f'음표가 겹칩니다 ({a["start"]:.2f}초 부근). 한 번에 한 음만 가능합니다')
    if out[0]['lyric'] == SLUR:
        raise ScoreError('첫 음표 가사는 "-"일 수 없습니다')
    for a, b in zip(out, out[1:]):
        if b['lyric'] == SLUR and b['start'] - a['end'] > 1e-6:
            raise ScoreError(f'"-" 음표는 앞 음표에 붙어 있어야 합니다 ({b["start"]:.2f}초)')
    if out[-1]['end'] > MAX_SECONDS:
        raise ScoreError(f'악보 길이는 {MAX_SECONDS}초 이하여야 합니다')
    try:
        clean_curves(score)
    except ValueError as exc:
        raise ScoreError(str(exc)) from exc
    return out


def _split_segments(notes):
    segs, cur = [], [notes[0]]
    for prev, n in zip(notes, notes[1:]):
        if n['start'] - prev['end'] >= SPLIT_REST_SEC:
            segs.append(cur)
            cur = []
        cur.append(n)
    segs.append(cur)
    return segs


def _build_words(seg, offset):
    """구간의 단어 목록. 단어 = 한 음절(+슬러 음표들) 또는 쉼(SP)."""
    words = []
    t = offset
    for n in seg:
        gap = n['start'] - t
        if gap >= 0.02 or (gap > 1e-6 and not words):
            words.append({'rest': True, 'notes': [('rest', gap)], 'syll': None})
        elif gap > 1e-6:
            # 아주 짧은 틈은 앞 음표를 늘려서 메움 (시간 합계 유지)
            last = words[-1]['notes'][-1]
            words[-1]['notes'][-1] = (last[0], last[1] + gap) + tuple(last[2:])
        if n['lyric'] == SLUR:
            words[-1]['notes'].append((n['pitch'], n['end'] - n['start'], 1))
        else:
            words.append({'rest': False, 'notes': [(n['pitch'], n['end'] - n['start'], 0)],
                          'syll': n['lyric'], 'orig': n['lyric'], 'pron': n.get('pron'), 'ws': n.get('ws'),
                          'idx': n.get('idx'), 'said': n.get('said')})
        t = n['end']
    words.append({'rest': True, 'notes': [('rest', TAIL_SEC)], 'syll': None})
    return words


def apply_pronunciation(words, morph=False):
    """쉼(SP) 사이에 이어진 음절들에 음운 변동 적용 (words의 'syll'을 소리 나는 대로 바꿈).
    morph=True: 형태소 분석 규칙도 적용 (korean_morph, 분석기가 없으면 일반 규칙만).
    엔진이 미리 계산한 발음('said')이 구간 전체에 있으면 그것을 씀."""
    run = []
    for w in words + [{'rest': True}]:
        if w['rest']:
            if run:
                if all(x.get('said') for x in run):
                    said = [x['said'] for x in run]
                else:
                    sylls = [x['syll'] for x in run]
                    ws = [bool(x.get('ws')) for x in run]
                    hints = korean_morph.analyze(sylls, ws) if morph else None
                    said = pronounce(sylls, ws, [x.get('pron') for x in run], hints)
                for word, s in zip(run, said):
                    word['syll'] = s
            run = []
        else:
            run.append(w)
    return words


def build_phrase_words(seg, rules=True, allow_negative=False, morph=False):
    """allow_negative=True: 첫 음표가 0초 근처여도 앞 쉼(LEAD_SEC)을 0초 이전까지 둠 (ONNX 렌더용, 앞부분은 잘라냄)."""
    first = seg[0]['start']
    offset = first - LEAD_SEC if allow_negative else max(0.0, first - LEAD_SEC)
    words = _build_words(seg, offset)
    if rules:
        apply_pronunciation(words, morph)
    else:
        for w in words:                 # 음운 변동을 꺼도 직접 지정한 발음은 사용
            if not w['rest'] and w.get('pron'):
                w['syll'] = w['pron']
    return offset, words


def _segment_to_ds(seg, rules=True, morph=False):
    offset, words = build_phrase_words(seg, rules, morph=morph)

    # 각 단어의 음소: 자기 모음(+받침) + 다음 음절의 초성 (DiffSinger ph_num 규칙: 단어는 모음에서 시작)
    heads, tails = [], []
    for w in words:
        if w['rest']:
            heads.append([])
            tails.append(['SP'])
        else:
            h, tl = syllable_to_phonemes(w['syll'])
            heads.append(h)
            tails.append(tl)
    groups = []
    for i, w in enumerate(words):
        own = list(tails[i])
        if i == 0 and heads[0]:
            own = heads[0] + own   # 앞 단어가 없으면 초성을 자기 단어에 포함
        nxt = heads[i + 1] if i + 1 < len(words) else []
        groups.append((own, nxt))

    ph_seq, ph_dur, ph_num = [], [], []
    note_seq, note_dur, note_slur = [], [], []
    text = []
    for i, (w, (own, nxt)) in enumerate(zip(words, groups)):
        total = sum(n[1] for n in w['notes'])
        durs = {}
        # 다음 음절 초성: 단어 끝에서 짧게
        cons = [min(0.07, total * 0.25) for _ in nxt]
        own_d = []
        lead_cons = 1 if (i == 0 and heads[0]) else 0
        for j, ph in enumerate(own):
            if j < lead_cons:
                own_d.append(min(0.05, total * 0.2))
            elif ph in ('K', 'N', 'T', 'L', 'M', 'P', 'NG') and j == len(own) - 1:
                own_d.append(min(0.08, total * 0.3))
            else:
                own_d.append(None)  # 모음/SP: 나머지
        fixed = sum(d for d in own_d if d is not None) + sum(cons)
        rest = max(total - fixed, 0.01)
        own_d = [rest if d is None else d for d in own_d]
        seq = own + nxt
        dur = own_d + cons
        # 합계를 음표 길이와 정확히 맞춤
        dur[-1] += total - sum(dur)
        ph_seq += seq
        ph_dur += dur
        ph_num.append(len(seq))
        for n in w['notes']:
            if n[0] == 'rest':
                note_seq.append('rest')
                note_dur.append(n[1])
                note_slur.append(0)
            else:
                note_seq.append(midi_to_name(n[0]))
                note_dur.append(n[1])
                note_slur.append(n[2])
        text.append('SP' if w['rest'] else w['syll'])

    # F0 곡선: 음표 음높이 그대로, 쉼 구간은 가까운 음 높이로 채움
    total_len = sum(note_dur)
    frames = max(1, int(round(total_len / F0_TIMESTEP)))
    name_to_midi = {midi_to_name(m): m for m in range(0, 128)}
    per_frame = [None] * frames
    t = 0.0
    for name, d in zip(note_seq, note_dur):
        a = int(round(t / F0_TIMESTEP))
        b = min(frames, int(round((t + d) / F0_TIMESTEP)))
        if name != 'rest':
            for k in range(a, b):
                per_frame[k] = name_to_midi[name]
        t += d
    # 쉼 프레임은 앞(없으면 뒤) 음 높이로 채움
    last = next(p for p in per_frame if p is not None)
    for k in range(frames):
        if per_frame[k] is None:
            per_frame[k] = last
        else:
            last = per_frame[k]
    f0 = [midi_to_hz(m) for m in per_frame]

    fmt = lambda xs: ' '.join(f'{x:.6f}'.rstrip('0').rstrip('.') if isinstance(x, float) else str(x) for x in xs)
    return {
        'offset': round(offset, 6),
        'text': ' '.join(text),
        'ph_seq': ' '.join(ph_seq),
        'ph_dur': fmt(ph_dur),
        'ph_num': ' '.join(map(str, ph_num)),
        'note_seq': ' '.join(note_seq),
        'note_dur': fmt(note_dur),
        'note_slur': ' '.join(map(str, note_slur)),
        'f0_seq': ' '.join(f'{x:.1f}' for x in f0),
        'f0_timestep': str(F0_TIMESTEP),
    }


def score_to_ds(score):
    notes = validate_score(score)
    rules = bool(score.get('korean_rules', True))
    morph = bool(score.get('korean_morph', True))
    ds = [_segment_to_ds(seg, rules, morph) for seg in _split_segments(notes)]
    return apply_pitch_curves(ds, score)


def pronunciations(score):
    """음표 번호 -> 실제로 부를 발음 (렌더와 같은 계산). '-' 음표는 None."""
    notes = validate_score(score)
    rules = bool(score.get('korean_rules', True))
    morph = bool(score.get('korean_morph', True))
    out = [None] * len(score['notes'])
    for seg in _split_segments(notes):
        _, words = build_phrase_words(seg, rules, morph=morph)
        for w in words:
            if not w['rest'] and w.get('idx') is not None:
                out[w['idx']] = w['syll']
    return out


def resolve_pronunciation(score):
    """엔진 안에서 발음을 미리 계산해 음표마다 'said'로 넣은 악보 사본.
    형태소 분석기가 없는 외부 python(ONNX 렌더러)도 같은 발음으로 부르게 하기 위함."""
    out = copy.deepcopy(score)
    if not bool(score.get('korean_rules', True)):
        return out
    for i, said in enumerate(pronunciations(score)):
        if said:
            out['notes'][i]['said'] = said
    return out


VARIANCE_NAMES = ('energy', 'breathiness', 'voicing', 'tension')


def apply_variance_curves(ds, score):
    """variance 모델이 예측해 .ds 에 넣은 energy·breathiness·voicing·tension 값에 사용자 곡선을 더함."""
    sc = ScoreCurves(score)
    names = [n for n in VARIANCE_NAMES if sc.has(n)]
    if not names:
        return ds, []
    import numpy as np
    applied = set()
    for seg in ds:
        for name in names:
            if not seg.get(name):
                continue
            vals = np.array([float(x) for x in str(seg[name]).split()], np.float32)
            step = float(seg.get(f'{name}_timestep', F0_TIMESTEP))
            times = float(seg['offset']) + np.arange(len(vals)) * step
            seg[name] = ' '.join(f'{v:.4f}' for v in sc.apply_variance(name, vals, times))
            applied.add(name)
    return ds, sorted(applied)


def apply_pitch_curves(ds, score):
    """.ds 구간들의 f0_seq 에 음높이 편차 곡선·비브라토를 더함 (제자리 수정 후 반환)."""
    sc = ScoreCurves(score)
    if not sc.has('pitch') and not sc.vibratos:
        return ds
    import numpy as np
    for seg in ds:
        f0 = np.array([float(x) for x in seg['f0_seq'].split()])
        step = float(seg.get('f0_timestep', F0_TIMESTEP))
        times = float(seg['offset']) + np.arange(len(f0)) * step
        f0 = f0 * 2 ** (sc.pitch_offset(times) / 12.0)
        seg['f0_seq'] = ' '.join(f'{x:.1f}' for x in f0)
    return ds


def apply_gender_velocity(ds, score, hparams):
    """DiffSinger 체크포인트용: gender·velocity 곡선을 .ds 구간의 gender/velocity 시퀀스로 넣음.
    hparams: acoustic 모델의 config.yaml. 값의 뜻은 ONNX 입력과 같음 (curves.gender_to_model 참고).
    반환: (ds, 적용한 곡선, 모델이 받지 않아 못 쓴 곡선)"""
    from curves import gender_to_model, velocity_to_model
    sc = ScoreCurves(score)
    wanted = [n for n in ('gender', 'velocity') if sc.has(n)]
    if not wanted:
        return ds, [], []
    import numpy as np
    applied, unused = [], []
    rng = None
    if 'gender' in wanted:
        aug = (hparams or {}).get('augmentation_args') or {}
        rng = (aug.get('random_pitch_shifting') or {}).get('range') if isinstance(aug, dict) else None
        if not (hparams or {}).get('use_key_shift_embed') or not (isinstance(rng, (list, tuple)) and len(rng) == 2):
            unused.append('gender')
    if 'velocity' in wanted and not (hparams or {}).get('use_speed_embed'):
        unused.append('velocity')
    for seg in ds:
        step = float(seg.get('f0_timestep', F0_TIMESTEP))
        n = len(str(seg.get('f0_seq', '')).split())
        if n == 0:
            continue
        times = float(seg['offset']) + np.arange(n) * step
        if 'gender' in wanted and 'gender' not in unused:
            seg['gender'] = ' '.join(f'{v:.4f}' for v in gender_to_model(sc.values('gender', times), rng))
            seg['gender_timestep'] = str(step)
        if 'velocity' in wanted and 'velocity' not in unused:
            seg['velocity'] = ' '.join(f'{v:.4f}' for v in velocity_to_model(sc.values('velocity', times)))
            seg['velocity_timestep'] = str(step)
    applied = [n for n in wanted if n not in unused]
    return ds, applied, unused


# ---------------- MIDI ----------------

def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def score_to_midi_bytes(score, tpq=480):
    """표준 MIDI 파일(형식 0). 가사는 Lyric 메타 이벤트(UTF-8), 템포 변화는 템포 메타 이벤트로 넣습니다."""
    validate_score(score)
    tm = tempo_map(score)
    events = []  # (tick, order, bytes)
    for beat, bpm in zip(tm.beats, tm.bpms):
        us = int(round(60_000_000 / float(bpm)))
        events.append((int(round(float(beat) * tpq)), -1, b'\xff\x51\x03' + us.to_bytes(3, 'big')))
    for n in score['notes']:
        on = int(round(float(n['start']) * tpq))
        off = int(round((float(n['start']) + float(n['length'])) * tpq))
        lyric = str(n.get('lyric', '')).strip().encode('utf-8')
        events.append((on, 1, b'\xff\x05' + _vlq(len(lyric)) + lyric))
        events.append((on, 2, bytes([0x90, n['pitch'], 100])))
        events.append((off, 0, bytes([0x80, n['pitch'], 0])))
    events.sort(key=lambda e: (e[0], e[1]))
    track = bytearray()
    last = 0
    for tick, _, data in events:
        track += _vlq(tick - last) + data
        last = tick
    track += b'\x00\xff\x2f\x00'
    header = b'MThd' + struct.pack('>IHHH', 6, 0, 1, tpq)
    return header + b'MTrk' + struct.pack('>I', len(track)) + bytes(track)
