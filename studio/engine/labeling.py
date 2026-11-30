"""녹음 + 가사 -> DiffSinger 학습 데이터 (transcriptions.csv) 자동 라벨링.

Montreal Forced Aligner(MFA)의 `mfa train` 으로 이 앱의 한국어 음소 사전 그대로 정렬합니다.
(MFA 공식 한국어 모델은 MFA 고유 음소 체계라 DiffSinger 사전과 맞지 않으므로,
 사용자 녹음으로 직접 학습하면서 정렬 결과를 받는 방식 — 녹음이 적으면 정렬 품질이 떨어질 수 있음)

흐름:
1. 데이터셋 폴더의 WAV마다 같은 이름의 .lab/.txt 가사(한글)를 읽음
2. 음운 변동 적용 -> 음절을 띄어 쓴 .lab + 음절 사전 + 16kHz 모노 WAV 로 MFA 코퍼스 생성
3. mfa train ... --output_directory 로 TextGrid 정렬 결과 생성
4. TextGrid -> ph_seq/ph_dur/ph_num + 구간별 음높이 추정(note_seq/note_dur) -> transcriptions.csv
"""
import csv
import re
import shutil
from pathlib import Path

import numpy as np
import soundfile as sf

import audio
import korean_g2p as g2p
import korean_morph

SILENCE = {'', 'sil', 'sp', 'spn', '<eps>', 'SP', 'AP'}
LYRIC_EXT = ('.lab', '.txt')


class LabelError(ValueError):
    pass


def lyric_syllables(text, rules=True, morph=True):
    """가사 문자열 -> 음절 목록 (문장부호·줄바꿈에서 음운 변동 끊김).
    띄어쓰기는 단어 경계로, morph=True 면 형태소 분석 규칙도 적용 (분석기가 없으면 일반 규칙만)."""
    out = []
    for chunk in re.split(r'[^가-힣\s]+|\n', text):
        sylls, starts = [], []
        for word in chunk.split():
            for k, c in enumerate(word):
                if g2p.is_hangul_syllable(c):
                    starts.append(k == 0 and bool(sylls))
                    sylls.append(c)
        if not rules:
            out += sylls
            continue
        hints = korean_morph.analyze(sylls, starts) if morph else None
        out += g2p.pronounce(sylls, starts, hints=hints)
    return out


def find_items(dataset):
    dataset = Path(dataset)
    items, missing = [], []
    for wav in sorted(dataset.glob('*.wav')):
        lyric = next((wav.with_suffix(e) for e in LYRIC_EXT if wav.with_suffix(e).is_file()), None)
        if lyric is None:
            missing.append(wav.name)
            continue
        text = lyric.read_text(encoding='utf-8').strip()
        if text:
            items.append((wav, text))
        else:
            missing.append(wav.name)
    return items, missing


def prepare_corpus(dataset, corpus_dir, rules=True):
    items, missing = find_items(dataset)
    if not items:
        raise LabelError('가사(.lab 또는 .txt)가 있는 WAV가 없습니다')
    corpus_dir = Path(corpus_dir)
    if corpus_dir.exists():
        shutil.rmtree(corpus_dir)
    corpus_dir.mkdir(parents=True)
    used = set()
    for wav, text in items:
        sylls = lyric_syllables(text, rules)
        if not sylls:
            raise LabelError(f'{wav.name}: 가사에 한글 음절이 없습니다')
        used.update(sylls)
        data, sr = audio.read(wav)
        mono = audio.resample(data.mean(axis=1, keepdims=True), sr, 16000)
        sf.write(str(corpus_dir / wav.name), mono, 16000, subtype='PCM_16')
        (corpus_dir / (wav.stem + '.lab')).write_text(' '.join(sylls), encoding='utf-8')
    dict_path = corpus_dir.parent / 'mfa_dictionary.txt'
    lines = []
    for s in sorted(used):
        head, tail = g2p.syllable_to_phonemes(s)
        lines.append(s + '\t' + ' '.join(head + tail))
    dict_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return {'items': len(items), 'missing_lyrics': missing, 'dictionary': str(dict_path)}


