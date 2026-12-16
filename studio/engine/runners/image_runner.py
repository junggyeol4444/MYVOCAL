"""뮤비 그림 실행기 — 이미지 AI 환경(torch + diffusers + transformers + onnxruntime)의 python 으로 실행.

mode
- analyze : 그림 분석 — WD 태거(SmilingWolf wd-*-tagger-v3, ONNX)로 캐릭터 그림의 태그(머리색·옷·눈색 등)를 뽑음
- stylize : 사람 사진 -> 그림. SDXL(애니·일러스트 체크포인트) img2img + ControlNet Union 선화(canny) 모드로 윤곽 유지
- poses   : 캐릭터 그림 -> 여러 자세. SDXL + ControlNet Union openpose 모드(자세 뼈대) + IP-Adapter Plus(그림 참조)

12GB 그래픽카드용: fp16, enable_model_cpu_offload (한 번에 필요한 부분만 GPU에 올림).
모델은 설정의 로컬 폴더/파일 또는 Hugging Face 이름(처음 한 번 받아서 캐시에 저장)을 씁니다.

사용법: python image_runner.py --args args.json   (결과: args.json 의 result 경로에 JSON)
"""
import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path

NEG_DEFAULT = ('lowres, bad anatomy, bad hands, extra fingers, missing fingers, extra limbs, deformed, blurry, '
               'worst quality, low quality, jpeg artifacts, watermark, text, signature')
UNION_OPENPOSE, UNION_LINE = 0, 3      # xinsir controlnet-union-sdxl-1.0 의 조건 번호 (0 openpose, 3 thin line/canny)


def log(msg):
    print('[MYVOCAL] ' + msg, flush=True)


# ---------------- 그림 준비 ----------------

def fit_size(w, h, target=1024 * 1024):
    """SDXL 이 잘 그리는 크기(약 100만 화소, 64의 배수)로 비율 유지."""
    s = math.sqrt(target / float(w * h))
    return max(512, int(round(w * s / 64)) * 64), max(512, int(round(h * s / 64)) * 64)


def canny(img, low=100, high=200):
    """윤곽선 그림 (OpenCV 있으면 Canny, 없으면 PIL 윤곽 필터)."""
    from PIL import Image, ImageFilter, ImageOps
    import numpy as np
    try:
        import cv2
        e = cv2.Canny(np.asarray(img.convert('RGB')), low, high)
        return Image.fromarray(e).convert('RGB')
    except ImportError:
        g = ImageOps.grayscale(img).filter(ImageFilter.FIND_EDGES)
        return g.point(lambda v: 255 if v > 40 else 0).convert('RGB')


def draw_pose(points, width, height):
    """OpenPose 형식 뼈대 그림 (검은 바탕, 뼈 색은 controlnet_aux 와 같음)."""
    from PIL import Image, ImageDraw
    import poses
    img = Image.new('RGB', (width, height), (0, 0, 0))
    d = ImageDraw.Draw(img)
    stick = max(2, int(round(4 * height / 512)))
    for k, (a, b) in enumerate(poses.LIMBS):
        pa, pb = points[a], points[b]
        if pa is None or pb is None:
            continue
        color = tuple(int(c * 0.6) for c in poses.COLORS[k])
        (x1, y1), (x2, y2) = pa, pb
        length = math.hypot(x2 - x1, y2 - y1)
        ang = math.atan2(y2 - y1, x2 - x1)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        poly = []
        for t in range(0, 360, 15):        # 길쭉한 타원 (뼈)
            r = math.radians(t)
            ex, ey = length / 2 * math.cos(r), stick * math.sin(r)
            poly.append((mx + ex * math.cos(ang) - ey * math.sin(ang), my + ex * math.sin(ang) + ey * math.cos(ang)))
        d.polygon(poly, fill=color)
    for i, p in enumerate(points):
        if p is not None:
            r = stick
            d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=poses.COLORS[i])
    return img


# ---------------- 그림 분석 (WD 태거) ----------------

def hf_file(repo_or_dir, name):
    p = Path(repo_or_dir)
    if p.is_dir():
        f = p / name
        if not f.is_file():
            raise SystemExit(f'파일이 없습니다: {f}')
        return str(f)
    from huggingface_hub import hf_hub_download
    return hf_hub_download(repo_or_dir, name)


