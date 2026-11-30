"""ACE-Step 1.5 곡 생성 실행기.

MYVOCAL 엔진이 ACE-Step 전용 가상환경의 python으로 이 파일을 실행합니다.
(ACE-Step의 의존성이 다른 도구와 충돌하지 않도록 프로세스를 분리)

사용법: python acestep_runner.py --args args.json --result result.json
API 출처: ACE-Step-1.5 docs/en/INFERENCE.md (AceStepHandler, LLMHandler, generate_music)
"""
import argparse
import json
import os
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--args', required=True)
    ap.add_argument('--result', required=True)
    opts = ap.parse_args()
    a = json.loads(Path(opts.args).read_text(encoding='utf-8'))

    root = Path(a['root']).resolve()
    sys.path.insert(0, str(root))
    os.chdir(root)

    from acestep.handler import AceStepHandler
    from acestep.llm_inference import LLMHandler
    from acestep.inference import GenerationParams, GenerationConfig, generate_music

    print('[MYVOCAL] DiT 모델 불러오는 중: ' + a['dit_model'], flush=True)
    dit = AceStepHandler()
    msg, ok = dit.initialize_service(
        project_root=str(root),
        config_path=a['dit_model'],
        device=a.get('device', 'cuda'),
        offload_to_cpu=bool(a.get('offload_to_cpu')),
        offload_dit_to_cpu=bool(a.get('offload_to_cpu')),
    )
    if not ok:
        raise SystemExit('DiT 모델 초기화 실패: ' + str(msg))

    if a.get('lora'):
        # 문서(LoRA_Training_Tutorial, sidestep/Using Your Adapter): adapter_config.json 이 있는 폴더를 불러옴
        print('[MYVOCAL] LoRA 불러오는 중: ' + a['lora'], flush=True)
        msg = dit.load_lora(a['lora'])
        if not str(msg).startswith('✅'):
            raise SystemExit('LoRA 불러오기 실패: ' + str(msg))
        dit.set_lora_scale(float(a.get('lora_scale', 1.0)))
        dit.set_use_lora(True)

    llm = None
    if a.get('lm_model') and not a.get('lora'):   # 문서 안내대로 LoRA 사용 시 LM 없이 생성
        print('[MYVOCAL] LM 불러오는 중: ' + a['lm_model'], flush=True)
        llm = LLMHandler()
        msg, ok = llm.initialize(
            checkpoint_dir=str(root / 'checkpoints'),
            lm_model_path=a['lm_model'],
            backend=a.get('lm_backend', 'pt'),
            device=a.get('device', 'cuda'),
            offload_to_cpu=bool(a.get('offload_to_cpu')),
        )
        if not ok:
            raise SystemExit('LM 초기화 실패: ' + str(msg))

    seed = int(a.get('seed', -1))
    turbo = 'turbo' in a['dit_model']
    task = a.get('task', 'text2music')
    extra = {}
    if task == 'cover':
        # 문서: task_type="cover", src_audio, audio_cover_strength(0~1)
        extra = {'src_audio': a['src_audio'], 'audio_cover_strength': float(a.get('cover_strength', 0.8))}
    elif task == 'repaint':
        # 문서: task_type="repaint", src_audio, repainting_start/end(초), chunk_mask_mode="explicit"
        extra = {'src_audio': a['src_audio'], 'repainting_start': float(a.get('repaint_start', 0)),
                 'repainting_end': float(a.get('repaint_end', -1)), 'chunk_mask_mode': 'explicit'}
    params = GenerationParams(
        task_type=task,
        **extra,
        caption=a.get('caption', ''),
        lyrics=a.get('lyrics', '') or '[Instrumental]',
        instrumental=bool(a.get('instrumental')),
        vocal_language=a.get('vocal_language', 'ko'),
        bpm=a.get('bpm') or None,
        keyscale=a.get('keyscale', ''),
        duration=float(a.get('duration', -1)),
        inference_steps=int(a.get('inference_steps', 8 if turbo else 50)),
        seed=seed,
        shift=3.0 if turbo else 1.0,   # 문서 권장: turbo는 shift=3.0
        thinking=llm is not None,
    )
    config = GenerationConfig(
        batch_size=1,
        use_random_seed=seed < 0,
        seeds=[seed] if seed >= 0 else None,
        audio_format='wav',
    )
    print('[MYVOCAL] 곡 생성 시작', flush=True)
    result = generate_music(dit, llm, params, config, save_dir=a['save_dir'])
    if not result.success or not result.audios:
        raise SystemExit('곡 생성 실패: ' + str(result.error))
    audio = result.audios[0]
    out = {'path': str(audio['path']), 'key': audio.get('key'),
           'seed': (audio.get('params') or {}).get('seed')}
    Path(opts.result).write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    print('[MYVOCAL] 생성 완료: ' + out['path'], flush=True)


if __name__ == '__main__':
    main()
