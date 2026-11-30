"""보컬 처리(EQ·압축·리버브)와 마스터링(음량 맞춤·리미터).

- 보컬 EQ: 80Hz 아래 저역 정리(하이패스), "선명하게"는 3kHz 부근 +3dB
- 압축: RMS 기반 컴프레서 (약: -20dB 기준 3:1, 강: -24dB 기준 5:1), 압축 후 음량 보정
- 리버브: 감쇠하는 잡음으로 만든 잔향(약 1.6초)을 컨볼루션, 양만큼 섞음
- 음량 맞춤: ITU-R BS.1770 통합 음량(LUFS, pyloudnorm)을 목표값으로 맞춘 뒤 리미터
- 트루 피크: 4배 오버샘플링으로 샘플 사이 피크까지 추정 (BS.1770 부록 방식과 같은 4배 업샘플링,
  필터는 scipy resample_poly 기본 창 함수라 표준 필터 계수와 똑같지는 않음). 리미터는 트루 피크가 ceiling 아래가 될 때까지 다시 맞춤
"""
import numpy as np
from scipy.signal import butter, fftconvolve, lfilter, sosfilt

DEFAULT_VOCAL = {'eq': 'basic', 'comp': 'light', 'reverb': 0.2}
DEFAULT_MASTER = {'lufs': -14.0, 'ceiling_db': -1.0}


def _db(x):
    return 10 ** (x / 20)


def highpass(x, sr, hz=80.0):
    sos = butter(2, hz, btype='highpass', fs=sr, output='sos')
    return sosfilt(sos, x, axis=0)


def peaking(x, sr, hz, gain_db, q=1.0):
    """RBJ 피킹 EQ."""
    a = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * hz / sr
    alpha = np.sin(w0) / (2 * q)
    b = np.array([1 + alpha * a, -2 * np.cos(w0), 1 - alpha * a])
    den = np.array([1 + alpha / a, -2 * np.cos(w0), 1 - alpha / a])
    return lfilter(b / den[0], den / den[0], x, axis=0)


BLOCK_SEC = 0.001   # 게인 계산 단위 1ms (긴 곡도 빠르게)


def _smooth(target, attack_coef, release_coef):
    """블록 단위 1극 평활: 내려갈 땐 attack, 올라올 땐 release."""
    out = np.empty_like(target)
    g = target[0] if len(target) else 0.0
    for i, t in enumerate(target):
        coef = attack_coef if t < g else release_coef
        g = coef * g + (1 - coef) * t
        out[i] = g
    return out


def _to_samples(block_values, n, block):
    centers = (np.arange(len(block_values)) + 0.5) * block
    return np.interp(np.arange(n), centers, block_values)


def compress(x, sr, threshold_db=-20.0, ratio=3.0, attack=0.01, release=0.12):
    """RMS 검출 컴프레서 (스테레오는 함께 묶어서)."""
    mono2 = np.mean(x ** 2, axis=1) if x.ndim > 1 else x ** 2
    block = max(1, int(sr * BLOCK_SEC))
    nb = int(np.ceil(len(mono2) / block))
    pad = np.pad(mono2, (0, nb * block - len(mono2)))
    rms_blocks = np.sqrt(pad.reshape(nb, block).mean(axis=1))
    win = 10                                              # 10ms RMS 창
    rms = np.sqrt(np.convolve(rms_blocks ** 2, np.ones(win) / win, mode='same') + 1e-12)
    lvl_db = 20 * np.log10(rms + 1e-12)
    target = -np.maximum(lvl_db - threshold_db, 0) * (1 - 1 / ratio)
    bs = block / sr
    gain_db = _smooth(target, np.exp(-bs / attack), np.exp(-bs / release))
    gain = _db(_to_samples(gain_db, len(mono2), block))
    out = x * (gain[:, None] if x.ndim > 1 else gain)
    before = np.sqrt(np.mean(x ** 2)) + 1e-12
    after = np.sqrt(np.mean(out ** 2)) + 1e-12
    return out * min(before / after, _db(12))


