"""오디오 유틸: 읽기/쓰기, 리샘플, 반주+보컬 믹스."""
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly


def read(path):
    data, sr = sf.read(str(path), dtype='float32', always_2d=True)
    if data.shape[0] == 0:
        raise ValueError(f'빈 오디오 파일입니다: {Path(path).name}')
    return data, sr


def resample(data, sr_from, sr_to):
    if sr_from == sr_to:
        return data
    g = gcd(sr_from, sr_to)
    return resample_poly(data, sr_to // g, sr_from // g, axis=0).astype(np.float32)


def match_channels(data, channels):
    if data.shape[1] == channels:
        return data
    if data.shape[1] == 1:
        return np.repeat(data, channels, axis=1)
    mono = data.mean(axis=1, keepdims=True)
    return np.repeat(mono, channels, axis=1) if channels > 1 else mono


def db_to_gain(db):
    return float(10 ** (db / 20))


def pan_stereo(data, pan):
    """등파워 좌우 배치 (pan: -1 왼쪽 ~ 1 오른쪽)."""
    pan = min(1.0, max(-1.0, float(pan)))
    st = match_channels(data, 2)
    ang = (pan + 1) * np.pi / 4
    return st * np.array([np.cos(ang), np.sin(ang)], np.float32) * np.sqrt(2)


def mix(tracks, out_path, sr=None, peak_db=-1.0, master=None):
    """tracks: [{'path', 'gain_db':0, 'offset_sec':0, 'pan':None, 'fx':None}] -> 하나의 WAV.

    fx: 보컬 처리 옵션 (mastering.vocal_chain), pan: 좌우 위치.
    master: 마스터링 옵션 (mastering.master) — 없으면 피크만 peak_db 아래로 맞춤.
    """
    import mastering
    if not tracks:
        raise ValueError('믹스할 트랙이 없습니다')
    loaded = [(read(t['path']), t) for t in tracks]
    target_sr = sr or loaded[0][0][1]
    channels = max(d.shape[1] for (d, _), _ in loaded)
    if any(t.get('pan') is not None for _, t in loaded):
        channels = 2
    parts, length = [], 0
    for (data, s), t in loaded:
        data = resample(data, s, target_sr)
        if t.get('fx'):
            data = mastering.vocal_chain(data, target_sr, t['fx'])
        data = pan_stereo(data, t['pan']) if t.get('pan') is not None else match_channels(data, channels)
        data = match_channels(data, channels) * db_to_gain(float(t.get('gain_db', 0)))
        off = int(round(float(t.get('offset_sec', 0)) * target_sr))
        if off < 0:
            data = data[-off:]
            off = 0
        parts.append((off, data))
        length = max(length, off + data.shape[0])
    out = np.zeros((length, channels), dtype=np.float32)
    for off, data in parts:
        out[off:off + data.shape[0]] += data
    info = {}
    if master:
        out, info = mastering.master(out, target_sr, master)
    else:
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        limit = db_to_gain(peak_db)
        if peak > limit:
            out *= limit / peak
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), out, target_sr, subtype='PCM_16')
    res = {'path': str(out_path), 'seconds': length / target_sr, 'sample_rate': target_sr, 'channels': channels}
    res.update({k: round(v, 2) for k, v in info.items() if np.isfinite(v)})
    return res


def write_wav_bytes(raw, out_path):
    """UI에서 받은 WAV 바이트를 검증 후 저장."""
    import io
    data, sr = sf.read(io.BytesIO(raw), dtype='float32', always_2d=True)
    if data.shape[0] < sr * 0.5:
        raise ValueError('녹음이 너무 짧습니다 (0.5초 미만)')
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), data, sr, subtype='PCM_16')
    return {'path': str(out_path), 'seconds': data.shape[0] / sr, 'sample_rate': sr}
