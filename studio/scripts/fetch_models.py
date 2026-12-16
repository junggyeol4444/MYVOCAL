"""뮤비 그림 모델을 설치 폴더로 미리 받기 (이미지 AI 환경의 python 으로 실행, huggingface_hub 사용).

받는 것 (모두 Hugging Face, 로그인 불필요):
- 그림 모델: cagliostrolab/animagine-xl-4.0 의 animagine-xl-4.0-opt.safetensors (SDXL 애니 모델, openrail++)
- SDXL 설정 파일: stabilityai/stable-diffusion-xl-base-1.0 (설정·토크나이저만, 가중치 없음) — 한 파일 모델을 인터넷 없이 불러오기 위함
- ControlNet Union: xinsir/controlnet-union-sdxl-1.0 (config.json + diffusion_pytorch_model.safetensors)
- IP-Adapter Plus(ViT-H): h94/IP-Adapter (sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors + models/image_encoder)
- VAE: madebyollin/sdxl-vae-fp16-fix
- 그림 분석 태거: SmilingWolf/wd-swinv2-tagger-v3 (model.onnx + selected_tags.csv)

사용법: python fetch_models.py --dest <모델 폴더> [--only tagger,vae,...] --out 경로.json
"""
import argparse
import json
from pathlib import Path

ITEMS = {
    'checkpoint': ('cagliostrolab/animagine-xl-4.0', ['animagine-xl-4.0-opt.safetensors'], 'animagine-xl-4.0'),
    'config': ('stabilityai/stable-diffusion-xl-base-1.0',
               ['model_index.json', 'scheduler/*', 'text_encoder/config.json', 'text_encoder_2/config.json',
                'tokenizer/*', 'tokenizer_2/*', 'unet/config.json', 'vae/config.json'], 'sdxl-base-config'),
    'controlnet': ('xinsir/controlnet-union-sdxl-1.0', ['config.json', 'diffusion_pytorch_model.safetensors'],
                   'controlnet-union-sdxl-1.0'),
    'ip_adapter': ('h94/IP-Adapter', ['sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors', 'models/image_encoder/*'],
                   'IP-Adapter'),
    'vae': ('madebyollin/sdxl-vae-fp16-fix', ['config.json', 'diffusion_pytorch_model.safetensors'], 'sdxl-vae-fp16-fix'),
    'tagger': ('SmilingWolf/wd-swinv2-tagger-v3', ['model.onnx', 'selected_tags.csv'], 'wd-swinv2-tagger-v3'),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dest', required=True)
    ap.add_argument('--only', default='')
    ap.add_argument('--out', required=True, help='받은 위치를 적을 JSON 파일')
    a = ap.parse_args()
    from huggingface_hub import snapshot_download
    dest = Path(a.dest)
    want = [x for x in a.only.split(',') if x] or list(ITEMS)
    out = {}
    for key in want:
        repo, patterns, folder = ITEMS[key]
        local = dest / folder
        print(f'[MYVOCAL] 모델 받기: {repo} -> {local}', flush=True)
        snapshot_download(repo_id=repo, allow_patterns=patterns, local_dir=str(local))
        missing = [p for p in patterns if '*' not in p and not (local / p).is_file()]
        if missing:
            raise SystemExit(f'받지 못한 파일: {repo} {missing}')
        out[key] = str(local / patterns[0]) if key == 'checkpoint' else str(local)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    print('[MYVOCAL] 모델 받기 완료', flush=True)


if __name__ == '__main__':
    main()
