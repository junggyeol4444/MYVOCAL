"""RMVPE 음높이 추출 실행기 (커버 멜로디 추출용).

MYVOCAL 엔진이 Applio 환경의 python 으로 Applio 폴더에서 이 파일을 실행합니다.
Applio 의 rvc/lib/predictors/RMVPE.py (RMVPE0Predictor) 와 rvc/models/predictors/rmvpe.pt 를 씁니다.
입력: 16kHz 모노 WAV, 출력: 프레임(10ms, hop 160)별 f0(Hz, 무성음 0) .npy

사용법: python rmvpe_runner.py --wav in.wav --out f0.npy [--device cuda] [--thred 0.03]
"""
import argparse
import os
import sys
from pathlib import Path


def main():
    for stream in (sys.stdout, sys.stderr):      # 직접 실행해도 한글 로그가 깨지거나 멈추지 않게
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('--wav', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--device', default='cuda')
    ap.add_argument('--thred', type=float, default=0.03)
    opts = ap.parse_args()

    root = Path.cwd()
    sys.path.insert(0, str(root))
    import numpy as np
    import soundfile as sf
    from rvc.lib.predictors.RMVPE import RMVPE0Predictor
    try:
        import torch
        cuda_ok = torch.cuda.is_available()
    except ImportError:
        cuda_ok = False

    model = root / 'rvc' / 'models' / 'predictors' / 'rmvpe.pt'
    if not model.is_file():
        raise SystemExit(f'RMVPE 모델 파일이 없습니다: {model} (Applio 처음 실행 때 받는 파일)')
    device = opts.device if (opts.device != 'cuda' or cuda_ok) else 'cpu'
    y, sr = sf.read(opts.wav, dtype='float32', always_2d=True)
    if sr != 16000:
        raise SystemExit(f'16kHz WAV가 필요합니다 (받은 값 {sr})')
    y = y.mean(axis=1)
    print(f'[MYVOCAL] RMVPE 음높이 추출 ({device}, {len(y) / 16000:.1f}초)', flush=True)
    pred = RMVPE0Predictor(str(model), device=device)
    f0 = np.asarray(pred.infer_from_audio(y, thred=opts.thred), np.float32).reshape(-1)
    f0[~np.isfinite(f0)] = 0
    np.save(opts.out, f0)
    print(f'[MYVOCAL] 음높이 프레임 {len(f0)}개 저장', flush=True)


if __name__ == '__main__':
    os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
    main()