def mfa_command(mfa, corpus, dictionary, model_out, aligned_dir, jobs=2):
    return [mfa, 'train', str(corpus), str(dictionary), str(model_out),
            '--output_directory', str(aligned_dir), '--clean', '--overwrite', '--single_speaker',
            '-j', str(jobs)]


# ---------------- TextGrid ----------------

def parse_textgrid(path):
    """long 형식 TextGrid -> {tier 이름: [(시작, 끝, 라벨)]}"""
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    if 'ooTextFile' not in text:
        raise LabelError(f'TextGrid 형식이 아닙니다: {path}')
    tiers = {}
    for block in re.split(r'\n\s*item\s*\[\d+\]:', text)[1:]:
        name = re.search(r'name\s*=\s*"(.*?)"', block)
        if not name:
            continue
        ivs = re.findall(r'xmin\s*=\s*([\d.eE+-]+)\s*\n\s*xmax\s*=\s*([\d.eE+-]+)\s*\n\s*text\s*=\s*"(.*?)"',
                         block, flags=re.S)
        tiers[name.group(1)] = [(float(a), float(b), t.strip()) for a, b, t in ivs]
    return tiers


def phones_from_tier(intervals, total=None):
    """MFA phones 층 -> (음소, 길이) 목록. 무음은 SP로 합치고 빈틈도 SP로 채움."""
    out, t = [], 0.0
    for a, b, label in intervals:
        if a > t + 1e-4:
            out.append(['SP', a - t])
        ph = 'SP' if label in SILENCE else label
        if out and ph == 'SP' and out[-1][0] == 'SP':
            out[-1][1] += b - a
        else:
            out.append([ph, b - a])
        t = b
    if total and total > t + 1e-4:
        if out and out[-1][0] == 'SP':
            out[-1][1] += total - t
        else:
            out.append(['SP', total - t])
    return [(p, d) for p, d in out if d > 0]


def ph_num(phonemes):
    """DiffSinger 규칙: 단어는 모음(또는 SP/AP)에서 시작, 앞 자음은 이전 단어에 붙임."""
    groups = []
    for ph in phonemes:
        if g2p.is_vowel(ph) or ph in ('SP', 'AP') or not groups:
            groups.append(1)
        else:
            groups[-1] += 1
    return groups


# ---------------- 음높이 추정 ----------------

