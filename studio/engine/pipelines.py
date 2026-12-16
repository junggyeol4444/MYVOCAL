"""작업 흐름 (각 AI 도구를 별도 프로세스로 실행).

A. AI 작곡:  ACE-Step 곡 생성 -> Demucs 보컬 분리 -> RVC 내 목소리 변환 -> 반주와 믹스
B. 악보 가창: 악보 -> DiffSinger(.ds) 가창 합성 -> (선택) RVC 변환 -> (선택) 반주와 믹스
   또는     가이드 WAV(OpenUtau 등에서 렌더) -> RVC 변환 -> (선택) 반주와 믹스

도구별 명령어 출처 (각 저장소에서 확인):
- ACE-Step 1.5: docs/en/INFERENCE.md
- Demucs: python -m demucs.separate (--two-stems, -n, -o, --filename)
- Applio: core.py (click 명령 infer/preprocess/extract/train/index)
- DiffSinger(openvpi): scripts/infer.py variance|acoustic, scripts/binarize.py, scripts/train.py
"""
import json
import shutil
from pathlib import Path

import audio
import korean_g2p
import score as score_mod
from jobs import ToolError

import sys

# PyInstaller로 묶은 실행 파일이면 같이 넣은 원본 .py 파일 위치(_MEIPASS)를 사용.
# 러너(runners/*.py)는 각 AI 도구의 python으로 실행되므로 .py 파일 그대로 있어야 함.
ENGINE_DIR = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
RUNNERS = ENGINE_DIR / 'runners'


def _need(settings, tool, keys):
    s = settings.get()[tool]
    for k in keys:
        if not s.get(k):
            raise ToolError(f'설정에서 {tool} {k} 경로를 먼저 지정하세요')
    return s


def _file(path, label):
    p = Path(path)
    if not p.is_file():
        raise ToolError(f'{label} 파일이 없습니다: {path}')
    return p


# ---------------- A-1. 곡 생성 ----------------

def generate_song(job, settings, p, out_dir):
    s = _need(settings, 'acestep', ['python', 'root'])
    out_dir.mkdir(parents=True, exist_ok=True)
    args = {
        'root': s['root'], 'dit_model': s['dit_model'], 'lm_model': s.get('lm_model', ''),
        'lm_backend': s.get('lm_backend', 'pt'), 'offload_to_cpu': s.get('offload_to_cpu', True),
        'device': 'cuda',
        'caption': p.get('caption', ''), 'lyrics': p.get('lyrics', ''),
        'instrumental': bool(p.get('instrumental')),
        'vocal_language': p.get('vocal_language', 'ko'),
        'bpm': p.get('bpm') or None, 'keyscale': p.get('keyscale', ''),
        'duration': float(p.get('duration', 60)), 'seed': int(p.get('seed', -1)),
        'save_dir': str(out_dir / 'acestep'),
        'task': p.get('task', 'text2music'),
        'lora': '', 'lora_scale': float(p.get('lora_scale', 1.0)),
    }
    if p.get('lora'):
        lora = Path(p['lora'])
        if not (lora / 'adapter_config.json').is_file() and not (lora / 'lokr_weights.safetensors').is_file():
            raise ToolError(f'LoRA/LoKr 폴더에 adapter_config.json 또는 lokr_weights.safetensors 가 없습니다: {lora}')
        if not 0 <= args['lora_scale'] <= 1:
            raise ToolError('LoRA 반영 정도는 0~1 사이여야 합니다')
        args['lora'] = str(lora)
    if args['task'] not in ('text2music', 'cover', 'repaint'):
        raise ToolError('작업 종류는 text2music / cover / repaint 중 하나여야 합니다')
    if args['task'] != 'text2music':
        args['src_audio'] = str(_file(p.get('src_audio', ''), '원본 오디오'))
        args['cover_strength'] = float(p.get('cover_strength', 0.8))
        start, end = float(p.get('repaint_start', 0)), float(p.get('repaint_end', -1))
        if args['task'] == 'repaint' and (start < 0 or (end != -1 and end <= start)):
            raise ToolError('다시 만들 구간의 시작·끝 시간이 올바르지 않습니다')
        args['repaint_start'], args['repaint_end'] = start, end
        args['duration'] = -1.0  # 원본 길이를 따름
        if not 0 <= args['cover_strength'] <= 1:
            raise ToolError('원곡 반영 정도는 0~1 사이여야 합니다')
    if len(args['caption']) > 512 or len(args['lyrics']) > 4096:
        raise ToolError('스타일 설명은 512자, 가사는 4096자 이하여야 합니다 (ACE-Step 제한)')
    args_path = out_dir / 'acestep_args.json'
    result_path = out_dir / 'acestep_result.json'
    args_path.write_text(json.dumps(args, ensure_ascii=False), encoding='utf-8')
    env = {'CUDA_VISIBLE_DEVICES': settings.get()['gpu']}
    job.run_tool([s['python'], RUNNERS / 'acestep_runner.py', '--args', args_path,
                  '--result', result_path], cwd=s['root'], env=env)
    res = json.loads(result_path.read_text(encoding='utf-8'))
    src = _file(res['path'], '생성된 곡')
    dst = out_dir / 'song.wav'
    if src.suffix.lower() == '.wav':
        shutil.copyfile(src, dst)
    else:
        data, sr = audio.read(src)
        audio.sf.write(str(dst), data, sr, subtype='PCM_16')
    return {'song': str(dst), 'seed': res.get('seed')}