def reverb_ir(sr, seconds=1.6, predelay=0.02, seed=7):
    rng = np.random.default_rng(seed)
    n = int(sr * seconds)
    t = np.arange(n) / sr
    decay = np.exp(-6.9 * t / seconds)                    # 약 -60dB 감쇠
    ir = rng.standard_normal((n, 2)) * decay[:, None]
    sos = butter(2, 6000, btype='lowpass', fs=sr, output='sos')
    ir = sosfilt(sos, ir, axis=0)
    ir = np.concatenate([np.zeros((int(sr * predelay), 2)), ir])
    return ir / np.sqrt(np.sum(ir ** 2, axis=0, keepdims=True))


def reverb(x, sr, amount):
    if amount <= 0:
        return x
    stereo = x if x.ndim > 1 and x.shape[1] == 2 else np.repeat(x.reshape(len(x), -1)[:, :1], 2, axis=1)
    ir = reverb_ir(sr)
    wet = np.stack([fftconvolve(stereo[:, c], ir[:, c])[:len(stereo)] for c in range(2)], axis=1)
    wet *= np.sqrt(np.mean(stereo ** 2) + 1e-12) / (np.sqrt(np.mean(wet ** 2)) + 1e-12)
    mix = min(1.0, max(0.0, amount))
    return stereo * (1 - 0.3 * mix) + wet * 0.6 * mix


def vocal_chain(x, sr, opts=None):
    """보컬 한 트랙 처리. opts: {'eq': 'off'|'basic'|'bright', 'comp': 'off'|'light'|'strong', 'reverb': 0~1}"""
    o = {**DEFAULT_VOCAL, **(opts or {})}
    y = np.asarray(x, np.float64)
    if o['eq'] in ('basic', 'bright'):
        y = highpass(y, sr, 80.0)
    if o['eq'] == 'bright':
        y = peaking(y, sr, 3000.0, 3.0, 1.0)
    if o['comp'] == 'light':
        y = compress(y, sr, -20.0, 3.0)
    elif o['comp'] == 'strong':
        y = compress(y, sr, -24.0, 5.0)
    y = reverb(y, sr, float(o.get('reverb') or 0))
    return y.astype(np.float32)


def loudness(x, sr):
    import pyloudnorm as pyln
    data = x if x.ndim > 1 else x[:, None]
    if len(data) < int(sr * 0.4):
        return float('-inf')
    return float(pyln.Meter(sr).integrated_loudness(data))


def limit(x, sr, ceiling_db=-1.0, lookahead=0.005, release=0.08):
    """피크 리미터: 앞을 미리 보고 게인을 내려 ceiling(샘플 피크)을 넘지 않게 함."""
    ceiling = _db(ceiling_db)
    peak = np.max(np.abs(x), axis=1) if x.ndim > 1 else np.abs(x)
    block = max(1, int(sr * BLOCK_SEC))
    nb = int(np.ceil(len(peak) / block))
    blocks = np.pad(peak, (0, nb * block - len(peak))).reshape(nb, block).max(axis=1)
    need = np.minimum(1.0, ceiling / np.maximum(blocks, 1e-12))
    la = max(1, int(round(lookahead / BLOCK_SEC)))
    padded = np.concatenate([need, np.ones(la)])
    from numpy.lib.stride_tricks import sliding_window_view
    ahead = sliding_window_view(padded, la + 1).min(axis=1)[:nb]
    gain_blocks = _smooth(ahead, 0.0, np.exp(-BLOCK_SEC / release))   # 내릴 때는 즉시
    gain = np.minimum(_to_samples(gain_blocks, len(peak), block), np.repeat(need, block)[:len(peak)])
    out = x * (gain[:, None] if x.ndim > 1 else gain)
    return np.clip(out, -ceiling, ceiling)


