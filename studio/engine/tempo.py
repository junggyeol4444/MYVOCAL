"""템포 맵: 박(beat) <-> 초 변환.

악보 JSON:
  "bpm": 처음(0박) 템포
  "tempos": [[박, bpm], ...]  — 0박보다 뒤에서 바뀌는 템포 (선택, 없으면 템포 하나)
"""
import math

import numpy as np

MIN_BPM, MAX_BPM = 20.0, 300.0
MAX_CHANGES = 1000


class TempoError(ValueError):
    pass


def _num(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise TempoError(f'{what} 값이 숫자가 아닙니다')
    return float(v)


def parse_tempos(score):
    """[(박, bpm)] — 첫 항목은 항상 (0, bpm). 검증 실패 시 TempoError."""
    bpm = _num(score.get('bpm', 120), 'BPM')
    if not MIN_BPM <= bpm <= MAX_BPM:
        raise TempoError('BPM은 20~300 사이여야 합니다')
    raw = score.get('tempos') or []
    if not isinstance(raw, list) or len(raw) > MAX_CHANGES:
        raise TempoError(f'템포 변화는 {MAX_CHANGES}개 이하의 [박, BPM] 목록이어야 합니다')
    out = [(0.0, bpm)]
    for i, t in enumerate(raw):
        if not (isinstance(t, (list, tuple)) and len(t) == 2):
            raise TempoError(f'{i + 1}번째 템포 변화 형식 오류 ([박, BPM])')
        beat = _num(t[0], f'{i + 1}번째 템포 변화 위치')
        v = _num(t[1], f'{i + 1}번째 템포 변화 BPM')
        if beat <= 0:
            raise TempoError(f'{i + 1}번째 템포 변화 위치는 0박보다 커야 합니다 (처음 템포는 BPM 칸)')
        if not MIN_BPM <= v <= MAX_BPM:
            raise TempoError(f'{i + 1}번째 템포 변화 BPM은 20~300 사이여야 합니다')
        out.append((beat, v))
    out.sort(key=lambda x: x[0])
    for a, b in zip(out, out[1:]):
        if abs(a[0] - b[0]) < 1e-9:
            raise TempoError(f'{b[0]:g}박에 템포 변화가 두 개 있습니다')
    return out


class TempoMap:
    def __init__(self, score):
        pts = parse_tempos(score)
        self.beats = np.array([p[0] for p in pts], np.float64)
        self.bpms = np.array([p[1] for p in pts], np.float64)
        spb = 60.0 / self.bpms
        self.secs = np.concatenate([[0.0], np.cumsum(np.diff(self.beats) * spb[:-1])])

    @property
    def bpm(self):
        return float(self.bpms[0])

    @property
    def changes(self):
        return len(self.beats) - 1

    def to_sec(self, beat):
        b = np.asarray(beat, np.float64)
        i = np.clip(np.searchsorted(self.beats, b, side='right') - 1, 0, len(self.beats) - 1)
        out = self.secs[i] + (b - self.beats[i]) * 60.0 / self.bpms[i]
        return float(out) if np.ndim(out) == 0 else out

    def to_beat(self, sec):
        s = np.asarray(sec, np.float64)
        i = np.clip(np.searchsorted(self.secs, s, side='right') - 1, 0, len(self.secs) - 1)
        out = self.beats[i] + (s - self.secs[i]) * self.bpms[i] / 60.0
        return float(out) if np.ndim(out) == 0 else out

    def bpm_at(self, beat):
        i = int(np.clip(np.searchsorted(self.beats, float(beat), side='right') - 1, 0, len(self.beats) - 1))
        return float(self.bpms[i])
