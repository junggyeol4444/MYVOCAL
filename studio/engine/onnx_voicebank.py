"""OpenUtau용 DiffSinger ONNX 보이스뱅크 렌더러.

OpenUtau 소스(OpenUtau.Core/DiffSinger: DiffSingerRenderer.cs, DiffSingerVariance.cs,
DiffSingerUtils.cs, DiffSingerSinger.cs, DiffSingerVocoder.cs)의 입력 규칙을 파이썬으로 옮겼습니다.

지원:
- acoustic 모델 + 보코더 (보이스뱅크 안 dsvocoder/ 또는 따로 지정한 보코더 폴더)
- 다국어(languages), 다화자(.emb), 연속 가속(steps/depth) / speedup
- key shift(gender)·speed(velocity) 입력: 악보의 gender·velocity 곡선을 OpenUtau 와 같은 식으로 넣음
- acoustic이 energy·breathiness·voicing·tension을 요구하면 dsvariance/ 의 variance 모델로 예측
- 가사 -> 음소: 보이스뱅크의 dsdict-ko.yaml / dsdict.yaml (한글 음절 항목)

- 음소 길이 예측(dsdur/): linguistic + duration 모델, OpenUtau 방식으로 음표 위치에 맞춰 늘이고 줄임
- 음높이 예측(dspitch/): linguistic + pitch 모델
  (각 모델이 없거나 끄면 규칙 방식: 정해진 길이 배분 / 악보 음높이를 부드럽게 이은 곡선)
이 파일은 onnxruntime이 설치된 python에서 실행됩니다 (runners/onnx_runner.py).
"""
import json
import math
import struct
from pathlib import Path

import numpy as np
import yaml

from curves import gender_to_model, velocity_to_model

HEAD_FRAMES = 8
TAIL_FRAMES = 8
DEFAULT_STEPS = 20


class VoicebankError(RuntimeError):
    pass


def _yaml(path):
    try:
        return yaml.safe_load(Path(path).read_text(encoding='utf-8')) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise VoicebankError(f'설정 파일을 읽을 수 없습니다: {path} ({exc})') from exc


def load_phonemes(path):
    p = Path(path)
    if not p.is_file():
        raise VoicebankError(f'음소 목록 파일이 없습니다: {p}')
    if p.suffix.lower() == '.json':
        return {str(k): int(v) for k, v in json.loads(p.read_text(encoding='utf-8')).items()}
    lines = p.read_text(encoding='utf-8').splitlines()
    return {line: i for i, line in enumerate(lines)}


class Dictionary:
    """dsdict.yaml: symbols [{symbol, type}], entries [{grapheme, phonemes}]."""

    def __init__(self, path):
        data = _yaml(path)
        self.path = Path(path)
        self.types = {'SP': 'vowel', 'AP': 'vowel'}
        for s in data.get('symbols') or []:
            self.types[str(s['symbol'])] = str(s.get('type', ''))
        self.entries = {}
        for e in data.get('entries') or []:
            self.entries[str(e['grapheme'])] = [str(x) for x in e['phonemes']]

    def is_vowel(self, ph):
        return self.types.get(ph) == 'vowel'

    def query(self, grapheme):
        return self.entries.get(grapheme)


def find_dictionary(root):
    # OpenUtau는 dsdur/ 의 dsdict-ko.yaml -> dsdict.yaml 을 씀. 없으면 다른 폴더도 찾아봄.
    root = Path(root)
    for name in ('dsdict-ko.yaml', 'dsdict.yaml'):
        for folder in (root / 'dsdur', root, root / 'dsvariance', root / 'dspitch'):
            if (folder / name).is_file():
                return Dictionary(folder / name)
    raise VoicebankError('보이스뱅크에서 dsdict-ko.yaml 또는 dsdict.yaml 을 찾지 못했습니다')


def durations_ms_to_frames(durations_ms, frame_ms):
    """OpenUtau DiffSingerUtils.DurationsMsToFrames 와 같은 반올림."""
    out, acc, prev = [], 0.0, 0
    for d in durations_ms:
        acc += d
        x = acc / frame_ms + 0.5
        frame = int(round(x))  # 파이썬 round = 짝수 반올림 (MidpointRounding.ToEven)
        out.append(frame - prev)
        prev = frame
    return out