# ITU-R BS.1770-5 Annex 2 의 4배 오버샘플링 보간 필터 (48차, 4 위상 × 12 탭, 48 kHz 입력 기준으로 정의됨)
TRUE_PEAK_PHASES = np.array([
    [0.0017089843750, 0.0109863281250, -0.0196533203125, 0.0332031250000, -0.0594482421875, 0.1373291015625,
     0.9721679687500, -0.1022949218750, 0.0476074218750, -0.0266113281250, 0.0148925781250, -0.0083007812500],
    [-0.0291748046875, 0.0292968750000, -0.0517578125000, 0.0891113281250, -0.1665039062500, 0.4650878906250,
     0.7797851562500, -0.2003173828125, 0.1015625000000, -0.0582275390625, 0.0330810546875, -0.0189208984375],
    [-0.0189208984375, 0.0330810546875, -0.0582275390625, 0.1015625000000, -0.2003173828125, 0.7797851562500,
     0.4650878906250, -0.1665039062500, 0.0891113281250, -0.0517578125000, 0.0292968750000, -0.0291748046875],
    [-0.0083007812500, 0.0148925781250, -0.0266113281250, 0.0476074218750, -0.1022949218750, 0.9721679687500,
     0.1373291015625, -0.0594482421875, 0.0332031250000, -0.0196533203125, 0.0109863281250, 0.0017089843750],
])


def true_peak_db(x, sr=None):
    """트루 피크 (dBTP): BS.1770 Annex 2 의 4배 오버샘플링 필터 출력의 절댓값 최대.
    표준은 48 kHz 입력 기준이며, 다른 샘플레이트에도 같은 계수를 씁니다 (부동소수점이라 -12.04 dB 감쇠 단계는 생략)."""
    from scipy.signal import lfilter
    data = np.asarray(x, np.float64)
    data = data if data.ndim > 1 else data[:, None]
    if len(data) == 0:
        return float('-inf')
    padded = np.concatenate([data, np.zeros((TRUE_PEAK_PHASES.shape[1], data.shape[1]))])
    peak = max(float(np.max(np.abs(lfilter(h, [1.0], padded, axis=0)))) for h in TRUE_PEAK_PHASES)
    return float(20 * np.log10(peak + 1e-12))


def limit_true_peak(x, sr, ceiling_db=-1.0, tries=4):
    """샘플 피크 리미터를 쓰고, 트루 피크가 넘으면 넘은 만큼 ceiling을 낮춰 다시."""
    target = ceiling_db
    y = limit(x, sr, target)
    for _ in range(tries):
        tp = true_peak_db(y, sr)
        if tp <= ceiling_db + 1e-3:
            break
        target -= (tp - ceiling_db) + 0.05
        y = limit(x, sr, target)
    if true_peak_db(y, sr) > ceiling_db + 1e-3:       # 마지막 안전장치: 전체를 낮춤
        y = y * _db(ceiling_db - true_peak_db(y, sr) - 0.05)
    return y


def master(x, sr, opts=None):
    """opts: {'lufs': 목표 LUFS 또는 None(맞추지 않음), 'ceiling_db': -1.0} -> (결과, 정보)"""
    o = {**DEFAULT_MASTER, **(opts or {})}
    y = np.asarray(x, np.float64)
    info = {'lufs_before': loudness(y, sr)}
    if o.get('lufs') is not None and np.isfinite(info['lufs_before']):
        y = y * _db(float(o['lufs']) - info['lufs_before'])
    y = limit_true_peak(y, sr, float(o.get('ceiling_db', -1.0)))
    info['lufs_after'] = loudness(y, sr)
    info['peak_db'] = float(20 * np.log10(np.max(np.abs(y)) + 1e-12))
    info['true_peak_db'] = true_peak_db(y, sr)
    return y.astype(np.float32), info
