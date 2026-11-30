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
        class AceStepHandler:
            def initialize_service(self, project_root, config_path, device='auto', **kw):
                return ('ok', True)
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
            json.dump({'params': params.__dict__, 'config': config.__dict__, 'llm': llm is not None},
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
