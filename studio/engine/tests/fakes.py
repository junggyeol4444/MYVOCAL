"""테스트용 가짜 AI 도구들. 실제 모델 없이 명령어 연결(인자·출력 경로)만 검증합니다."""
import shutil
import textwrap
from pathlib import Path

WAV_HELPER = '''
import numpy as np, soundfile as sf
def sine(path, seconds=2.0, sr=44100, ch=2, hz=220.0):
    t = np.arange(int(seconds*sr))/sr
    y = (0.3*np.sin(2*np.pi*hz*t)).astype("float32")
    sf.write(str(path), np.stack([y]*ch, 1) if ch > 1 else y, sr)
'''


def _w(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding='utf-8')


def make_acestep(root):
    _w(root / 'acestep' / '__init__.py', '')
    _w(root / 'acestep' / 'wavhelp.py', WAV_HELPER)
    _w(root / 'acestep' / 'handler.py', '''
        import os
        class AceStepHandler:
            lora = None
            lora_scale = 1.0
            use_lora = False
            def initialize_service(self, project_root, config_path, device='auto', **kw):
                return ('ok', True)
            def load_lora(self, path):
                if os.path.isfile(os.path.join(path, 'lokr_weights.safetensors')):
                    self.lora = path
                    return '✅ LoKr loaded'
                if not os.path.isfile(os.path.join(path, 'adapter_config.json')):
                    return '❌ not found'
                self.lora = path
                return '✅ loaded'
            def set_lora_scale(self, scale):
                self.lora_scale = scale
                return 'ok'
            def set_use_lora(self, on):
                self.use_lora = on
                return 'ok'
    ''')
    _w(root / 'train.py', '''
        import argparse, json, os, sys
        assert sys.argv[1] == 'fixed'
        ap = argparse.ArgumentParser()
        for o in ['--checkpoint-dir', '--model-variant', '--audio-dir', '--dataset-json', '--tensor-output',
                  '--dataset-dir', '--output-dir', '--epochs', '--rank', '--save-every', '--batch-size',
                  '--gradient-accumulation', '--optimizer-type', '--adapter-type', '--lokr-linear-dim',
                  '--lokr-linear-alpha']:
            ap.add_argument(o)
        ap.add_argument('--preprocess', action='store_true')
        ap.add_argument('--offload-encoder', action='store_true')
        a = ap.parse_args(sys.argv[2:])
        assert os.path.isdir(a.checkpoint_dir)
        if a.preprocess:
            samples = json.load(open(a.dataset_json, encoding='utf-8'))
            os.makedirs(a.tensor_output, exist_ok=True)
            for i, s in enumerate(samples):
                assert os.path.isfile(s['audio_path'])
                open(os.path.join(a.tensor_output, f'{i}.pt'), 'wb').write(b'x')
            json.dump(samples, open(os.path.join(a.tensor_output, 'seen.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        else:
            assert os.listdir(a.dataset_dir)
            final = os.path.join(a.output_dir, 'final')
            os.makedirs(final, exist_ok=True)
            for i in range(int(a.epochs)):
                print(f'Epoch {i + 1}/{a.epochs} loss=0.1', flush=True)
            if a.adapter_type == 'lokr':
                json.dump({'dim': int(a.lokr_linear_dim), 'alpha': int(a.lokr_linear_alpha)},
                          open(os.path.join(final, 'lokr_weights.safetensors'), 'w'))
            else:
                assert a.adapter_type == 'lora'
                json.dump({'r': int(a.rank), 'opt': a.optimizer_type, 'offload': a.offload_encoder},
                          open(os.path.join(final, 'adapter_config.json'), 'w'))
        print('train ok')
    ''')
    _w(root / 'acestep' / 'llm_inference.py', '''
        class LLMHandler:
            llm_initialized = False
            def initialize(self, checkpoint_dir, lm_model_path, backend='vllm', device='auto', offload_to_cpu=False, dtype=None):
                self.llm_initialized = True
                return ('ok', True)
    ''')
    _w(root / 'acestep' / 'inference.py', '''
        import json, os
        from types import SimpleNamespace
        from acestep.wavhelp import sine
        class GenerationParams:
            def __init__(self, **kw): self.__dict__.update(kw)
        class GenerationConfig:
            def __init__(self, **kw): self.__dict__.update(kw)
        def generate_music(dit, llm, params, config, save_dir=None, progress=None):
            os.makedirs(save_dir, exist_ok=True)
            p = os.path.join(save_dir, 'out.wav')
            sine(p, seconds=3.0)
            json.dump({'params': params.__dict__, 'config': config.__dict__, 'llm': llm is not None,
                       'lora': dit.lora, 'lora_scale': dit.lora_scale, 'use_lora': dit.use_lora},
                      open(os.path.join(save_dir, 'received.json'), 'w', encoding='utf-8'), ensure_ascii=False)
            return SimpleNamespace(success=True, error=None,
                                   audios=[{'path': p, 'key': 'C major', 'params': {'seed': 7}}])
    ''')
    (root / 'checkpoints').mkdir(parents=True, exist_ok=True)