def analyze(a):
    import numpy as np
    import onnxruntime as ort
    from PIL import Image
    model = hf_file(a['tagger'], 'model.onnx')
    labels = hf_file(a['tagger'], 'selected_tags.csv')
    names, cats = [], []
    with open(labels, encoding='utf-8') as f:
        for row in csv.DictReader(f):
            n = row['name']
            names.append(n if n in ('0_0', '(o)_(o)', '+_+', '+_-', '._.', '<o>_<o>', '<|>_<|>', '=_=', '>_<', '3_3',
                                    '6_9', '>_o', '@_@', '^_^', 'o_o', 'u_u', 'x_x', '|_|', '||_||') else n.replace('_', ' '))
            cats.append(int(row['category']))
    providers = ['CUDAExecutionProvider', 'CPUExecutionProvider'] if a.get('device', 'cuda') == 'cuda' else ['CPUExecutionProvider']
    sess = ort.InferenceSession(model, providers=[p for p in providers if p in ort.get_available_providers()] or None)
    inp = sess.get_inputs()[0]
    size = int(inp.shape[1])
    img = Image.open(a['image'])
    if img.mode in ('RGBA', 'LA', 'P'):
        img = img.convert('RGBA')
        bg = Image.new('RGBA', img.size, (255, 255, 255, 255))
        bg.alpha_composite(img)
        img = bg
    img = img.convert('RGB')
    m = max(img.size)
    sq = Image.new('RGB', (m, m), (255, 255, 255))
    sq.paste(img, ((m - img.size[0]) // 2, (m - img.size[1]) // 2))
    if m != size:
        sq = sq.resize((size, size), Image.BICUBIC)
    x = np.asarray(sq, dtype=np.float32)[:, :, ::-1][None]
    scores = sess.run([sess.get_outputs()[0].name], {inp.name: np.ascontiguousarray(x)})[0][0]
    gen_t, chr_t = float(a.get('general_threshold', 0.35)), float(a.get('character_threshold', 0.85))
    general = sorted(((names[i], float(s)) for i, s in enumerate(scores) if cats[i] == 0 and s >= gen_t), key=lambda t: -t[1])
    chars = sorted(((names[i], float(s)) for i, s in enumerate(scores) if cats[i] == 4 and s >= chr_t), key=lambda t: -t[1])
    rating = {names[i]: float(s) for i, s in enumerate(scores) if cats[i] == 9}
    log(f'태그 {len(general)}개 찾음')
    return {'general': general, 'character': chars, 'rating': rating}


# ---------------- 그림 생성 ----------------

def _load(a, img2img=False, ip=False):
    import torch
    from diffusers import AutoencoderKL, ControlNetUnionModel
    if img2img:
        from diffusers import StableDiffusionXLControlNetUnionImg2ImgPipeline as Pipe
    else:
        from diffusers import StableDiffusionXLControlNetUnionPipeline as Pipe
    dtype = torch.float16 if a.get('device', 'cuda') == 'cuda' else torch.float32
    log('ControlNet Union 불러오기: ' + a['controlnet'])
    extra = {'controlnet': ControlNetUnionModel.from_pretrained(a['controlnet'], torch_dtype=dtype)}
    if a.get('vae'):
        extra['vae'] = AutoencoderKL.from_pretrained(a['vae'], torch_dtype=dtype)
    if ip:
        from transformers import CLIPVisionModelWithProjection
        extra['image_encoder'] = CLIPVisionModelWithProjection.from_pretrained(
            a['ip_adapter'], subfolder='models/image_encoder', torch_dtype=dtype)
    ck = a['checkpoint']
    log('그림 모델 불러오기: ' + ck)
    if not ck:
        raise SystemExit('그림 모델(SDXL 체크포인트)을 설정에서 지정하세요')
    if Path(ck).suffix.lower() in ('.safetensors', '.ckpt'):
        if a.get('config'):
            extra['config'] = a['config']      # 미리 받은 SDXL 설정 폴더 (인터넷 없이 불러오기)
        pipe = Pipe.from_single_file(ck, torch_dtype=dtype, **extra)
    else:
        pipe = Pipe.from_pretrained(ck, torch_dtype=dtype, **extra)
    if ip:
        pipe.load_ip_adapter(a['ip_adapter'], subfolder='sdxl_models', weight_name='ip-adapter-plus_sdxl_vit-h.safetensors')
        pipe.set_ip_adapter_scale(float(a.get('ip_scale', 0.7)))
    if a.get('device', 'cuda') == 'cuda':
        if a.get('offload', True):
            pipe.enable_model_cpu_offload()
        else:
            pipe.to('cuda')
    if hasattr(pipe, 'enable_vae_tiling'):
        pipe.enable_vae_tiling()
    return pipe


def _gen(a, seed):
    import torch
    dev = 'cuda' if a.get('device', 'cuda') == 'cuda' else 'cpu'
    return torch.Generator(device=dev).manual_seed(int(seed))


def _seed(a, k):
    s = int(a.get('seed', -1))
    if s < 0:
        s = int.from_bytes(os.urandom(4), 'little') & 0x7FFFFFFF
        a['seed'] = s
    return s + k


def stylize(a):
    from PIL import Image, ImageOps
    pipe = _load(a, img2img=True)
    out_dir = Path(a['out_dir'])
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt = ', '.join(x for x in [a.get('style', ''), a.get('prompt', '')] if x)
    neg = a.get('negative') or NEG_DEFAULT
    outs = []
    for k, path in enumerate(a['images']):
        img = ImageOps.exif_transpose(Image.open(path)).convert('RGB')
        w, h = fit_size(*img.size)
        img = img.resize((w, h), Image.LANCZOS)
        edges = canny(img)
        log(f'사진 {k + 1}/{len(a["images"])} 그림으로 바꾸는 중 ({w}x{h})')
        res = pipe(prompt=prompt, negative_prompt=neg, image=img, control_image=[edges], control_mode=[UNION_LINE],
                   strength=float(a.get('strength', 0.65)), num_inference_steps=int(a.get('steps', 30)),
                   guidance_scale=float(a.get('cfg', 6.0)),
                   controlnet_conditioning_scale=float(a.get('control_scale', 0.6)),
                   generator=_gen(a, _seed(a, k))).images[0]
        out = out_dir / f'drawing_{k + 1:02d}.png'
        res.save(out)
        edges.save(out_dir / f'drawing_{k + 1:02d}_edges.png')
        outs.append(str(out))
    return {'images': outs, 'seed': a['seed']}


def make_poses(a):
    from PIL import Image
    import poses
    ref = Image.open(a['reference']).convert('RGB')
    pipe = _load(a, ip=True)
    out_dir = Path(a['out_dir'])
    out_dir.mkdir(parents=True, exist_ok=True)
    w, h = int(a.get('width', 1344)), int(a.get('height', 768))
    neg = a.get('negative') or NEG_DEFAULT
    outs = []
    for k, item in enumerate(a['poses']):
        pts = poses.layout(item['key'], w, h, closeup=bool(item.get('closeup')), place=float(item.get('place', 0.5)))
        skel = draw_pose(pts, w, h)
        skel.save(out_dir / f'pose_{k + 1:02d}_skeleton.png')
        prompt = ', '.join(x for x in [a.get('style', ''), a.get('prompt', ''), poses.prompt_of(item['key']),
                                        'upper body, close-up' if item.get('closeup') else 'full body',
                                        item.get('scene', '') or a.get('scene', '')] if x)
        log(f'자세 {k + 1}/{len(a["poses"])}: {poses.POSES[item["key"]][0]}' + (' (상반신)' if item.get('closeup') else ''))
        res = pipe(prompt=prompt, negative_prompt=neg, control_image=[skel], control_mode=[UNION_OPENPOSE],
                   ip_adapter_image=ref, width=w, height=h, num_inference_steps=int(a.get('steps', 30)),
                   guidance_scale=float(a.get('cfg', 6.0)),
                   controlnet_conditioning_scale=float(a.get('control_scale', 0.8)),
                   generator=_gen(a, _seed(a, k))).images[0]
        out = out_dir / f'pose_{k + 1:02d}.png'
        res.save(out)
        outs.append(str(out))
    return {'images': outs, 'seed': a['seed']}


def main():
    for stream in (sys.stdout, sys.stderr):      # 직접 실행해도 한글 로그가 깨지거나 멈추지 않게
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('--args', required=True)
    a = json.loads(Path(ap.parse_args().args).read_text(encoding='utf-8'))
    sys.path.insert(0, a['engine_dir'])
    mode = a['mode']
    if mode == 'analyze':
        res = analyze(a)
    elif mode == 'stylize':
        res = stylize(a)
    elif mode == 'poses':
        res = make_poses(a)
    else:
        raise SystemExit('알 수 없는 mode: ' + mode)
    Path(a['result']).write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
    log('완료')


if __name__ == '__main__':
    os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
    main()
