"""OpenUtau DiffSinger ONNX 보이스뱅크로 악보 렌더.

사용법: python onnx_runner.py --args args.json
필요 패키지: onnxruntime (또는 onnxruntime-gpu / onnxruntime-directml), numpy, pyyaml, soundfile
"""
import argparse
import json
import sys
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--args', required=True)
    a = json.loads(Path(ap.parse_args().args).read_text(encoding='utf-8'))
    sys.path.insert(0, a['engine_dir'])

    import soundfile as sf
    import score as score_mod
    from onnx_voicebank import Voicebank

    print('[MYVOCAL] 보이스뱅크 불러오는 중: ' + a['voicebank'], flush=True)
    vb = Voicebank(a['voicebank'], vocoder_dir=a.get('vocoder', ''), speaker=a.get('speaker', ''),
                   device=a.get('device', 'cuda'), use_dur=bool(a.get('use_dur', True)),
                   use_pitch=bool(a.get('use_pitch', True)))
    used = [n for n, m in (('길이 예측', vb.duration), ('음높이 예측', vb.pitch), ('variance', vb.variance)) if m]
    print('[MYVOCAL] 사용하는 예측 모델: ' + (', '.join(used) if used else '없음 (규칙 방식)'), flush=True)
    notes = score_mod.validate_score(a['score'])
    rules = bool(a['score'].get('korean_rules', True))
    # 발음은 엔진이 미리 계산해 음표의 'said' 에 넣어 보냄 (형태소 분석 규칙 포함)
    phrases = [score_mod.build_phrase_words(seg, rules, allow_negative=True) for seg in score_mod._split_segments(notes)]
    print(f'[MYVOCAL] 구간 {len(phrases)}개 렌더', flush=True)
    from curves import ScoreCurves
    curves = ScoreCurves(a['score'])
    unused = vb.unused_curves(curves)
    if unused:
        print('[MYVOCAL] 이 보이스뱅크가 입력으로 받지 않아 쓰지 않는 곡선: ' + ', '.join(unused), flush=True)
    wav, sr = vb.render(phrases, steps=int(a.get('steps', 20)), key_shift=int(a.get('key_shift', 0)),
                        progress=lambda i, n: print(f'[MYVOCAL] 구간 {i}/{n} 완료', flush=True),
                        curves=curves)
    Path(a['out']).parent.mkdir(parents=True, exist_ok=True)
    sf.write(a['out'], wav, sr, subtype='PCM_16')
    print('[MYVOCAL] 저장: ' + a['out'], flush=True)


if __name__ == '__main__':
    main()