def make_demucs(pkg_root):
    _w(pkg_root / 'demucs' / '__init__.py', '')
    _w(pkg_root / 'demucs' / 'wavhelp.py', WAV_HELPER)
    _w(pkg_root / 'demucs' / 'separate.py', '''
        import argparse, os
        from demucs.wavhelp import sine
        ap = argparse.ArgumentParser()
        ap.add_argument('-n'); ap.add_argument('--two-stems'); ap.add_argument('-o')
        ap.add_argument('--filename'); ap.add_argument('--repo'); ap.add_argument('track')
        a = ap.parse_args()
        assert a.two_stems == 'vocals' and os.path.isfile(a.track)
        d = os.path.join(a.o, a.n); os.makedirs(d, exist_ok=True)
        sine(os.path.join(d, a.filename.format(stem='vocals', ext='wav')), 3.0, hz=440)
        sine(os.path.join(d, a.filename.format(stem='no_vocals', ext='wav')), 3.0, hz=110)
        print('separated')
    ''')


def make_applio(root):
    _w(root / 'wavhelp.py', WAV_HELPER)
    _w(root / 'core.py', '''
        import argparse, os, shutil, sys
        from wavhelp import sine
        cmd = sys.argv[1]
        ap = argparse.ArgumentParser()
        for opt in ['--input-path','--output-path','--pth-path','--index-path','--pitch','--index-rate',
                    '--protect','--f0-method','--model-name','--dataset-path','--sample-rate','--gpu',
                    '--total-epoch','--save-every-epoch','--batch-size']:
            ap.add_argument(opt)
        a = ap.parse_args(sys.argv[2:])
        logs = os.environ.get('APPLIO_LOGS_DIR') or os.path.join(os.path.dirname(__file__), 'logs')
        if cmd == 'infer':
            assert os.path.isfile(a.input_path) and os.path.isfile(a.pth_path)
            sine(a.output_path, 3.0, sr=40000, ch=1, hz=330)
        elif cmd == 'preprocess':
            assert os.path.isdir(a.dataset_path)
            os.makedirs(os.path.join(logs, a.model_name), exist_ok=True)
        elif cmd == 'extract':
            pass
        elif cmd == 'train':
            open(os.path.join(logs, a.model_name, a.model_name + '_10e_100s.pth'), 'wb').write(b'x')
        elif cmd == 'index':
            open(os.path.join(logs, a.model_name, a.model_name + '.index'), 'wb').write(b'x')
        print(cmd, 'ok')
    ''')
    # RMVPE 음높이 추출기 (커버 멜로디 추출용): 입력이 사인파라고 보고 영점 교차로 주파수 계산
    _w(root / 'rvc' / '__init__.py', '')
    _w(root / 'rvc' / 'lib' / '__init__.py', '')
    _w(root / 'rvc' / 'lib' / 'predictors' / '__init__.py', '')
    _w(root / 'rvc' / 'lib' / 'predictors' / 'RMVPE.py', '''
        import numpy as np
        class RMVPE0Predictor:
            def __init__(self, model_path, device=None):
                assert open(model_path, 'rb').read() == b'rmvpe'
            def infer_from_audio(self, audio, thred=0.03):
                assert audio.ndim == 1
                n = len(audio) // 160 + 1
                out = np.zeros(n, np.float32)
                for i in range(n):
                    seg = audio[max(0, i * 160 - 400):i * 160 + 400]
                    if len(seg) > 10 and np.sqrt(np.mean(seg ** 2)) > 1e-3:
                        z = np.sum(np.abs(np.diff(np.sign(seg))) > 0)
                        out[i] = z / 2 / (len(seg) / 16000)
                return out
    ''')
    (root / 'rvc' / 'models' / 'predictors').mkdir(parents=True, exist_ok=True)
    (root / 'rvc' / 'models' / 'predictors' / 'rmvpe.pt').write_bytes(b'rmvpe')