def estimate_f0(y, sr, hop=256, fmin=60.0, fmax=1000.0, threshold=0.15):
    """YIN (de Cheveigné & Kawahara, 2002) 음높이 추정 -> (프레임별 Hz, 프레임 간격초).

    프레임 i 의 중심은 i*hop 샘플. 무음(직류 성분을 뺀 RMS가 파일 최대보다 40dB 이상 작음)·무성음은 0.
    1) 차이 함수 d(τ) 2) 누적 평균 정규화 d'(τ) 3) d' 가 threshold 아래로 처음 내려간 곳의 극소점
    4) 포물선 보간. 프레임마다 평균(직류)을 빼서, 녹음에 직류 치우침이 있어도 조용한 곳을 유성음으로 보지 않음.
    """
    y = np.asarray(y, np.float64)
    tau_min = max(2, int(sr / fmax))
    tau_max = int(np.ceil(sr / fmin))
    win = tau_max                          # 적분 창 길이: 가장 긴 주기 한 개
    need = win + tau_max + 1
    n = max(1, int(np.ceil(len(y) / hop)))
    pad_front = need // 2
    widths = (pad_front, max(0, n * hop + need - len(y) - pad_front))
    y = np.pad(y, widths, mode='edge') if len(y) else np.zeros(sum(widths))   # 끝값으로 채움 (0으로 채우면 직류가 있을 때 가짜 계단)
    nfft = 1 << int(np.ceil(np.log2(need + win)))
    taus = np.arange(tau_max + 1)
    frames = [y[i * hop:i * hop + need] for i in range(n)]
    frames = [f - f.mean() for f in frames]
    rms = np.array([np.sqrt(np.mean(f[:win] ** 2)) for f in frames])
    gate = max(1e-5, float(rms.max()) * 0.01)
    f0 = np.zeros(n)
    for i, x in enumerate(frames):
        if rms[i] < gate:
            continue
        corr = np.fft.irfft(np.fft.rfft(x, nfft) * np.conj(np.fft.rfft(x[:win], nfft)), nfft)[:tau_max + 1]
        e = np.concatenate([[0.0], np.cumsum(x ** 2)])
        d = e[win] + (e[taus + win] - e[taus]) - 2 * corr
        d[0] = 0.0
        d = np.maximum(d, 0.0)
        cs = np.cumsum(d[1:])
        cmnd = np.ones(tau_max + 1)
        cmnd[1:] = d[1:] * taus[1:] / np.where(cs > 1e-12, cs, 1e-12)
        below = np.nonzero(cmnd[tau_min:tau_max] < threshold)[0]
        if not len(below):
            continue
        tau = tau_min + int(below[0])
        while tau + 1 < tau_max and cmnd[tau + 1] < cmnd[tau]:
            tau += 1
        a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
        den = a - 2 * b + c
        shift = 0.5 * (a - c) / den if abs(den) > 1e-12 else 0.0
        f0[i] = sr / (tau + (shift if abs(shift) < 1 else 0.0))
    return f0, hop / sr