# ---------------- A-2. 보컬 분리 ----------------

def separate(job, settings, input_path, out_dir):
    s = _need(settings, 'demucs', ['python'])
    _file(input_path, '분리할 오디오')
    out_dir.mkdir(parents=True, exist_ok=True)
    model = s.get('model') or 'htdemucs'
    cmd = [s['python'], '-m', 'demucs.separate', '-n', model, '--two-stems', 'vocals',
           '-o', out_dir, '--filename', '{stem}.{ext}']
    if s.get('repo'):
        cmd += ['--repo', s['repo']]
    cmd.append(input_path)
    env = {'CUDA_VISIBLE_DEVICES': settings.get()['gpu']}
    job.run_tool(cmd, env=env)
    vocals = out_dir / model / 'vocals.wav'
    rest = out_dir / model / 'no_vocals.wav'
    _file(vocals, 'Demucs 보컬')
    _file(rest, 'Demucs 반주')
    return {'vocals': str(vocals), 'accompaniment': str(rest)}


# ---------------- 목소리 변환 (RVC / Applio) ----------------

def _applio_env(settings):
    s = settings.get()
    env = {'CUDA_VISIBLE_DEVICES': s['gpu']}
    if s['applio'].get('logs_dir'):
        env['APPLIO_LOGS_DIR'] = s['applio']['logs_dir']
    return env


def applio_logs_dir(settings):
    s = settings.get()['applio']
    if s.get('logs_dir'):
        return Path(s['logs_dir'])
    if s.get('root'):
        return Path(s['root']) / 'logs'
    return None


def list_voice_models(settings):
    """Applio logs 폴더에서 학습된 모델(.pth)과 인덱스(.index) 찾기."""
    logs = applio_logs_dir(settings)
    models = []
    if not logs or not logs.is_dir():
        return models
    for d in sorted(p for p in logs.iterdir() if p.is_dir()):
        pths = sorted(d.glob('*.pth'), key=lambda p: p.stat().st_mtime)
        pths = [p for p in pths if not p.name.startswith(('G_', 'D_'))]  # 학습 중간 파일 제외
        if not pths:
            continue
        idx = sorted(d.glob('*.index'), key=lambda p: p.stat().st_mtime)
        models.append({'name': d.name, 'pth': str(pths[-1]),
                       'index': str(idx[-1]) if idx else '',
                       'all_pth': [str(p) for p in pths]})
    return models


def convert_voice(job, settings, input_path, voice, out_path, pitch=0, index_rate=0.5,
                  protect=0.33, f0_method='rmvpe'):
    s = _need(settings, 'applio', ['python', 'root'])
    _file(input_path, '변환할 보컬')
    _file(voice.get('pth', ''), '목소리 모델(.pth)')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [s['python'], 'core.py', 'infer',
           '--input-path', input_path, '--output-path', out_path,
           '--pth-path', voice['pth'], '--index-path', voice.get('index', ''),
           '--pitch', int(pitch), '--index-rate', float(index_rate if voice.get('index') else 0),
           '--protect', float(protect), '--f0-method', f0_method]
    job.run_tool(cmd, cwd=s['root'], env=_applio_env(settings))
    _file(out_path, '변환된 보컬')
    return str(out_path)


def train_voice(job, settings, p, steps_offset=0, steps_total=4):
    s = _need(settings, 'applio', ['python', 'root'])
    name = str(p['name']).strip()
    if not name or not all(c.isalnum() or c in '-_' for c in name):
        raise ToolError('모델 이름은 영문/숫자/-/_ 만 사용하세요')
    dataset = Path(p['dataset'])
    wavs = [f for f in dataset.glob('*') if f.suffix.lower() in ('.wav', '.flac', '.mp3')] \
        if dataset.is_dir() else []
    if not wavs:
        raise ToolError(f'학습용 녹음 파일이 없습니다: {dataset}')
    sr = str(p.get('sample_rate', '40000'))
    gpu = settings.get()['gpu']
    env = _applio_env(settings)
    py, root = s['python'], s['root']
    job.set_step(steps_offset + 0, steps_total, '녹음 전처리')
    job.run_tool([py, 'core.py', 'preprocess', '--model-name', name, '--dataset-path', dataset,
                  '--sample-rate', sr], cwd=root, env=env)
    job.set_step(steps_offset + 1, steps_total, '음높이·특징 추출')
    job.run_tool([py, 'core.py', 'extract', '--model-name', name, '--sample-rate', sr,
                  '--f0-method', 'rmvpe', '--gpu', gpu], cwd=root, env=env)
    job.set_step(steps_offset + 2, steps_total, '학습 (시간이 오래 걸립니다)')
    job.run_tool([py, 'core.py', 'train', '--model-name', name, '--sample-rate', sr,
                  '--total-epoch', int(p.get('epochs', 200)),
                  '--save-every-epoch', int(p.get('save_every', 10)),
                  '--batch-size', int(p.get('batch_size', 4)), '--gpu', gpu], cwd=root, env=env)
    job.set_step(steps_offset + 3, steps_total, '검색 인덱스 생성')
    job.run_tool([py, 'core.py', 'index', '--model-name', name], cwd=root, env=env)
    models = [m for m in list_voice_models(settings) if m['name'] == name]
    if not models:
        raise ToolError('학습은 끝났지만 .pth 모델 파일을 찾지 못했습니다')
    return models[0]


