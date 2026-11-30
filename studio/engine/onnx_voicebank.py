"""OpenUtau용 DiffSinger ONNX 보이스뱅크 렌더러.

OpenUtau 소스(OpenUtau.Core/DiffSinger: DiffSingerRenderer.cs, DiffSingerVariance.cs,
DiffSingerUtils.cs, DiffSingerSinger.cs, DiffSingerVocoder.cs)의 입력 규칙을 파이썬으로 옮겼습니다.

지원:
- acoustic 모델 + 보코더 (보이스뱅크 안 dsvocoder/ 또는 따로 지정한 보코더 폴더)
- 다국어(languages), 다화자(.emb), key shift/speed 입력, 연속 가속(steps/depth) / speedup
- acoustic이 energy·breathiness·voicing·tension을 요구하면 dsvariance/ 의 variance 모델로 예측
- 가사 -> 음소: 보이스뱅크의 dsdict-ko.yaml / dsdict.yaml (한글 음절 항목)

지원하지 않음 (단순 규칙으로 대체):
- 음소 길이 예측 모델(dsdur): 정해진 규칙으로 음소 길이 배분
- 음높이 예측 모델(dspitch): 악보 음높이를 부드럽게 이은 곡선 사용
이 파일은 onnxruntime이 설치된 python에서 실행됩니다 (runners/onnx_runner.py).
"""
import json
import math
import struct
from pathlib import Path

import numpy as np
import yaml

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


def _flag(cfg, *names):
    return any(bool(cfg.get(n)) for n in names)


class Voicebank:
    def __init__(self, root, vocoder_dir='', speaker='', device='cuda'):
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
            self.variance = VariancePredictor(vdir, device, self.speaker_embed)

    # ---- 구성 요소 ----
    def _load_speaker(self, speaker):
        speakers = self.cfg.get('speakers')
        if not speakers:
            return None
        hidden = int(self.cfg.get('hiddenSize', self.cfg.get('hidden_size', 256)))
        name = speaker if speaker in speakers else speakers[0]
        path = self.root / (name + '.emb')
        if not path.is_file():
            raise VoicebankError(f'화자 파일이 없습니다: {path}')
        data = path.read_bytes()
        if len(data) < hidden * 4:
            raise VoicebankError(f'화자 파일 크기가 맞지 않습니다: {path}')
        return np.array(struct.unpack(f'<{hidden}f', data[:hidden * 4]), np.float32)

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
    def layout(self, words):
        """단어 목록 -> [(음소, 길이초, 실제음소여부)]. 모음 앞 자음은 앞 단어 끝으로 당김."""
        split = []
        for w in words:
            if w['rest']:
                split.append(([], ['SP']))
                continue
            phs = self.phonemes_for(w['syll'], w.get('orig'))
            first_vowel = next((i for i, p in enumerate(phs) if self.is_vowel(p)), 0)
            split.append((phs[:first_vowel], phs[first_vowel:]))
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

    def render_phrase(self, words, steps=DEFAULT_STEPS, depth=1.0, key_shift=0):
        phones = self.layout(words)
        seg_ph = ['SP'] + [p for p, _ in phones] + ['SP']
        is_real = [False] + [True] * len(phones) + [False]
        seg_ms = [HEAD_FRAMES * self.frame_ms] + [d * 1000 for _, d in phones] + [TAIL_FRAMES * self.frame_ms]
        durations = durations_ms_to_frames(seg_ms, self.frame_ms)
        if any(d < 0 for d in durations):
            raise VoicebankError('음소 길이 계산 오류')
        total = int(sum(durations))
        midi = self.f0_curve(words, total, key_shift)
        f0 = (440.0 * 2 ** ((midi - 69) / 12)).astype(np.float32)[None, :]
        tokens = np.array([[self.tokens[p] for p in seg_ph]], np.int64)
        feeds = {'tokens': tokens, 'durations': np.array([durations], np.int64), 'f0': f0}
        feeds.update(_acceleration_inputs(self.cfg, steps, depth))
        if self.cfg.get('use_lang_id'):
            langs = [self.lang_ids.get(p.split('/')[0], 0) if '/' in p else 0 for p in seg_ph]
            feeds['languages'] = np.array([langs], np.int64)
        if self.speaker_embed is not None:
            feeds['spk_embed'] = np.tile(self.speaker_embed, (1, total, 1)).astype(np.float32)
        if _flag(self.cfg, 'useKeyShiftEmbed', 'use_key_shift_embed'):
            feeds['gender'] = np.zeros((1, total), np.float32)
        if _flag(self.cfg, 'useSpeedEmbed', 'use_speed_embed'):
            feeds['velocity'] = np.ones((1, total), np.float32)
        if self.variance is not None:
            pred = self.variance.predict(seg_ph, is_real, durations, midi.astype(np.float32), steps)
            for name in self.needs_variance:
                if name not in pred:
                    raise VoicebankError(f'variance 모델이 {name} 을(를) 예측하지 않습니다')
                feeds[name] = pred[name][None, :].astype(np.float32)
        mel = next(iter(self.acoustic.run(feeds).values()))
        vb, ab = str(self.vocoder_cfg.get('mel_base', '10')), str(self.cfg.get('mel_base', '10'))
        if vb != ab:
            mel = mel * (2.30259 if (vb == 'e' and ab == '10') else 0.434294)
        wav = next(iter(self.vocoder.run({'mel': mel.astype(np.float32), 'f0': f0}).values()))
        return np.asarray(wav, np.float32).reshape(-1)

    def render(self, phrases, steps=DEFAULT_STEPS, key_shift=0, progress=None):
        """phrases: [(시작초, words)] -> (파형, 샘플레이트). 각 구간은 앞 패딩만큼 당겨서 배치."""
        sr = int(self.vocoder_cfg.get('sample_rate', self.sample_rate))
        pad = HEAD_FRAMES * self.frame_ms / 1000
        pieces, end = [], 0
        for i, (offset, words) in enumerate(phrases):
            wav = self.render_phrase(words, steps=steps, key_shift=key_shift)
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