def make_diffsinger(root, real_templates=None):
    _w(root / 'wavhelp.py', WAV_HELPER)
    _w(root / 'scripts' / 'infer.py', '''
        import argparse, json, os, sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        from wavhelp import sine
        ap = argparse.ArgumentParser()
        ap.add_argument('mode'); ap.add_argument('proj'); ap.add_argument('--exp', required=True)
        ap.add_argument('--predict', action='append'); ap.add_argument('--out'); ap.add_argument('--title')
        ap.add_argument('--key')
        a = ap.parse_args()
        assert os.path.isdir(os.path.join('checkpoints', a.exp)), 'exp missing'
        segs = json.load(open(a.proj, encoding='utf-8'))
        for s in segs:
            ph = s['ph_seq'].split(); du = [float(x) for x in s['ph_dur'].split()]
            nd = [float(x) for x in s['note_dur'].split()]
            assert len(ph) == len(du) and sum(int(x) for x in s['ph_num'].split()) == len(ph)
            assert abs(sum(du) - sum(nd)) < 1e-3
        os.makedirs(a.out, exist_ok=True)
        if a.mode == 'variance':
            if 'energy' in (a.predict or []):
                for s in segs:
                    n = int(round(sum(float(x) for x in s['ph_dur'].split()) / 0.01))
                    s['energy'] = ' '.join(['-20.0'] * n)
                    s['energy_timestep'] = '0.01'
            json.dump(segs, open(os.path.join(a.out, a.title + '.ds'), 'w', encoding='utf-8'))
        else:
            end = max(float(s['offset']) + sum(float(x) for x in s['note_dur'].split()) for s in segs)
            sine(os.path.join(a.out, a.title + '.wav'), end, ch=1)
        print(a.mode, 'ok')
    ''')
    _w(root / 'scripts' / 'binarize.py', 'print("binarize ok")\n')
    _w(root / 'scripts' / 'train.py', 'print("train ok")\n')
    exp = root / 'checkpoints' / 'myexp'
    exp.mkdir(parents=True, exist_ok=True)
    (exp / 'config.yaml').write_text('x: 1\n')
    (exp / 'model_ckpt_steps_1000.ckpt').write_bytes(b'x')
    if real_templates:
        shutil.copytree(real_templates, root / 'configs' / 'templates', dirs_exist_ok=True)
    else:
        _w(root / 'configs' / 'templates' / 'config_acoustic.yaml', '''
            base_config:
              - configs/acoustic.yaml
            dictionaries:
              zh: dictionaries/opencpop-extension.txt
            datasets:
              - raw_data_dir: data/xxx1/raw
                speaker: speaker1
            binary_data_dir: data/xxx/binary
            max_batch_frames: 50000
        ''')