# ---------------- B. DiffSinger 가창 ----------------

def _newest(folder, pattern, after):
    files = [f for f in Path(folder).glob(pattern) if f.stat().st_mtime >= after - 1]
    return max(files, key=lambda f: f.stat().st_mtime) if files else None


def _ds_hparams(root, exp):
    """DiffSinger 체크포인트 폴더의 config.yaml (없거나 읽을 수 없으면 {})."""
    import yaml
    path = Path(root) / 'checkpoints' / str(exp) / 'config.yaml'
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def render_diffsinger(job, settings, score_data, out_dir, acoustic_exp, variance_exp='',
                      key_shift=0, steps_info=(0, 3)):
    import time
    s = _need(settings, 'diffsinger', ['python', 'root'])
    if not acoustic_exp:
        raise ToolError('DiffSinger acoustic 모델(checkpoints 아래 폴더 이름)을 선택하세요')
    out_dir.mkdir(parents=True, exist_ok=True)
    ds = score_mod.score_to_ds(score_data)
    ds_path = out_dir / 'score.ds'
    ds_path.write_text(json.dumps(ds, ensure_ascii=False, indent=1), encoding='utf-8')
    env = {'CUDA_VISIBLE_DEVICES': settings.get()['gpu']}
    py, root = s['python'], s['root']
    i0, total = steps_info
    if variance_exp:
        job.set_step(i0, total, 'DiffSinger 음소 길이·음높이 예측 (variance)')
        start = time.time()
        vdir = out_dir / 'variance'
        # energy 등은 모델이 예측하도록 학습된 경우에만 예측되고, 아니면 DiffSinger가 무시함
        job.run_tool([py, 'scripts/infer.py', 'variance', ds_path, '--exp', variance_exp,
                      '--predict', 'dur', '--predict', 'pitch', '--predict', 'energy', '--predict', 'breathiness',
                      '--predict', 'voicing', '--predict', 'tension', '--out', vdir, '--title', 'score'],
                     cwd=root, env=env)
        predicted = _newest(vdir, '*.ds', start)
        if not predicted:
            raise ToolError('variance 결과 .ds 파일을 찾지 못했습니다')
        # 예측된 음높이에 사용자 음높이 곡선·비브라토를 더함
        pred_ds = json.loads(predicted.read_text(encoding='utf-8'))
        pred_ds = score_mod.apply_pitch_curves(pred_ds, score_data)
        pred_ds, applied = score_mod.apply_variance_curves(pred_ds, score_data)
        wanted = [n for n in score_mod.VARIANCE_NAMES if (score_data.get('curves') or {}).get(n)]
        missing = [n for n in wanted if n not in applied]
        if applied:
            job.log('곡선 적용: ' + ', '.join(applied))
        if missing:
            job.log('variance 모델이 예측하지 않아 적용하지 못한 곡선: ' + ', '.join(missing))
        ds_path = out_dir / 'score_final.ds'
        ds_path.write_text(json.dumps(pred_ds, ensure_ascii=False, indent=1), encoding='utf-8')
    # gender·velocity 곡선 (acoustic 모델이 key shift / speed 입력을 받을 때)
    cur = json.loads(ds_path.read_text(encoding='utf-8'))
    cur, gv_applied, gv_unused = score_mod.apply_gender_velocity(cur, score_data, _ds_hparams(root, acoustic_exp))
    if gv_applied:
        job.log('곡선 적용: ' + ', '.join(gv_applied))
        ds_path = out_dir / 'score_final.ds'
        ds_path.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding='utf-8')
    if gv_unused:
        job.log('acoustic 모델이 입력으로 받지 않아 쓰지 않은 곡선: ' + ', '.join(gv_unused))
    job.set_step(i0 + 1, total, 'DiffSinger 가창 합성 (acoustic)')
    start = time.time()
    adir = out_dir / 'acoustic'
    cmd = [py, 'scripts/infer.py', 'acoustic', ds_path, '--exp', acoustic_exp,
           '--out', adir, '--title', 'vocal']
    if key_shift:
        cmd += ['--key', int(key_shift)]
    job.run_tool(cmd, cwd=root, env=env)
    wav = _newest(adir, '*.wav', start)
    if not wav:
        raise ToolError('DiffSinger 결과 WAV를 찾지 못했습니다')
    return str(wav)


