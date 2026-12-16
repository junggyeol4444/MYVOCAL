"""설정 저장/불러오기와 외부 도구 경로 확인."""
import copy
import json
import shutil
from pathlib import Path

DEFAULTS = {
    'gpu': '0',
    'acestep': {
        'python': '',            # ACE-Step 1.5 가상환경의 python 실행 파일
        'root': '',              # ACE-Step-1.5 저장소 폴더 (checkpoints/ 포함)
        'dit_model': 'acestep-v15-turbo',
        'lm_model': 'acestep-5Hz-lm-0.6B',   # 비우면 LM 없이(DiT만) 생성
        'lm_backend': 'pt',
        'offload_to_cpu': True,
    },
    'demucs': {
        'python': '',            # demucs 패키지가 설치된 python
        'model': 'htdemucs',
        'repo': '',              # 로컬 가중치 폴더 (비우면 demucs 기본 동작)
    },
    'applio': {
        'python': '',            # Applio 환경의 python
        'root': '',              # Applio 폴더 (core.py 포함)
        'logs_dir': '',          # 비우면 Applio 기본 logs 폴더
    },
    'diffsinger': {
        'python': '',            # DiffSinger 환경의 python
        'root': '',              # DiffSinger 저장소 폴더 (scripts/infer.py 포함)
    },
    'onnx': {
        'python': '',            # onnxruntime이 설치된 python (OpenUtau 보이스뱅크 렌더용)
        'vocoder': '',           # 보코더 폴더 (보이스뱅크에 dsvocoder/ 가 없을 때)
        'device': 'cuda',        # cuda / dml / cpu
    },
    'mfa': {
        'command': '',           # Montreal Forced Aligner 실행 파일 (mfa 또는 mfa.exe)
    },
    'imagegen': {
        'python': '',            # 이미지 AI 환경 python (torch, diffusers, transformers, onnxruntime)
        'checkpoint': '',        # SDXL 체크포인트 (.safetensors 파일 또는 diffusers 폴더/이름) — 애니·일러스트 모델 권장
        'config': '',            # (선택) .safetensors 한 파일일 때 쓸 SDXL 설정 폴더 — 비우면 처음 한 번 인터넷에서 받음
        'controlnet': 'xinsir/controlnet-union-sdxl-1.0',   # 폴더 또는 Hugging Face 이름
        'ip_adapter': 'h94/IP-Adapter',                     # sdxl_models/ip-adapter-plus_sdxl_vit-h + models/image_encoder
        'vae': 'madebyollin/sdxl-vae-fp16-fix',             # 비우면 체크포인트 VAE
        'tagger': 'SmilingWolf/wd-swinv2-tagger-v3',        # 그림 분석 (model.onnx + selected_tags.csv)
        'device': 'cuda',
        'offload': True,         # 12GB 이하: 필요한 부분만 GPU에 올림
    },
    'ffmpeg': {
        'command': '',           # ffmpeg 실행 파일 (뮤비 영상 만들기)
    },
}

REQUIRED_FILES = {
    'acestep': ['acestep/inference.py', 'acestep/handler.py'],
    'applio': ['core.py'],
    'diffsinger': ['scripts/infer.py', 'scripts/train.py', 'scripts/binarize.py'],
}


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


class Settings:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / 'settings.json'
        self.values = copy.deepcopy(DEFAULTS)
        if self.path.is_file():
            try:
                self.values = _merge(DEFAULTS, json.loads(self.path.read_text(encoding='utf-8')))
            except (OSError, ValueError):
                pass  # 손상된 설정은 기본값 사용 (원본 파일은 건드리지 않음)

    def get(self):
        return copy.deepcopy(self.values)

    def save(self, new_values):
        self.values = _merge(DEFAULTS, new_values)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.values, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(self.path)
        return self.get()

    def check(self):
        """도구별 준비 상태: {'acestep': {'ok':bool, 'problems':[...]}, ...}"""
        v = self.values
        report = {}
        for tool in ('acestep', 'demucs', 'applio', 'diffsinger', 'onnx', 'mfa', 'imagegen', 'ffmpeg'):
            problems = []
            key = 'command' if tool in ('mfa', 'ffmpeg') else 'python'
            py = v[tool].get(key, '')
            if not py:
                problems.append(f'{key} 경로가 비어 있습니다')
            elif not Path(py).is_file() and not shutil.which(py):
                problems.append(f'실행 파일이 없습니다: {py}')
            root = v[tool].get('root')
            if root is not None:
                if not root:
                    problems.append('폴더 경로가 비어 있습니다')
                elif not Path(root).is_dir():
                    problems.append(f'폴더가 없습니다: {root}')
                else:
                    for rel in REQUIRED_FILES.get(tool, []):
                        if not (Path(root) / rel).is_file():
                            problems.append(f'필요한 파일이 없습니다: {rel}')
            if tool == 'imagegen':
                ck = v[tool].get('checkpoint', '')
                if not ck:
                    problems.append('그림 모델(SDXL 체크포인트)이 비어 있습니다')
                elif Path(ck).suffix.lower() in ('.safetensors', '.ckpt') and not Path(ck).is_file():
                    problems.append(f'그림 모델 파일이 없습니다: {ck}')
            if tool == 'acestep' and root and Path(root).is_dir():
                ck = Path(root) / 'checkpoints'
                if not ck.is_dir():
                    problems.append('checkpoints 폴더가 없습니다 (모델 다운로드 필요)')
            report[tool] = {'ok': not problems, 'problems': problems}
        return report
