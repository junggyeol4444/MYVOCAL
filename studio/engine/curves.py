"""악보 곡선: 음높이 편차, 비브라토, 숨소리·에너지·유성음·긴장·표현력.

악보 JSON 확장:
  "curves": {"pitch": [[박, 반음], ...], "breathiness": [[박, 값], ...], ...}
  음표: "vib": {"depth": 반음(0~2), "rate": Hz(3~10), "start": 음표 길이 중 시작 비율(0~0.95)}

곡선 점은 그린 구간에만 촘촘히 있고, 점 사이가 GAP_BEATS 보다 멀면 그 사이는 기본값으로 봅니다.
variance 곡선 값(-100~100)을 예측값에 더하는 방식은 OpenUtau(DiffSingerUtils.ApplyVarianceDelta)와 같습니다:
  energy/breathiness/voicing: 예측 + 값*12/100 (-96~0 으로 제한), tension: 예측 + 값/20 (-10~10)
gender(-100~100, 0)·velocity(0~200, 100)는 OpenUtau(DiffSingerRenderer)와 같은 정의:
  gender 100 = 포먼트 12반음, 양수 = 아래로 / velocity 100 = 원래 속도, 100 늘 때마다 2배
박 <-> 초 변환은 악보의 템포 맵(tempo.py)을 따릅니다.
"""
import math

import numpy as np

from tempo import TempoMap

GAP_BEATS = 0.25
CURVES = {
    # 이름: (최소, 최대, 기본값)
    'pitch': (-12.0, 12.0, 0.0),          # 반음 (곡선 칸은 ±2, 피아노롤 직접 그리기는 ±12)
    'energy': (-100.0, 100.0, 0.0),
    'breathiness': (-100.0, 100.0, 0.0),
    'voicing': (-100.0, 100.0, 0.0),
    'tension': (-100.0, 100.0, 0.0),
    'expr': (0.0, 100.0, 100.0),          # 음높이 예측 모델의 표현력 (100 = 기본)
    'gender': (-100.0, 100.0, 0.0),       # 포먼트 (key shift embed 가 있는 모델)
    'velocity': (0.0, 200.0, 100.0),      # 속도 (speed embed 가 있는 모델)
}
MAX_POINTS = 50000


def clean_curves(score):
    """검증·정리된 곡선 {이름: (박 배열, 값 배열)}."""
    out = {}
    raw = score.get('curves') or {}
    if not isinstance(raw, dict):
        raise ValueError('곡선 형식이 올바르지 않습니다')
    for name, pts in raw.items():
        if name not in CURVES:
            continue
        lo, hi, _ = CURVES[name]
        if not isinstance(pts, list) or len(pts) > MAX_POINTS:
            raise ValueError(f'{name} 곡선 형식이 올바르지 않습니다')
        clean = []
        for p in pts:
            if not (isinstance(p, (list, tuple)) and len(p) == 2):
                raise ValueError(f'{name} 곡선 점 형식 오류')
            if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in p):
                raise ValueError(f'{name} 곡선 값이 숫자가 아닙니다')
            b, v = float(p[0]), float(p[1])
            if not (math.isfinite(b) and math.isfinite(v)) or b < 0:
                raise ValueError(f'{name} 곡선 값 오류')
            clean.append((b, min(hi, max(lo, v))))
        if clean:
            clean.sort()
            out[name] = (np.array([c[0] for c in clean]), np.array([c[1] for c in clean]))
    return out


def sample(curve, beats, default):
    """곡선을 주어진 박 위치들에서 읽음. 점 사이가 멀거나 범위 밖이면 기본값."""
    beats = np.asarray(beats, np.float64)
    if curve is None:
        return np.full(beats.shape, default, np.float64)
    xs, ys = curve
    out = np.full(beats.shape, default, np.float64)
    idx = np.searchsorted(xs, beats)
    for i, (b, k) in enumerate(zip(beats, idx)):
        if k < len(xs) and abs(xs[k] - b) < 1e-9:
            out[i] = ys[k]
        elif 0 < k < len(xs) and xs[k] - xs[k - 1] <= GAP_BEATS:
            t = (b - xs[k - 1]) / (xs[k] - xs[k - 1])
            out[i] = ys[k - 1] + t * (ys[k] - ys[k - 1])
    return out


class ScoreCurves:
    """초 단위 시간으로 곡선을 읽는 도우미 (렌더러에서 사용)."""

    def __init__(self, score):
        self.tempo = TempoMap(score)
        self.bpm = self.tempo.bpm
        self.curves = clean_curves(score)
        self.vibratos = []
        for n in score.get('notes') or []:
            vib = n.get('vib') if isinstance(n, dict) else None
            if not isinstance(vib, dict):
                continue
            depth = float(vib.get('depth', 0) or 0)
            if depth <= 0:
                continue
            start = self.tempo.to_sec(float(n['start']))
            length = self.tempo.to_sec(float(n['start']) + float(n['length'])) - start
            frac = min(0.95, max(0.0, float(vib.get('start', 0.3))))
            rate = min(10.0, max(3.0, float(vib.get('rate', 5.5))))
            self.vibratos.append((start + length * frac, start + length, min(2.0, depth), rate))

    def has(self, name):
        return name in self.curves

    def values(self, name, seconds):
        lo, hi, default = CURVES[name]
        beats = self.tempo.to_beat(np.asarray(seconds, np.float64))
        return sample(self.curves.get(name), beats, default)

    def pitch_offset(self, seconds):
        """반음 단위 편차 = 음높이 곡선 + 비브라토."""
        t = np.asarray(seconds, np.float64)
        off = self.values('pitch', t) if self.has('pitch') else np.zeros(t.shape)
        for a, b, depth, rate in self.vibratos:
            m = (t >= a) & (t < b)
            if not m.any():
                continue
            tt = t[m] - a
            fade_in = np.clip(tt / 0.15, 0, 1)
            fade_out = np.clip((b - t[m]) / 0.08, 0, 1)
            off[m] += depth * np.sin(2 * np.pi * rate * tt) * fade_in * fade_out
        return off

    def apply_variance(self, name, predicted, seconds):
        """OpenUtau ApplyVarianceDelta 와 같은 방식으로 사용자 곡선을 예측값에 더함."""
        if not self.has(name):
            return predicted
        user = self.values(name, seconds)
        if name == 'tension':
            return np.clip(predicted + user / 20.0, -10, 10).astype(np.float32)
        return np.clip(predicted + user * 12.0 / 100.0, -96, 0).astype(np.float32)


def gender_to_model(values, shift_range):
    """GENC 곡선 값 -> ONNX acoustic 'gender' 입력 (OpenUtau DiffSingerRenderer 와 같은 식).
    shift_range: 모델 학습 때의 augmentation_args.random_pitch_shifting.range [최저, 최고] (반음)."""
    lo, hi = float(shift_range[0]), float(shift_range[1])
    pos = 0.0 if hi == 0 else 12.0 / hi / 100.0
    neg = 0.0 if lo == 0 else -12.0 / lo / 100.0
    v = np.asarray(values, np.float64)
    return np.where(v < 0, -v * pos, -v * neg)


def velocity_to_model(values):
    """VELC 곡선 값 -> 'velocity' 입력: 2^((값-100)/100)."""
    return 2.0 ** ((np.asarray(values, np.float64) - 100.0) / 100.0)