def render_onnx(job, settings, score_data, out_dir, voicebank, speaker='', key_shift=0, steps=20,
                use_dur=True, use_pitch=True):
    """OpenUtau DiffSinger ONNX 보이스뱅크 렌더 (onnxruntime 환경에서 별도 프로세스 실행)."""
    s = _need(settings, 'onnx', ['python'])
    if not voicebank or not (Path(voicebank) / 'dsconfig.yaml').is_file():
        raise ToolError('보이스뱅크 폴더(dsconfig.yaml 이 있는 폴더)를 선택하세요')
    # 형태소 분석기는 엔진에만 있으므로 발음을 여기서 미리 계산해 넘김
    score_data = score_mod.resolve_pronunciation(score_data)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / 'vocal.wav'
    args = {'engine_dir': str(ENGINE_DIR), 'voicebank': str(voicebank), 'vocoder': s.get('vocoder', ''),
            'speaker': speaker, 'device': s.get('device', 'cuda'), 'score': score_data,
            'steps': int(steps), 'key_shift': int(key_shift), 'out': str(out),
            'use_dur': bool(use_dur), 'use_pitch': bool(use_pitch)}
    args_path = out_dir / 'onnx_args.json'
    args_path.write_text(json.dumps(args, ensure_ascii=False), encoding='utf-8')
    job.run_tool([s['python'], RUNNERS / 'onnx_runner.py', '--args', args_path],
                 env={'CUDA_VISIBLE_DEVICES': settings.get()['gpu']})
    return str(_file(out, 'ONNX 렌더 결과'))


def list_diffsinger_exps(settings):
    root = settings.get()['diffsinger'].get('root')
    ck = Path(root) / 'checkpoints' if root else None
    if not ck or not ck.is_dir():
        return []
    out = []
    for d in sorted(p for p in ck.iterdir() if p.is_dir()):
        if (d / 'config.yaml').is_file() and list(d.glob('*.ckpt')):
            out.append(d.name)
    return out


def make_diffsinger_config(settings, p, out_dir):
    """한국어 사전 + 학습 설정 파일 생성 (DiffSinger 템플릿 기반)."""
    import yaml
    s = _need(settings, 'diffsinger', ['root'])
    kind = p.get('kind', 'acoustic')
    if kind not in ('acoustic', 'variance'):
        raise ToolError('kind는 acoustic 또는 variance')
    raw = Path(p['raw_dir'])
    if not (raw / 'transcriptions.csv').is_file() or not (raw / 'wavs').is_dir():
        raise ToolError('데이터셋 폴더에 wavs/ 와 transcriptions.csv 가 있어야 합니다 '
                        '(MakeDiffSinger 등으로 음소 라벨링 필요)')
    root = Path(s['root'])
    template = root / 'configs' / 'templates' / f'config_{kind}.yaml'
    cfg = yaml.safe_load(_file(template, 'DiffSinger 템플릿').read_text(encoding='utf-8'))
    out_dir.mkdir(parents=True, exist_ok=True)
    dict_path = out_dir / 'korean-dict.txt'
    dict_path.write_text(korean_g2p.build_dictionary_text(), encoding='utf-8')
    cfg['base_config'] = [str(root / 'configs' / f'{kind}.yaml')]
    cfg['dictionaries'] = {'ko': str(dict_path)}
    cfg['extra_phonemes'] = []
    cfg['merged_phoneme_groups'] = []
    wav_names = sorted(f.stem for f in (raw / 'wavs').glob('*.wav'))
    cfg['datasets'] = [{
        'raw_data_dir': str(raw), 'speaker': p.get('speaker', 'me'), 'spk_id': 0,
        'language': 'ko', 'test_prefixes': wav_names[:3],
    }]
    cfg['binary_data_dir'] = str(out_dir / f'binary_{kind}')
    cfg['use_lang_id'] = False
    cfg['num_lang'] = 1
    cfg['use_spk_id'] = False
    cfg['num_spk'] = 1
    path = out_dir / f'config_{kind}.yaml'
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding='utf-8')
    return {'config': str(path), 'dictionary': str(dict_path)}


def train_diffsinger(job, settings, p):
    s = _need(settings, 'diffsinger', ['python', 'root'])
    cfg = _file(p['config'], 'DiffSinger 설정')
    exp = str(p['exp_name']).strip()
    if not exp or not all(c.isalnum() or c in '-_' for c in exp):
        raise ToolError('실험 이름은 영문/숫자/-/_ 만 사용하세요')
    env = {'CUDA_VISIBLE_DEVICES': settings.get()['gpu']}
    job.set_step(0, 2, '데이터 변환 (binarize)')
    job.run_tool([s['python'], 'scripts/binarize.py', '--config', cfg], cwd=s['root'], env=env)
    job.set_step(1, 2, '학습 (중단하려면 취소, 체크포인트는 checkpoints/ 에 저장)')
    job.run_tool([s['python'], 'scripts/train.py', '--config', cfg, '--exp_name', exp, '--reset'],
                 cwd=s['root'], env=env)
    return {'exp': exp}


# ---------------- 자동 라벨링 (MFA) ----------------