FAKE_MFA = r'''
import sys, os, soundfile as sf
args = sys.argv[1:]
assert args[0] == 'train', args
corpus, dictionary, model = args[1], args[2], args[3]
out = args[args.index('--output_directory') + 1]
os.makedirs(out, exist_ok=True)
d = {}
for line in open(dictionary, encoding='utf-8'):
    w, ph = line.rstrip('\n').split('\t')
    d[w] = ph.split()
def tier(name, ivs, xmax):
    s = f'    item [{name[0]}]:\n        class = "IntervalTier"\n        name = "{name[1]}"\n        xmin = 0\n        xmax = {xmax}\n        intervals: size = {len(ivs)}\n'
    for i, (a, b, t) in enumerate(ivs, 1):
        s += f'        intervals [{i}]:\n            xmin = {a}\n            xmax = {b}\n            text = "{t}"\n'
    return s
for f in os.listdir(corpus):
    if not f.endswith('.lab'):
        continue
    words = open(os.path.join(corpus, f), encoding='utf-8').read().split()
    dur = sf.info(os.path.join(corpus, f[:-4] + '.wav')).duration
    phones = [p for w in words for p in d[w]]
    step = (dur - 0.2) / len(phones)
    ivs = [(0, 0.1, '')] + [(0.1 + i * step, 0.1 + (i + 1) * step, p) for i, p in enumerate(phones)] + [(dur - 0.1, dur, '')]
    tg = 'File type = "ooTextFile"\nObject class = "TextGrid"\n\nxmin = 0\nxmax = %s\ntiers? <exists>\nsize = 2\nitem []:\n' % dur
    tg += tier((1, 'words'), [(0, dur, ' '.join(words))], dur) + tier((2, 'phones'), ivs, dur)
    open(os.path.join(out, f[:-4] + '.TextGrid'), 'w', encoding='utf-8').write(tg)
open(model, 'wb').write(b'x')
print('fake mfa ok')
'''


def make_mfa(folder):
    """실행 파일처럼 부를 수 있는 가짜 mfa (POSIX: 셔뱅 스크립트, Windows: .bat)."""
    import os
    import sys
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / 'fake_mfa.py'
    script.write_text(FAKE_MFA, encoding='utf-8')
    if os.name == 'nt':
        exe = folder / 'mfa.bat'
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding='utf-8')
    else:
        exe = folder / 'mfa'
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding='utf-8')
        exe.chmod(0o755)
    return exe