def note_for_span(f0, step, start, end):
    a, b = int(start / step), max(int(start / step) + 1, int(end / step))
    v = f0[a:b]
    v = v[v > 0]
    if len(v) < max(2, (b - a) // 4):
        return 'rest'
    midi = int(round(69 + 12 * np.log2(np.median(v) / 440.0)))
    names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    return f'{names[midi % 12]}{midi // 12 - 1}'


def build_label(wav_path, phones):
    data, sr = audio.read(wav_path)
    y = data.mean(axis=1)
    f0, step = estimate_f0(y, sr)
    seq = [p for p, _ in phones]
    dur = [d for _, d in phones]
    nums = ph_num(seq)
    notes, ndur, t, k = [], [], 0.0, 0
    for n in nums:
        span = sum(dur[k:k + n])
        first = seq[k]
        notes.append('rest' if first in ('SP', 'AP') else note_for_span(f0, step, t, t + span))
        ndur.append(span)
        t += span
        k += n
    fmt = lambda xs: ' '.join(f'{x:.6f}' for x in xs)
    return {'ph_seq': ' '.join(seq), 'ph_dur': fmt(dur), 'ph_num': ' '.join(map(str, nums)),
            'note_seq': ' '.join(notes), 'note_dur': fmt(ndur)}


def build_dataset(dataset, aligned_dir, raw_out):
    """정렬 결과 + 원본 WAV -> DiffSinger raw 폴더 (wavs/ + transcriptions.csv)."""
    items, _ = find_items(dataset)
    raw_out = Path(raw_out)
    (raw_out / 'wavs').mkdir(parents=True, exist_ok=True)
    rows, failed = [], []
    for wav, _ in items:
        tg = next(Path(aligned_dir).rglob(wav.stem + '.TextGrid'), None)
        if tg is None:
            failed.append(wav.name)
            continue
        tiers = parse_textgrid(tg)
        tier = tiers.get('phones') or next((v for k, v in tiers.items() if 'phone' in k.lower()), None)
        if not tier:
            failed.append(wav.name)
            continue
        total = sf.info(str(wav)).duration
        phones = phones_from_tier(tier, total)
        label = build_label(wav, phones)
        shutil.copyfile(wav, raw_out / 'wavs' / wav.name)
        rows.append({'name': wav.stem, **label})
    if not rows:
        raise LabelError('정렬 결과(TextGrid)를 하나도 찾지 못했습니다')
    with open(raw_out / 'transcriptions.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['name', 'ph_seq', 'ph_dur', 'ph_num', 'note_seq', 'note_dur'])
        w.writeheader()
        w.writerows(rows)
    return {'raw_dir': str(raw_out), 'items': len(rows), 'failed': failed}


# ---------------- 라벨 확인·수정 ----------------

def _read_rows(raw_dir):
    path = Path(raw_dir) / 'transcriptions.csv'
    if not path.is_file():
        raise LabelError(f'transcriptions.csv 가 없습니다: {raw_dir}')
    with open(path, encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        return list(reader), list(reader.fieldnames or [])


def list_labels(raw_dir):
    rows, _ = _read_rows(raw_dir)
    return [{'name': r['name'], 'phonemes': len(r.get('ph_seq', '').split()),
             'seconds': round(sum(float(x) for x in r.get('ph_dur', '').split()), 3)} for r in rows]


def get_label(raw_dir, name, columns=1600):
    rows, _ = _read_rows(raw_dir)
    row = next((r for r in rows if r['name'] == name), None)
    if row is None:
        raise LabelError(f'라벨이 없습니다: {name}')
    wav = Path(raw_dir) / 'wavs' / (name + '.wav')
    data, sr = audio.read(wav)
    y = data.mean(axis=1)
    n = max(1, min(int(columns), len(y)))
    edges = np.linspace(0, len(y), n + 1).astype(int)
    peaks = [[round(float(y[a:b].min()), 4), round(float(y[a:b].max()), 4)] if b > a else [0.0, 0.0]
             for a, b in zip(edges, edges[1:])]
    f0, step = estimate_f0(y, sr)
    return {'name': name, 'wav': str(wav), 'seconds': len(y) / sr, 'peaks': peaks,
            'ph_seq': row['ph_seq'].split(), 'ph_dur': [float(x) for x in row['ph_dur'].split()],
            'note_seq': row.get('note_seq', '').split(), 'note_dur': [float(x) for x in row.get('note_dur', '').split()],
            'f0': [round(float(v), 1) for v in f0], 'f0_step': step, 'f0_offset': 0.0,
            'phoneme_set': sorted(set(g2p.all_phonemes()))}


def save_label(raw_dir, name, ph_seq, ph_dur):
    """수정한 음소·길이 저장. ph_num 과 음표(note_seq/note_dur)는 다시 계산."""
    if len(ph_seq) != len(ph_dur) or not ph_seq:
        raise LabelError('음소 수와 길이 수가 다릅니다')
    allowed = set(g2p.all_phonemes())
    bad = sorted({p for p in ph_seq if p not in allowed})
    if bad:
        raise LabelError('사전에 없는 음소: ' + ', '.join(bad))
    dur = [float(d) for d in ph_dur]
    if any(d <= 0 for d in dur):
        raise LabelError('길이가 0 이하인 음소가 있습니다')
    rows, fields = _read_rows(raw_dir)
    idx = next((i for i, r in enumerate(rows) if r['name'] == name), None)
    if idx is None:
        raise LabelError(f'라벨이 없습니다: {name}')
    wav = Path(raw_dir) / 'wavs' / (name + '.wav')
    total = sf.info(str(wav)).duration
    if abs(sum(dur) - total) > 0.05:
        raise LabelError(f'길이 합계({sum(dur):.3f}초)가 녹음 길이({total:.3f}초)와 다릅니다')
    dur[-1] += total - sum(dur)
    label = build_label(wav, list(zip(ph_seq, dur)))
    rows[idx].update(label)
    for key in label:
        if key not in fields:
            fields.append(key)
    path = Path(raw_dir) / 'transcriptions.csv'
    tmp = path.with_suffix('.tmp')
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)
    return {'name': name, **label}