def autolabel(job, settings, dataset, work_dir, rules=True, jobs=2):
    import labeling
    s = _need(settings, 'mfa', ['command'])
    work_dir = Path(work_dir)
    job.set_step(0, 3, 'MFA 코퍼스 준비 (가사 -> 음절, 16kHz 변환)')
    prep = labeling.prepare_corpus(dataset, work_dir / 'corpus', rules)
    if prep['missing_lyrics']:
        job.log('가사가 없어 제외된 파일: ' + ', '.join(prep['missing_lyrics']))
    job.set_step(1, 3, 'MFA 학습·정렬 (녹음 양에 따라 오래 걸림)')
    aligned = work_dir / 'aligned'
    job.run_tool(labeling.mfa_command(s['command'], work_dir / 'corpus', prep['dictionary'],
                                      work_dir / 'mfa_model.zip', aligned, jobs))
    job.set_step(2, 3, 'transcriptions.csv 만들기 (음높이 추정 포함)')
    res = labeling.build_dataset(dataset, aligned, work_dir / 'raw')
    if res['failed']:
        job.log('정렬 결과가 없어 제외된 파일: ' + ', '.join(res['failed']))
    res['folder'] = str(work_dir)
    return res


# ---------------- ACE-Step LoRA (곡 스타일 학습) ----------------
AUDIO_EXT = ('.wav', '.mp3', '.flac', '.ogg', '.opus')


def build_lora_dataset(folder, out_json, default_caption='', language='ko'):
    """곡 폴더 -> Side-Step 데이터셋 JSON (docs/sidestep/Dataset Preparation.md 의 필드)."""
    folder = Path(folder)
    samples = []
    for f in sorted(folder.iterdir()):
        if f.suffix.lower() not in AUDIO_EXT:
            continue
        item = {'audio_path': str(f.resolve())}
        meta = f.with_suffix('.json')
        if meta.is_file():
            try:
                extra = json.loads(meta.read_text(encoding='utf-8'))
                for key in ('caption', 'genre', 'bpm', 'keyscale', 'timesignature', 'language'):
                    if key in extra:
                        item[key] = extra[key]
            except ValueError:
                pass
        cap = f.with_suffix('.caption.txt')
        if cap.is_file():
            item['caption'] = cap.read_text(encoding='utf-8').strip()
        if not item.get('caption') and default_caption:
            item['caption'] = default_caption
        lyr = next((p for p in (folder / (f.stem + '.lyrics.txt'), f.with_suffix('.txt')) if p.is_file()), None)
        if lyr is not None and lyr.read_text(encoding='utf-8').strip():
            item['lyrics'] = lyr.read_text(encoding='utf-8').strip()
            item['is_instrumental'] = False
            item.setdefault('language', language)
        samples.append(item)
    if not samples:
        raise ToolError(f'곡 파일이 없습니다 ({", ".join(AUDIO_EXT)}): {folder}')
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(samples, ensure_ascii=False, indent=1), encoding='utf-8')
    return samples


def list_loras(lora_root):
    out = []
    root = Path(lora_root)
    if root.is_dir():
        for d in sorted(p for p in root.iterdir() if p.is_dir()):
            final = d / 'output' / 'final'
            if (final / 'adapter_config.json').is_file():
                out.append({'name': d.name, 'path': str(final), 'type': 'lora'})
            elif (final / 'lokr_weights.safetensors').is_file():
                out.append({'name': d.name, 'path': str(final), 'type': 'lokr'})
    return out


def train_lora(job, settings, p, lora_root):
    """Side-Step(ACE-Step 1.5 train.py fixed): 전처리 -> 학습. 결과: <이름>/output/final/"""
    s = _need(settings, 'acestep', ['python', 'root'])
    name = str(p.get('name', '')).strip()
    if not name or not all(c.isalnum() or c in '-_' for c in name):
        raise ToolError('LoRA 이름은 영문/숫자/-/_ 만 사용하세요')
    work = Path(lora_root) / name
    work.mkdir(parents=True, exist_ok=True)
    variant = {'acestep-v15-turbo': 'turbo', 'acestep-v15-base': 'base', 'acestep-v15-sft': 'sft',
               'acestep-v15-xl-turbo': 'xl_turbo', 'acestep-v15-xl-base': 'xl_base',
               'acestep-v15-xl-sft': 'xl_sft'}.get(s['dit_model'], s['dit_model'])
    ck = str(Path(s['root']) / 'checkpoints')
    env = {'CUDA_VISIBLE_DEVICES': settings.get()['gpu']}
    job.set_step(0, 3, '곡 목록·가사 정리')
    samples = build_lora_dataset(p['folder'], work / 'dataset.json', p.get('caption', ''), p.get('language', 'ko'))
    job.log(f'곡 {len(samples)}개')
    job.set_step(1, 3, '전처리 (곡을 학습용 텐서로 변환)')
    job.run_tool([s['python'], 'train.py', 'fixed', '--checkpoint-dir', ck, '--model-variant', variant,
                  '--preprocess', '--audio-dir', p['folder'], '--dataset-json', work / 'dataset.json',
                  '--tensor-output', work / 'tensors'], cwd=s['root'], env=env)
    job.set_step(2, 3, 'LoRA 학습 (오래 걸림)')
    adapter = p.get('adapter', 'lora')
    if adapter not in ('lora', 'lokr'):
        raise ToolError('학습 방식은 lora 또는 lokr')
    cmd = [s['python'], 'train.py', 'fixed', '--checkpoint-dir', ck, '--model-variant', variant,
           '--dataset-dir', work / 'tensors', '--output-dir', work / 'output',
           '--epochs', int(p.get('epochs', 100)), '--adapter-type', adapter]
    if adapter == 'lora':
        cmd += ['--rank', int(p.get('rank', 16))]
    else:
        # Side-Step 기본값: linear dim 64, alpha 128
        cmd += ['--lokr-linear-dim', int(p.get('lokr_dim', 64)), '--lokr-linear-alpha', int(p.get('lokr_alpha', 128))]
    cmd += ['--save-every', int(p.get('save_every', 10)), '--batch-size', 1,
            '--gradient-accumulation', int(p.get('grad_accum', 4)),
            '--optimizer-type', p.get('optimizer', 'adamw8bit')]
    if p.get('offload_encoder', True):
        cmd.append('--offload-encoder')
    job.run_tool(cmd, cwd=s['root'], env=env)
    final = work / 'output' / 'final'
    expect = 'adapter_config.json' if adapter == 'lora' else 'lokr_weights.safetensors'
    if not (final / expect).is_file():
        raise ToolError(f'학습은 끝났지만 output/final/{expect} 을 찾지 못했습니다')
    return {'name': name, 'path': str(final), 'folder': str(work), 'type': adapter}