def word_div_and_dur(phonemes, is_real, ph_dur, is_vowel):
    """OpenUtau DiffSingerUtils.WordDivAndDur 포팅. phonemes에는 앞뒤 SP 패딩 포함."""
    vowel_ids = [i for i, ph in enumerate(phonemes) if is_real[i] and is_vowel(ph)]
    if not vowel_ids:
        vowel_ids = [len(phonemes) - 2]
    tail = len(phonemes) - 1
    div = [vowel_ids[0]] + [b - a for a, b in zip(vowel_ids, vowel_ids[1:])] + [tail - vowel_ids[-1], 1]
    if any(d <= 0 for d in div) or sum(div) != len(ph_dur):
        raise VoicebankError('단어 구분 계산 오류')
    dur, off = [], 0
    for d in div:
        dur.append(sum(ph_dur[off:off + d]))
        off += d
    return div, dur


class Session:
    def __init__(self, path, device):
        import onnxruntime as ort
        p = Path(path)
        if not p.is_file():
            raise VoicebankError(f'ONNX 모델 파일이 없습니다: {p}')
        providers = ['CPUExecutionProvider']
        if device == 'cuda' and 'CUDAExecutionProvider' in ort.get_available_providers():
            providers = ['CUDAExecutionProvider', 'CPUExecutionProvider']
        elif device == 'dml' and 'DmlExecutionProvider' in ort.get_available_providers():
            providers = ['DmlExecutionProvider', 'CPUExecutionProvider']
        self.sess = ort.InferenceSession(str(p), providers=providers)
        self.inputs = {i.name for i in self.sess.get_inputs()}
        self.outputs = [o.name for o in self.sess.get_outputs()]
        self.name = p.name

    def run(self, feeds):
        missing = self.inputs - set(feeds)
        if missing:
            raise VoicebankError(f'{self.name} 모델이 지원하지 않는 입력을 요구합니다: {sorted(missing)}')
        return dict(zip(self.outputs, self.sess.run(None, {k: v for k, v in feeds.items() if k in self.inputs})))