class VariancePredictor:
    """dsvariance/: linguistic 인코더 + variance 모델 (OpenUtau DiffSingerVariance.Process)."""

    def __init__(self, root, device, speaker_embed):
        self.root = Path(root)
        self.cfg = _yaml(self.root / 'dsconfig.yaml')
        for key in ('linguistic', 'variance'):
            if not self.cfg.get(key):
                raise VoicebankError(f'dsvariance/dsconfig.yaml 에 {key} 가 없습니다')
        self.tokens = load_phonemes(self.root / self.cfg.get('phonemes', 'phonemes.txt'))
        self.lang_ids = {}
        if self.cfg.get('use_lang_id'):
            self.lang_ids = json.loads((self.root / self.cfg['languages']).read_text(encoding='utf-8'))
        self.dictionary = find_dictionary(self.root.parent) if not (self.root / 'dsdict.yaml').is_file() \
            else Dictionary(self.root / 'dsdict.yaml')
        self.linguistic = Session(self.root / self.cfg['linguistic'], device)
        self.model = Session(self.root / self.cfg['variance'], device)
        self.speaker_embed = speaker_embed
        self.predict_dur = self.cfg.get('predict_dur', True)
        self.flags = [n for n, default in (('energy', True), ('breathiness', True), ('voicing', False),
                                           ('tension', False)) if self.cfg.get('predict_' + n, default)]

    def _token(self, ph):
        if ph in self.tokens:
            return self.tokens[ph]
        short = ph.split('/', 1)[-1]
        if short in self.tokens:
            return self.tokens[short]
        raise VoicebankError(f'음소 "{ph}" 가 variance 모델 음소 목록에 없습니다')

    def predict(self, phonemes, is_real, ph_dur, pitch_midi, steps):
        total = int(sum(ph_dur))
        feeds = {'tokens': np.array([[self._token(p) for p in phonemes]], np.int64)}
        if self.predict_dur:
            div, dur = word_div_and_dur(phonemes, is_real, ph_dur,
                                        lambda p: self.dictionary.is_vowel(p.split('/', 1)[-1]) or p in ('SP', 'AP'))
            feeds['word_div'] = np.array([div], np.int64)
            feeds['word_dur'] = np.array([dur], np.int64)
        else:
            feeds['ph_dur'] = np.array([ph_dur], np.int64)
        if self.cfg.get('use_lang_id'):
            feeds['languages'] = np.array([[self.lang_ids.get(p.split('/')[0], 0) if '/' in p else 0
                                            for p in phonemes]], np.int64)
        enc = self.linguistic.run(feeds)
        encoder_out = enc.get('encoder_out', next(iter(enc.values())))
        vf = {'encoder_out': encoder_out, 'ph_dur': np.array([ph_dur], np.int64),
              'pitch': pitch_midi[None, :total].astype(np.float32)}
        for n in self.flags:
            vf[n] = np.zeros((1, total), np.float32)
        vf['retake'] = np.ones((1, total, len(self.flags)), bool)
        vf.update(_acceleration_inputs(self.cfg, steps, 1.0))
        vf.pop('depth', None)
        if self.speaker_embed is not None:
            vf['spk_embed'] = np.tile(self.speaker_embed, (1, total, 1)).astype(np.float32)
        out = self.model.run(vf)
        return {n: np.asarray(out[n + '_pred'], np.float32).reshape(-1)[:total]
                for n in self.flags if n + '_pred' in out}