# ---------------- 커버 B: 멜로디 추출 ----------------

def extract_melody(job, settings, vocals, out_dir, lyrics='', bpm=120.0, f0_method='rmvpe', transpose_semis=0):
    """보컬 WAV -> 멜로디 악보(JSON·MIDI). f0_method: rmvpe(Applio 환경) / yin(엔진 안)."""
    import numpy as np
    import melody
    out_dir.mkdir(parents=True, exist_ok=True)
    y = melody.load_mono(str(_file(vocals, '보컬')))
    if not len(y):
        raise ToolError('보컬 파일이 비어 있습니다')
    if f0_method == 'rmvpe':
        s = _need(settings, 'applio', ['python', 'root'])
        wav16 = out_dir / 'vocals_16k.wav'
        audio.sf.write(str(wav16), y.astype('float32'), melody.SR, subtype='FLOAT')
        f0_path = out_dir / 'f0.npy'
        job.run_tool([s['python'], RUNNERS / 'rmvpe_runner.py', '--wav', wav16, '--out', f0_path],
                     cwd=s['root'], env=_applio_env(settings))
        f0 = np.load(str(_file(f0_path, 'RMVPE 음높이 결과')))
    elif f0_method == 'yin':
        job.log('YIN 음높이 추출 (엔진 안에서 계산)')
        f0, _ = melody.yin_f0(y)
    else:
        raise ToolError('음높이 추출 방식은 rmvpe 또는 yin')
    db = melody.frame_rms_db(y, len(f0))
    try:
        res = melody.extract(f0, db, lyrics, float(bpm or 120), int(transpose_semis or 0))
    except melody.MelodyError as exc:
        raise ToolError(str(exc)) from exc
    try:
        score_mod.validate_score(res['score'])
    except ValueError as exc:
        raise ToolError(f'추출한 악보가 올바르지 않습니다: {exc}') from exc
    score_path = out_dir / 'melody_score.json'
    score_path.write_text(json.dumps(res['score'], ensure_ascii=False, indent=1), encoding='utf-8')
    midi_path = out_dir / 'melody.mid'
    midi_path.write_bytes(score_mod.score_to_midi_bytes(res['score']))
    for w in res['warnings']:
        job.log('알림: ' + w)
    return {'score': res['score'], 'score_path': str(score_path), 'midi': str(midi_path),
            'notes': res['notes'], 'warnings': res['warnings']}


# ---------------- 뮤비 그림 (이미지 AI) ----------------

IMAGE_EXT = ('.png', '.jpg', '.jpeg', '.webp', '.bmp')

# 그림 분석 태그 중 자세·구도·배경처럼 "캐릭터 생김새"가 아닌 것 (여러 자세로 다시 그릴 때 빼야 하는 것)
NON_IDENTITY_TAGS = {
    'solo', '1girl', '1boy', 'standing', 'sitting', 'looking at viewer', 'full body', 'upper body', 'cowboy shot',
    'portrait', 'simple background', 'white background', 'grey background', 'outdoors', 'indoors', 'smile',
    'open mouth', 'closed mouth', 'arms up', 'arm up', 'hand up', 'holding', 'from side', 'from behind', 'from above',
    'from below', 'closed eyes', 'one eye closed', 'v', 'walking', 'running', 'lying', 'sky', 'cloud', 'day', 'night',
    'blurry', 'blurry background', 'depth of field', 'signature', 'watermark', 'english text', 'text', 'twitter username',
}


def _image_settings(settings):
    return _need(settings, 'imagegen', ['python', 'checkpoint'])