def _acceleration_inputs(cfg, steps, depth):
    """OpenUtau 렌더러의 steps/depth/speedup 계산."""
    feeds = {}
    continuous = bool(cfg.get('use_continuous_acceleration', cfg.get('useContinuousAcceleration', False)))
    variable = cfg.get('use_variable_depth', cfg.get('use_shallow_diffusion', False))
    max_depth = float(cfg.get('max_depth', 1.0 if continuous else 1000))
    max_depth = max_depth if continuous else max_depth / 1000.0
    depth = min(depth, max_depth) if variable else depth
    if continuous:
        if variable:
            feeds['depth'] = np.array([depth], np.float32)
        feeds['steps'] = np.array([steps], np.int64)
    else:
        if variable:
            d = int(round(depth * 1000))
            speedup = max(1, d // steps)
            d = d // speedup * speedup
            feeds['depth'] = np.array([d], np.int64)
        else:
            speedup = max(1, 1000 // steps)
            while 1000 % speedup != 0 and speedup > 1:
                speedup -= 1
        feeds['speedup'] = np.array([speedup], np.int64)
    return feeds


def load_speaker_embed(root, cfg, speaker):
    speakers = cfg.get('speakers')
    if not speakers:
        return None
    hidden = int(cfg.get('hiddenSize', cfg.get('hidden_size', 256)))
    name = speaker if speaker in speakers else speakers[0]
    path = Path(root) / (name + '.emb')
    if not path.is_file():
        raise VoicebankError(f'화자 파일이 없습니다: {path}')
    data = path.read_bytes()
    if len(data) < hidden * 4:
        raise VoicebankError(f'화자 파일 크기가 맞지 않습니다: {path}')
    return np.array(struct.unpack(f'<{hidden}f', data[:hidden * 4]), np.float32)


def stretch(source, ratio, end_pos):
    """OpenUtau stretch: 길이 목록을 ratio배 해서 end_pos에서 끝나도록 놓은 시작 위치들."""
    start = end_pos - sum(source) * ratio
    out, acc = [], start
    for d in source:
        out.append(acc)
        acc += d * ratio
    return out


def fit_sum(frames, total):
    frames = list(frames)
    diff = total - sum(frames)
    i = len(frames) - 1
    while diff != 0 and i >= 0:
        step = max(diff, -frames[i])
        frames[i] += step
        diff -= step
        i -= 1
    return frames


def _flag(cfg, *names):
    return any(bool(cfg.get(n)) for n in names)


def pitch_shift_range(cfg):
    """dsconfig.yaml 의 augmentation_args.random_pitch_shifting.range ([최저, 최고] 반음), 없으면 None."""
    aug = cfg.get('augmentation_args') or cfg.get('augmentationArgs') or {}
    rps = (aug.get('random_pitch_shifting') or aug.get('randomPitchShifting') or {}) if isinstance(aug, dict) else {}
    rng = rps.get('range') if isinstance(rps, dict) else None
    if isinstance(rng, (list, tuple)) and len(rng) == 2:
        try:
            return float(rng[0]), float(rng[1])
        except (TypeError, ValueError):
            return None
    return None


class Voicebank:
    def __init__(self, root, vocoder_dir='', speaker='', device='cuda', use_dur=True, use_pitch=True):
        self.root = Path(root)
        cfg_path = self.root / 'dsconfig.yaml'
        if not cfg_path.is_file():
            raise VoicebankError(f'dsconfig.yaml 이 없습니다: {self.root}')
        self.cfg = _yaml(cfg_path)
        if not self.cfg.get('acoustic'):
            raise VoicebankError('dsconfig.yaml 에 acoustic 모델이 지정되어 있지 않습니다')
        self.device = device
        self.tokens = load_phonemes(self.root / self.cfg.get('phonemes', 'phonemes.txt'))
        self.sample_rate = int(self.cfg.get('sample_rate', 44100))
        self.hop = int(self.cfg.get('hop_size', 512))
        self.frame_ms = 1000.0 * self.hop / self.sample_rate
        self.lang_ids = {}
        if self.cfg.get('use_lang_id'):
            self.lang_ids = json.loads((self.root / self.cfg['languages']).read_text(encoding='utf-8'))
        self.dictionary = find_dictionary(self.root)
        self.speaker_embed = self._load_speaker(speaker)
        self.acoustic = Session(self.root / self.cfg['acoustic'], device)
        self.vocoder_dir, self.vocoder_cfg = self._find_vocoder(vocoder_dir)
        self._check_mel()
        self.vocoder = Session(self.vocoder_dir / self.vocoder_cfg['model'], device)
        self.variance = None
        self.needs_variance = [n for n, keys in (('energy', ('useEnergyEmbed', 'use_energy_embed')),
                                                 ('breathiness', ('useBreathinessEmbed', 'use_breathiness_embed')),
                                                 ('voicing', ('useVoicingEmbed', 'use_voicing_embed')),
                                                 ('tension', ('useTensionEmbed', 'use_tension_embed')))
                               if _flag(self.cfg, *keys)]
        if self.needs_variance:
            vdir = self.root / 'dsvariance'
            if not (vdir / 'dsconfig.yaml').is_file():
                raise VoicebankError('acoustic 모델이 variance 입력을 요구하지만 dsvariance/ 가 없습니다')
            self.variance = VariancePredictor(vdir, device, speaker)
        self.duration = None
        if use_dur and (self.root / 'dsdur' / 'dsconfig.yaml').is_file() and _yaml(self.root / 'dsdur' / 'dsconfig.yaml').get('dur'):
            self.duration = DurationPredictor(self.root / 'dsdur', device, speaker)
        self.pitch = None
        if use_pitch and (self.root / 'dspitch' / 'dsconfig.yaml').is_file() and _yaml(self.root / 'dspitch' / 'dsconfig.yaml').get('pitch'):
            self.pitch = PitchPredictor(self.root / 'dspitch', device, speaker)
        self.uses_gender = _flag(self.cfg, 'useKeyShiftEmbed', 'use_key_shift_embed')
        self.uses_velocity = _flag(self.cfg, 'useSpeedEmbed', 'use_speed_embed')

    def unused_curves(self, curves):
        """그렸지만 이 보이스뱅크가 입력으로 받지 않는 곡선 이름."""
        if curves is None:
            return []
        out = [n for n, ok in (('gender', self.uses_gender), ('velocity', self.uses_velocity)) if curves.has(n) and not ok]
        out += [n for n in ('energy', 'breathiness', 'voicing', 'tension') if curves.has(n) and n not in self.needs_variance]
        if curves.has('expr') and self.pitch is None:
            out.append('expr')
        return out

    # ---- 구성 요소 ----
    def _load_speaker(self, speaker):
        return load_speaker_embed(self.root, self.cfg, speaker)

    def _find_vocoder(self, vocoder_dir):
        candidates = []
        if vocoder_dir:
            candidates += [Path(vocoder_dir), Path(vocoder_dir) / str(self.cfg.get('vocoder', ''))]
        candidates.append(self.root / 'dsvocoder')
        for c in candidates:
            if (c / 'vocoder.yaml').is_file():
                return c, _yaml(c / 'vocoder.yaml')
        raise VoicebankError('보코더를 찾지 못했습니다. 보이스뱅크에 dsvocoder/ 가 없으면 설정에서 보코더 폴더'
                             f'(vocoder.yaml 이 있는 폴더, 필요한 이름: {self.cfg.get("vocoder")})를 지정하세요')

    def _check_mel(self):
        v, c = self.vocoder_cfg, self.cfg
        for key, default in (('sample_rate', 44100), ('hop_size', 512), ('win_size', 2048), ('fft_size', 2048),
                             ('num_mel_bins', 128)):
            if int(v.get(key, default)) != int(c.get(key, default)):
                raise VoicebankError(f'보코더와 acoustic 모델의 {key} 가 다릅니다 ({v.get(key)} != {c.get(key)})')

    def phonemes_for(self, syllable, original=None):
        ph = self.dictionary.query(syllable)
        if ph is None:
            said = f'"{syllable}"' + (f' (가사 "{original}"의 발음)' if original and original != syllable else '')
            raise VoicebankError(f'보이스뱅크 사전에 {said} 이(가) 없습니다 ({self.dictionary.path})')
        return [self.validate(p) for p in ph]

    def validate(self, ph):
        if ph in self.tokens:
            return ph
        if 'ko/' + ph in self.tokens:
            return 'ko/' + ph
        raise VoicebankError(f'음소 "{ph}" 가 보이스뱅크 음소 목록에 없습니다')

    def is_vowel(self, ph):
        return self.dictionary.is_vowel(ph.split('/', 1)[-1]) or ph in ('SP', 'AP')

    # ---- 렌더 ----
    def split_words(self, words):
        """단어마다 (모음 앞 자음들, 모음부터 나머지)."""
        split = []
        for w in words:
            if w['rest']:
                split.append(([], ['SP']))
                continue
            phs = self.phonemes_for(w['syll'], w.get('orig'))
            first_vowel = next((i for i, p in enumerate(phs) if self.is_vowel(p)), 0)
            split.append((phs[:first_vowel], phs[first_vowel:]))
        return split

    def layout(self, words):
        """단어 목록 -> [(음소, 길이초)]. 길이 예측 모델이 있으면 그것을, 없으면 규칙을 씀."""
        split = self.split_words(words)
        if self.duration is not None and not split[0][0]:
            return self.duration.layout(words, split, self.frame_ms)
        return self.rule_layout(words, split)

    def rule_layout(self, words, split):
        """규칙 방식: 모음 앞 자음은 앞 단어 끝으로 당기고 정해진 길이를 줌."""
        out = []
        for i, (w, (pre, main)) in enumerate(zip(words, split)):
            total = sum(n[1] for n in w['notes'])
            nxt = split[i + 1][0] if i + 1 < len(split) else []
            own = (pre + main) if i == 0 else main
            cons = [min(0.07, total * 0.25) for _ in nxt]
            lead = len(pre) if i == 0 else 0
            durs = []
            for j, ph in enumerate(own):
                if j < lead:
                    durs.append(min(0.05, total * 0.2))
                elif j > 0 and not self.is_vowel(ph) and j == len(own) - 1:
                    durs.append(min(0.08, total * 0.3))
                else:
                    durs.append(None)
            fixed = sum(d for d in durs if d is not None) + sum(cons)
            n_free = sum(1 for d in durs if d is None) or 1
            free = max(total - fixed, 0.01 * n_free) / n_free
            durs = [free if d is None else d for d in durs] + cons
            durs[-1] += total - sum(durs)
            for ph, d in zip(own + nxt, durs):
                out.append((ph, max(d, 0.001)))
        return out

    def f0_curve(self, words, total_frames, key_shift=0):
        """악보 음높이 -> 프레임별 Hz (앞뒤 패딩 포함, 음 사이는 짧게 부드럽게)."""
        frame_sec = self.frame_ms / 1000
        midi = np.full(total_frames, np.nan, np.float64)
        t = HEAD_FRAMES * frame_sec
        for w in words:
            for n in w['notes']:
                a, b = int(round(t / frame_sec)), int(round((t + n[1]) / frame_sec))
                if n[0] != 'rest':
                    midi[a:min(b, total_frames)] = n[0] + key_shift
                t += n[1]
        idx = np.where(~np.isnan(midi))[0]
        if len(idx) == 0:
            midi[:] = 60
        else:
            midi = np.interp(np.arange(total_frames), idx, midi[idx])
        k = max(1, int(round(0.04 / frame_sec)))  # 약 40ms 이동평균으로 음 연결
        kernel = np.ones(k) / k
        smooth = np.convolve(np.pad(midi, (k, k), mode='edge'), kernel, mode='same')[k:-k]
        return smooth

    def render_phrase(self, words, steps=DEFAULT_STEPS, depth=1.0, key_shift=0, offset=0.0, curves=None):
        phones = self.layout(words)
        seg_ph = ['SP'] + [p for p, _ in phones] + ['SP']
        is_real = [False] + [True] * len(phones) + [False]
        seg_ms = [HEAD_FRAMES * self.frame_ms] + [d * 1000 for _, d in phones] + [TAIL_FRAMES * self.frame_ms]
        durations = durations_ms_to_frames(seg_ms, self.frame_ms)
        if any(d < 0 for d in durations):
            raise VoicebankError('음소 길이 계산 오류')
        total = int(sum(durations))
        frame_sec = self.frame_ms / 1000
        times = (offset - HEAD_FRAMES * frame_sec) + np.arange(total) * frame_sec   # 악보 기준 초
        if self.pitch is not None:
            expr = curves.values('expr', times) / 100.0 if curves is not None and curves.has('expr') else None
            midi = self.pitch.predict(seg_ph, is_real, durations, words, self.frame_ms, steps, expr) + key_shift
        else:
            midi = self.f0_curve(words, total, key_shift)
        if curves is not None:
            midi = midi + curves.pitch_offset(times)
        f0 = (440.0 * 2 ** ((midi - 69) / 12)).astype(np.float32)[None, :]
        tokens = np.array([[self.tokens[p] for p in seg_ph]], np.int64)
        feeds = {'tokens': tokens, 'durations': np.array([durations], np.int64), 'f0': f0}
        feeds.update(_acceleration_inputs(self.cfg, steps, depth))
        if self.cfg.get('use_lang_id'):
            langs = [self.lang_ids.get(p.split('/')[0], 0) if '/' in p else 0 for p in seg_ph]
            feeds['languages'] = np.array([langs], np.int64)
        if self.speaker_embed is not None:
            feeds['spk_embed'] = np.tile(self.speaker_embed, (1, total, 1)).astype(np.float32)
        if self.uses_gender:
            gender = np.zeros(total)
            if curves is not None and curves.has('gender'):
                rng = pitch_shift_range(self.cfg)
                if rng is None:
                    raise VoicebankError('gender 곡선을 쓰려면 dsconfig.yaml 에 '
                                         'augmentation_args.random_pitch_shifting.range 가 있어야 합니다')
                gender = gender_to_model(curves.values('gender', times), rng)
            feeds['gender'] = gender[None, :].astype(np.float32)
        if self.uses_velocity:
            velocity = np.ones(total)
            if curves is not None and curves.has('velocity'):
                velocity = velocity_to_model(curves.values('velocity', times))
            feeds['velocity'] = velocity[None, :].astype(np.float32)
        if self.variance is not None:
            pred = self.variance.predict(seg_ph, is_real, durations, midi.astype(np.float32), steps)
            for name in self.needs_variance:
                if name not in pred:
                    raise VoicebankError(f'variance 모델이 {name} 을(를) 예측하지 않습니다')
                value = pred[name]
                if curves is not None:
                    value = curves.apply_variance(name, value, times[:len(value)])
                feeds[name] = value[None, :].astype(np.float32)
        mel = next(iter(self.acoustic.run(feeds).values()))
        vb, ab = str(self.vocoder_cfg.get('mel_base', '10')), str(self.cfg.get('mel_base', '10'))
        if vb != ab:
            mel = mel * (2.30259 if (vb == 'e' and ab == '10') else 0.434294)
        wav = next(iter(self.vocoder.run({'mel': mel.astype(np.float32), 'f0': f0}).values()))
        return np.asarray(wav, np.float32).reshape(-1)

    def render(self, phrases, steps=DEFAULT_STEPS, key_shift=0, progress=None, curves=None):
        """phrases: [(시작초, words)] -> (파형, 샘플레이트). 각 구간은 앞 패딩만큼 당겨서 배치."""
        sr = int(self.vocoder_cfg.get('sample_rate', self.sample_rate))
        pad = HEAD_FRAMES * self.frame_ms / 1000
        pieces, end = [], 0
        for i, (offset, words) in enumerate(phrases):
            wav = self.render_phrase(words, steps=steps, key_shift=key_shift, offset=offset, curves=curves)
            start = int(round((offset - pad) * sr))
            if start < 0:
                wav, start = wav[-start:], 0
            pieces.append((start, wav))
            end = max(end, start + len(wav))
            if progress:
                progress(i + 1, len(phrases))
        out = np.zeros(end, np.float32)
        for start, wav in pieces:
            out[start:start + len(wav)] += wav
        return out, sr


class SubModel:
    """dsdur/ dspitch/ dsvariance/ 공통: 설정, 음소 목록, 사전, linguistic 인코더, 화자."""
    KEY = ''

    def __init__(self, root, device, speaker=''):
        self.root = Path(root)
        self.cfg = _yaml(self.root / 'dsconfig.yaml')
        for key in ('linguistic', self.KEY):
            if not self.cfg.get(key):
                raise VoicebankError(f'{self.root.name}/dsconfig.yaml 에 {key} 가 없습니다')
        self.tokens = load_phonemes(self.root / self.cfg.get('phonemes', 'phonemes.txt'))
        self.lang_ids = {}
        if self.cfg.get('use_lang_id'):
            self.lang_ids = json.loads((self.root / self.cfg['languages']).read_text(encoding='utf-8'))
        has_dict = any((self.root / n).is_file() for n in ('dsdict-ko.yaml', 'dsdict.yaml'))
        self.dictionary = Dictionary(next(self.root / n for n in ('dsdict-ko.yaml', 'dsdict.yaml')
                                          if (self.root / n).is_file())) if has_dict else find_dictionary(self.root.parent)
        self.linguistic = Session(self.root / self.cfg['linguistic'], device)
        self.model = Session(self.root / self.cfg[self.KEY], device)
        self.speaker_embed = load_speaker_embed(self.root, self.cfg, speaker)
        self.predict_dur = self.cfg.get('predict_dur', True)

    def token(self, ph):
        if ph in self.tokens:
            return self.tokens[ph]
        short = ph.split('/', 1)[-1]
        if short in self.tokens:
            return self.tokens[short]
        if 'ko/' + short in self.tokens:
            return self.tokens['ko/' + short]
        raise VoicebankError(f'음소 "{ph}" 가 {self.root.name} 모델 음소 목록에 없습니다')

    def is_vowel(self, p):
        return self.dictionary.is_vowel(p.split('/', 1)[-1]) or p in ('SP', 'AP')

    def langs(self, phonemes):
        return np.array([[self.lang_ids.get(p.split('/')[0], 0) if '/' in p else 0 for p in phonemes]], np.int64)

    def encode(self, phonemes, is_real=None, ph_dur=None, word_div=None, word_dur=None):
        feeds = {'tokens': np.array([[self.token(p) for p in phonemes]], np.int64)}
        if word_div is None and self.predict_dur and ph_dur is not None:
            word_div, word_dur = word_div_and_dur(phonemes, is_real, ph_dur, self.is_vowel)
        if word_div is not None:
            feeds['word_div'] = np.array([word_div], np.int64)
            feeds['word_dur'] = np.array([word_dur], np.int64)
        else:
            feeds['ph_dur'] = np.array([ph_dur], np.int64)
        if self.cfg.get('use_lang_id'):
            feeds['languages'] = self.langs(phonemes)
        out = self.linguistic.run(feeds)
        return out.get('encoder_out', next(iter(out.values()))), out.get('x_masks')

    def spk(self, length):
        if self.speaker_embed is None:
            return None
        return np.tile(self.speaker_embed, (1, length, 1)).astype(np.float32)


class DurationPredictor(SubModel):
    """OpenUtau DiffSingerBasePhonemizer.ProcessPart 의 길이 예측 + 음표 위치 맞춤."""
    KEY = 'dur'
    PADDING_MS = 500.0

    def layout(self, words, split, frame_ms):
        starts, t = [], 0.0
        for w in words:
            starts.append(t * 1000)
            t += sum(n[1] for n in w['notes'])
        end_ms = t * 1000
        tones, last = [], None
        for w in words:
            sung = next((n[0] for n in w['notes'] if n[0] != 'rest'), None)
            tones.append(sung)
        fill = next((x for x in tones if x is not None), 60)
        for i, x in enumerate(tones):
            if x is None:
                tones[i] = last if last is not None else fill
            last = tones[i]
        # 그룹: [SP + 첫 단어 앞 자음] + [단어 i 모음부 + 다음 단어 앞 자음] ...
        groups = [['SP'] + split[0][0]]
        positions = [starts[0] - self.PADDING_MS]
        group_tone = [tones[0]]
        for i, (pre, main) in enumerate(split):
            nxt = split[i + 1][0] if i + 1 < len(split) else []
            groups.append(list(main) + list(nxt))
            positions.append(starts[i])
            group_tone.append(tones[i])
        bounds = positions + [end_ms]
        phonemes = [p for g in groups for p in g]
        word_div = [len(g) for g in groups]
        word_dur = durations_ms_to_frames([b - a for a, b in zip(bounds, bounds[1:])], frame_ms)
        enc, x_masks = self.encode(phonemes, word_div=word_div, word_dur=word_dur)
        if x_masks is None:
            x_masks = np.ones((1, len(phonemes)), bool)
        ph_midi = np.array([[tone for g, tone in zip(groups, group_tone) for _ in g]], np.int64)
        feeds = {'encoder_out': enc, 'x_masks': x_masks, 'ph_midi': ph_midi}
        rel = self.cfg.get('dur_type') == 'rel' or (not self.cfg.get('dur_type') and 'word_div' in self.model.inputs)
        if rel:
            feeds['word_div'] = np.array([word_div], np.int64)
            feeds['word_dur'] = np.array([word_dur], np.int64)
        spk = None
        if self.speaker_embed is not None:
            spk = np.tile(self.speaker_embed, (1, len(phonemes), 1)).astype(np.float32)
            feeds['spk_embed'] = spk
        frames = np.asarray(next(iter(self.model.run(feeds).values())), np.float64).reshape(-1)
        # 정렬: 각 그룹의 음소를 다음 그룹 시작(음표 위치)에 맞춰 늘이고 줄임
        cum = np.cumsum(word_div).tolist()
        points = list(zip(cum, bounds[1:]))
        pos = stretch(frames[1:points[0][0]].tolist(), frame_ms, points[0][1])
        for (ia, pa), (ib, pb) in zip(points, points[1:]):
            grp = frames[ia:ib].tolist()
            total = sum(grp)
            if total <= 0:
                grp, total = [1.0] * len(grp), float(len(grp))
            pos += stretch(grp, (pb - pa) / total, pb)
        ends = pos[1:] + [end_ms]
        out = []
        for ph, a, b in zip(phonemes[1:], pos, ends):
            out.append((ph, max((b - a) / 1000.0, 0.001)))
        # 합계 보정 (최소 길이 때문에 생긴 차이는 마지막 음소에서 맞춤)
        diff = end_ms / 1000.0 - sum(d for _, d in out)
        ph, d = out[-1]
        out[-1] = (ph, max(d + diff, 0.001))
        return out


class PitchPredictor(SubModel):
    """OpenUtau DiffSingerPitch.Process — 프레임별 MIDI 음높이 예측."""
    KEY = 'pitch'

    def note_timeline(self, words, frame_ms, total):
        durs = [HEAD_FRAMES * frame_ms]
        midi, rest = [None], [True]
        prev_rest = True
        for w in words:
            for n in w['notes']:
                durs.append(n[1] * 1000)
                if n[0] == 'rest':
                    midi.append(None)
                    rest.append(True)
                    prev_rest = True
                else:
                    midi.append(float(n[0]))
                    is_rest = prev_rest if (len(n) > 2 and n[2]) else False
                    rest.append(is_rest)
                    prev_rest = is_rest
        durs.append(TAIL_FRAMES * frame_ms)
        midi.append(None)
        rest.append(True)
        known = [m for m in midi if m is not None] or [60.0]
        # 쉼표 음높이: 가까운 음으로 채움 (앞쪽 절반은 앞 음, 뒤쪽은 뒤 음)
        filled = list(midi)
        for i, m in enumerate(filled):
            if m is None:
                prev = next((filled[j] for j in range(i - 1, -1, -1) if midi[j] is not None), None)
                nxt = next((midi[j] for j in range(i + 1, len(midi)) if midi[j] is not None), None)
                filled[i] = prev if prev is not None else (nxt if nxt is not None else known[0])
        frames = fit_sum(durations_ms_to_frames(durs, frame_ms), total)
        return frames, filled, rest

    def predict(self, phonemes, is_real, ph_dur, words, frame_ms, steps, expr=None):
        total = int(sum(ph_dur))
        enc, _ = self.encode(phonemes, is_real, ph_dur)
        note_dur, note_midi, note_rest = self.note_timeline(words, frame_ms, total)
        feeds = {'encoder_out': enc,
                 'note_midi': np.array([note_midi], np.float32),
                 'note_dur': np.array([note_dur], np.int64),
                 'ph_dur': np.array([ph_dur], np.int64),
                 'pitch': np.full((1, total), 60.0, np.float32),
                 'retake': np.ones((1, total), bool)}
        continuous = bool(self.cfg.get('use_continuous_acceleration', False))
        if continuous:
            feeds['steps'] = np.array([max(1, int(round(steps)))], np.int64)
        else:
            speedup = max(1, int(round(1000 / max(0.5, steps))))
            while 1000 % speedup != 0 and speedup > 1:
                speedup -= 1
            feeds['speedup'] = np.array([speedup], np.int64)
        if self.cfg.get('use_expr'):
            e = np.ones(total, np.float32) if expr is None else np.clip(np.asarray(expr, np.float32)[:total], 0, 1)
            feeds['expr'] = e[None, :]
        if self.cfg.get('use_note_rest'):
            feeds['note_rest'] = np.array([note_rest], bool)
        spk = self.spk(total)
        if spk is not None:
            feeds['spk_embed'] = spk
        out = np.asarray(next(iter(self.model.run(feeds).values())), np.float64).reshape(-1)
        return out[:total]


class VariancePredictor(SubModel):
    """dsvariance/: linguistic 인코더 + variance 모델 (OpenUtau DiffSingerVariance.Process)."""
    KEY = 'variance'

    def __init__(self, root, device, speaker=''):
        super().__init__(root, device, speaker)
        self.flags = [n for n, default in (('energy', True), ('breathiness', True), ('voicing', False),
                                           ('tension', False)) if self.cfg.get('predict_' + n, default)]

    def predict(self, phonemes, is_real, ph_dur, pitch_midi, steps):
        total = int(sum(ph_dur))
        encoder_out, _ = self.encode(phonemes, is_real, ph_dur)
        vf = {'encoder_out': encoder_out, 'ph_dur': np.array([ph_dur], np.int64),
              'pitch': pitch_midi[None, :total].astype(np.float32)}
        for n in self.flags:
            vf[n] = np.zeros((1, total), np.float32)
        vf['retake'] = np.ones((1, total, len(self.flags)), bool)
        vf.update(_acceleration_inputs(self.cfg, steps, 1.0))
        vf.pop('depth', None)
        spk = self.spk(total)
        if spk is not None:
            vf['spk_embed'] = spk
        out = self.model.run(vf)
        return {n: np.asarray(out[n + '_pred'], np.float32).reshape(-1)[:total]
                for n in self.flags if n + '_pred' in out}