def make_imagegen(pkg_root, tagger_dir):
    """가짜 이미지 AI 환경: torch·diffusers·transformers (호출 인자를 FAKE_IMAGE_LOG 에 기록) + 작은 진짜 ONNX 태거."""
    _w(pkg_root / 'torch' / '__init__.py', '''
        float16, float32 = 'fp16', 'fp32'
        class cuda:
            @staticmethod
            def is_available():
                return False
        class Generator:
            def __init__(self, device='cpu'):
                self.device = device
            def manual_seed(self, s):
                self.seed = s
                return self
    ''')
    _w(pkg_root / 'transformers' / '__init__.py', '''
        class CLIPVisionModelWithProjection:
            @classmethod
            def from_pretrained(cls, name, subfolder=None, torch_dtype=None):
                assert subfolder == 'models/image_encoder', subfolder
                o = cls(); o.name = name
                return o
    ''')
    _w(pkg_root / 'diffusers' / '__init__.py', '''
        import json, os
        from PIL import Image
        def _log(**kw):
            if not os.environ.get('FAKE_IMAGE_LOG'):
                return
            with open(os.environ['FAKE_IMAGE_LOG'], 'a', encoding='utf-8') as f:
                f.write(json.dumps(kw, ensure_ascii=False, default=str) + '\\n')
        class ControlNetUnionModel:
            @classmethod
            def from_pretrained(cls, name, torch_dtype=None):
                o = cls(); o.name = name
                return o
        class AutoencoderKL(ControlNetUnionModel):
            pass
        class _Out:
            def __init__(self, img):
                self.images = [img]
        class _Pipe:
            img2img = False
            def __init__(self, ck, **kw):
                assert isinstance(kw['controlnet'], ControlNetUnionModel)
                self.ck, self.kw, self.ip = ck, kw, None
                _log(event='load', pipe=type(self).__name__, ck=ck, parts=sorted(kw))
            @classmethod
            def from_single_file(cls, ck, torch_dtype=None, config=None, **kw):
                assert os.path.isfile(ck)
                assert config is None or os.path.isdir(config), config
                _log(event='single_file', config=config)
                return cls(ck, **kw)
            @classmethod
            def from_pretrained(cls, ck, torch_dtype=None, **kw):
                return cls(ck, **kw)
            def load_ip_adapter(self, name, subfolder, weight_name):
                assert 'image_encoder' in self.kw
                assert (subfolder, weight_name) == ('sdxl_models', 'ip-adapter-plus_sdxl_vit-h.safetensors')
                self.ip = name
            def set_ip_adapter_scale(self, s):
                self.ip_scale = s
            def enable_model_cpu_offload(self):
                pass
            def to(self, d):
                return self
            def enable_vae_tiling(self):
                pass
            def __call__(self, prompt, negative_prompt, control_image, control_mode, generator, **kw):
                assert len(control_image) == len(control_mode) == 1 and control_mode[0] in (0, 3)
                if self.img2img:
                    w, h = kw['image'].size
                    assert control_image[0].size == (w, h) and 0 < kw['strength'] < 1
                else:
                    w, h = kw['width'], kw['height']
                    assert control_image[0].size == (w, h) and kw['ip_adapter_image'] is not None and self.ip
                    # 자세 뼈대가 실제로 그려졌는지 (검은 바탕이 아닌 점)
                    assert control_image[0].convert('L').getextrema()[1] > 0
                _log(event='call', mode=control_mode[0], prompt=prompt, size=[w, h], seed=generator.seed,
                     ip_scale=getattr(self, 'ip_scale', None), strength=kw.get('strength'))
                return _Out(Image.new('RGB', (w, h), (200, 120, 80)))
        class StableDiffusionXLControlNetUnionPipeline(_Pipe):
            pass
        class StableDiffusionXLControlNetUnionImg2ImgPipeline(_Pipe):
            img2img = True
    ''')
    # 태거: 입력을 쓰긴 하지만(x*0) 점수는 고정값
    import onnx
    from onnx import TensorProto, helper
    tags = [('general', 9, 0.8), ('sensitive', 9, 0.1), ('long_hair', 0, 0.9), ('red_eyes', 0, 0.6),
            ('standing', 0, 0.8), ('blue_eyes', 0, 0.1), ('^_^', 0, 0.5), ('hatsune_miku', 4, 0.95)]
    import math as _m
    logits = [_m.log(s / (1 - s)) for _, _, s in tags]
    n = len(tags)
    g = helper.make_graph(
        [helper.make_node('ReduceMean', ['input'], ['m'], axes=[1, 2, 3], keepdims=0),
         helper.make_node('Mul', ['m', 'zero'], ['z']),
         helper.make_node('Unsqueeze', ['z', 'ax'], ['z2']),
         helper.make_node('Add', ['z2', 'bias'], ['l']),
         helper.make_node('Sigmoid', ['l'], ['output'])],
        'tagger',
        [helper.make_tensor_value_info('input', TensorProto.FLOAT, [1, 448, 448, 3])],
        [helper.make_tensor_value_info('output', TensorProto.FLOAT, [1, n])],
        [helper.make_tensor('zero', TensorProto.FLOAT, [], [0.0]),
         helper.make_tensor('ax', TensorProto.INT64, [1], [1]),
         helper.make_tensor('bias', TensorProto.FLOAT, [1, n], logits)])
    m = helper.make_model(g, opset_imports=[helper.make_opsetid('', 13)])
    m.ir_version = 8
    tagger_dir.mkdir(parents=True, exist_ok=True)
    onnx.save(m, str(tagger_dir / 'model.onnx'))
    with open(tagger_dir / 'selected_tags.csv', 'w', encoding='utf-8', newline='') as f:
        f.write('tag_id,name,category,count\n')
        for i, (name, cat, _) in enumerate(tags):
            f.write(f'{i},{name},{cat},1\n')
    return tagger_dir