def _run_image(job, settings, args, out_dir, need_model=True):
    s = _image_settings(settings) if need_model else _need(settings, 'imagegen', ['python'])
    out_dir.mkdir(parents=True, exist_ok=True)
    full = {'engine_dir': str(ENGINE_DIR), 'checkpoint': s.get('checkpoint', ''), 'config': s.get('config', ''),
            'controlnet': s.get('controlnet', ''),
            'ip_adapter': s.get('ip_adapter', ''), 'vae': s.get('vae', ''), 'tagger': s.get('tagger', ''),
            'device': s.get('device', 'cuda'), 'offload': s.get('offload', True),
            'result': str(out_dir / 'result.json'), **args}
    path = out_dir / f'image_args_{args["mode"]}.json'
    path.write_text(json.dumps(full, ensure_ascii=False), encoding='utf-8')
    job.run_tool([s['python'], RUNNERS / 'image_runner.py', '--args', path],
                 env={'CUDA_VISIBLE_DEVICES': settings.get()['gpu']})
    res = json.loads(_file(out_dir / 'result.json', '그림 작업 결과').read_text(encoding='utf-8'))
    for p in res.get('images', []):
        _file(p, '만든 그림')
    return res


def _image_file(path, label):
    f = _file(path, label)
    if f.suffix.lower() not in IMAGE_EXT:
        raise ToolError(f'{label}은(는) 그림 파일이어야 합니다 ({", ".join(IMAGE_EXT)})')
    return f


def analyze_image(job, settings, image, out_dir):
    """그림 분석 -> {'general': [(태그, 점수)], 'character': [...], 'rating': {...}, 'prompt': 생김새 태그 문장}"""
    _image_file(image, '분석할 그림')
    res = _run_image(job, settings, {'mode': 'analyze', 'image': str(image)}, out_dir, need_model=False)
    looks = [t for t, _ in res.get('character', [])] + [t for t, _ in res.get('general', []) if t not in NON_IDENTITY_TAGS]
    res['prompt'] = ', '.join(looks[:40])
    return res


def stylize_photos(job, settings, images, out_dir, p):
    """사람 사진 -> 그림 (윤곽 유지)."""
    if not images:
        raise ToolError('그림으로 바꿀 사진을 고르세요')
    for i in images:
        _image_file(i, '사진')
    strength = float(p.get('strength', 0.65))
    if not 0.2 <= strength <= 0.95:
        raise ToolError('바꾸는 정도는 0.2~0.95')
    return _run_image(job, settings, {
        'mode': 'stylize', 'images': [str(i) for i in images], 'style': p.get('style', ''), 'prompt': p.get('prompt', ''),
        'negative': p.get('negative', ''), 'strength': strength, 'steps': int(p.get('steps', 30)),
        'cfg': float(p.get('cfg', 6.0)), 'seed': int(p.get('seed', -1)), 'out_dir': str(out_dir)}, out_dir)


MV_SIZES = {'16:9': (1344, 768), '9:16': (768, 1344), '1:1': (1024, 1024)}


def check_draw(p):
    """자세 그리기 요청 검사 -> (자세 목록, (가로, 세로), 닮은 정도)"""
    import poses
    items = p.get('poses') or []
    if not isinstance(items, list) or not items:
        raise ToolError('그릴 자세를 하나 이상 고르세요')
    if len(items) > 40:
        raise ToolError('자세는 한 번에 40개까지')
    for it in items:
        if not isinstance(it, dict) or it.get('key') not in poses.POSES:
            raise ToolError(f'알 수 없는 자세: {it.get("key") if isinstance(it, dict) else it}')
    size = p.get('size', '16:9')
    if size not in MV_SIZES:
        raise ToolError('화면 비율은 16:9, 9:16, 1:1')
    try:
        ip_scale = float(p.get('ip_scale', 0.7))
    except (TypeError, ValueError):
        raise ToolError('그림 닮은 정도는 0~1') from None
    if not 0 <= ip_scale <= 1:
        raise ToolError('그림 닮은 정도는 0~1')
    return items, MV_SIZES[size], ip_scale


def draw_poses(job, settings, reference, out_dir, p):
    """캐릭터 그림 -> 여러 자세 그림. p['poses'] = [{'key','closeup','place','scene'}]"""
    _image_file(reference, '캐릭터 그림')
    items, (w, h), ip_scale = check_draw(p)
    return _run_image(job, settings, {
        'mode': 'poses', 'reference': str(reference), 'poses': items, 'style': p.get('style', ''),
        'prompt': p.get('prompt', ''), 'scene': p.get('scene', ''), 'negative': p.get('negative', ''),
        'ip_scale': ip_scale, 'width': w, 'height': h, 'steps': int(p.get('steps', 30)), 'cfg': float(p.get('cfg', 6.0)),
        'seed': int(p.get('seed', -1)), 'out_dir': str(out_dir)}, out_dir)


# ---------------- 뮤비 영상 ----------------

def audio_duration(path):
    data, sr = audio.read(str(_file(path, '노래')))
    return len(data) / float(sr)


def vocal_phrases(job, settings, song, out_dir, f0_method='rmvpe', separate_first=True):
    """노래 -> 보컬 소절 [(시작, 끝)] (Demucs 분리 → 음높이 → 음표 → 소절)."""
    import melody
    vocals = song
    if separate_first:
        vocals = separate(job, settings, song, out_dir / 'stems')['vocals']
    y = melody.load_mono(vocals)
    if f0_method == 'rmvpe':
        s = _need(settings, 'applio', ['python', 'root'])
        wav16 = out_dir / 'vocals_16k.wav'
        audio.sf.write(str(wav16), y.astype('float32'), melody.SR, subtype='FLOAT')
        job.run_tool([s['python'], RUNNERS / 'rmvpe_runner.py', '--wav', wav16, '--out', out_dir / 'f0.npy'],
                     cwd=s['root'], env=_applio_env(settings))
        import numpy as np
        f0 = np.load(str(_file(out_dir / 'f0.npy', 'RMVPE 음높이 결과')))
    else:
        f0, _ = melody.yin_f0(y)
    notes = melody.segment_notes(f0, melody.frame_rms_db(y, len(f0)))
    return [(g[0]['start'], g[-1]['end']) for g in melody.phrases_of(notes)]


def lyric_timing(job, settings, p, out_dir):
    """가사 줄 시간 -> {'lines': [{'start','end','text'}], 'lrc', 'phrases'}"""
    import mv_video
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = p.get('timing', 'auto')
    if mode == 'lrc':
        lines = mv_video.parse_lrc(p.get('lrc', ''))
        if not lines:
            raise ToolError('LRC 가사에서 [분:초] 시간이 있는 줄을 찾지 못했습니다')
        phrases = []
    else:
        text_lines = mv_video.lyric_lines(p.get('lyrics', ''))
        if not text_lines:
            raise ToolError('가사를 넣으세요')
        if mode == 'auto':
            phrases = vocal_phrases(job, settings, p['audio'], out_dir, p.get('f0_method', 'rmvpe'),
                                    p.get('separate', True))
        elif mode == 'even':
            dur = audio_duration(p['audio'])
            phrases = [(min(5.0, dur * 0.05), max(dur - 5.0, dur * 0.95))]
        else:
            raise ToolError('가사 시간 방식은 auto, even, lrc')
        try:
            lines = mv_video.lyric_times(text_lines, phrases)
        except mv_video.VideoError as exc:
            raise ToolError(str(exc)) from exc
        if mode == 'auto' and len(phrases) != len(text_lines):
            job.log(f'알림: 가사 {len(text_lines)}줄, 찾은 소절 {len(phrases)}개 — 글자 수 비율로 나눴으니 시간을 확인하세요')
    lrc = out_dir / 'lyrics.lrc'
    lrc.write_text(mv_video.to_lrc(lines), encoding='utf-8')
    return {'lines': lines, 'lrc': str(lrc), 'phrases': [[round(a, 3), round(b, 3)] for a, b in phrases]}


def check_video(p):
    import mv_video
    _file(p.get('audio', ''), '노래')
    imgs = p.get('images') or []
    if not imgs:
        raise ToolError('영상에 넣을 그림을 한 장 이상 고르세요')
    if len(imgs) > 200:
        raise ToolError('그림은 200장까지')
    for i in imgs:
        _image_file(i, '그림')
    if p.get('size', '16:9') not in mv_video.SIZES:
        raise ToolError('화면 비율은 16:9, 9:16, 1:1')
    if p.get('position', 'bottom') not in ('bottom', 'middle', 'top'):
        raise ToolError('가사 위치는 bottom, middle, top')
    for key in ('color', 'outline', 'wave_color'):
        if p.get(key):
            try:
                mv_video._hex(p[key])
            except mv_video.VideoError as exc:
                raise ToolError(str(exc)) from exc
    if p.get('per_image') not in (None, '', 0) and float(p['per_image']) < 2:
        raise ToolError('그림 한 장 시간은 2초 이상')


def make_video(job, settings, p, out_dir):
    import mv_video
    ff = _need(settings, 'ffmpeg', ['command'])['command']
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = audio_duration(p['audio'])
    size = mv_video.SIZES[p.get('size', '16:9')]
    try:
        lines = mv_video.check_lines(p.get('lines') or [], dur)
        plan = mv_video.schedule(len(p['images']), dur, lines, p.get('per_image') or None)
        ass = None
        if lines or p.get('title') or p.get('artist'):
            ass = 'lyrics.ass'
            (out_dir / ass).write_text(mv_video.build_ass(
                lines, size, p.get('title', ''), p.get('artist', ''), p.get('font') or 'Malgun Gothic',
                p.get('color') or '#FFFFFF', p.get('outline') or '#000000', p.get('position', 'bottom'),
                float(p.get('font_scale', 1.0))), encoding='utf-8')
        out = out_dir / 'mv.mp4'
        cmd = mv_video.build_command(ff, p['images'], p['audio'], plan, size, ass, bool(p.get('wave')),
                                     p.get('wave_color') or '#FFFFFF', out.name, dur, int(p.get('crf', 20)),
                                     p.get('preset', 'medium'))
    except mv_video.VideoError as exc:
        raise ToolError(str(exc)) from exc
    if lines:
        (out_dir / 'lyrics.lrc').write_text(mv_video.to_lrc(lines), encoding='utf-8')
    job.log(f'장면 {len(plan)}개, 가사 {len(lines)}줄, {dur:.1f}초')
    job.run_tool(cmd, cwd=out_dir)
    return {'video': str(_file(out, '뮤비 영상')), 'scenes': len(plan), 'duration': round(dur, 3)}
