"""앱 시험(e2e.js)용 가짜 도구와 샘플 파일을 만들고 경로를 fakes.json 으로 남김.

실제 AI 모델 대신 같은 명령줄 인자·입출력 형식을 쓰는 가짜 도구(엔진 테스트의 fakes.py, fake_onnx.py)를 씀.
사용: python make_fakes.py --out <폴더>
"""
import argparse
import json
import shutil
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent.parent / 'engine'
sys.path[:0] = [str(ENGINE), str(ENGINE / 'tests')]

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import yaml  # noqa: E402

import fake_onnx  # noqa: E402
import fakes  # noqa: E402

# 가짜 보이스뱅크 사전에 넣을 음절 (시험 악보에 나오는 발음)
EXTRA = {'도': ['n', 'yo'], '레': ['l', 'e'], '미': ['n', 'eo'], '파': ['h', 'a'], '신': ['s', 'e', 'n'], '꼬': ['k', 'yo'],
         '고': ['k', 'yo'], '가': ['k', 'a'], '다': ['n', 'a'], '라': ['l', 'a'], '사': ['s', 'a'], '랑': ['l', 'a', 'ng'],
         '해': ['h', 'e']}


def sine(path, seconds, hz, sr=44100, ch=2):
    t = np.arange(int(seconds * sr)) / sr
    y = (0.3 * np.sin(2 * np.pi * hz * t)).astype('float32')
    sf.write(str(path), np.stack([y] * ch, 1) if ch > 1 else y, sr)


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def chord_midi(path, tpq=480):
    """같은 시각 화음이 있는 형식 0 MIDI (가사 메타 이벤트 포함)."""
    notes = [(0, 2, 72, '사'), (0, 2, 67, None), (0, 2, 64, None), (2, 1, 74, '랑'), (2, 1, 65, None), (3, 1, 76, '해')]
    ev = [(0, -1, b'\xff\x51\x03' + (500000).to_bytes(3, 'big'))]
    for start, length, pitch, lyric in notes:
        a, b = int(start * tpq), int((start + length) * tpq)
        if lyric:
            data = lyric.encode('utf-8')
            ev.append((a, 0, b'\xff\x05' + bytes([len(data)]) + data))
        ev.append((a, 1, bytes([0x90, pitch, 90])))
        ev.append((b, -2, bytes([0x80, pitch, 0])))
    ev.sort(key=lambda e: (e[0], e[1]))
    body, last = bytearray(), 0
    for tick, _, data in ev:
        body += vlq(tick - last) + data
        last = tick
    body += b'\x00\xff\x2f\x00'
    path.write_bytes(b'MThd' + struct.pack('>IHHH', 6, 0, 1, tpq) + b'MTrk' + struct.pack('>I', len(body)) + bytes(body))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    out = Path(a.out).resolve()
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    fakes.make_acestep(out / 'ace')
    fakes.make_demucs(out / 'dem')
    fakes.make_applio(out / 'applio')
    fakes.make_diffsinger(out / 'ds')
    (out / 'ds' / 'checkpoints' / 'myexp' / 'config.yaml').write_text(yaml.safe_dump({
        'use_key_shift_embed': True, 'use_speed_embed': True,
        'augmentation_args': {'random_pitch_shifting': {'range': [-5, 5]}}}), encoding='utf-8')
    vb = fake_onnx.make_voicebank(out / 'vb', with_variance=True, with_dur=True, with_pitch=True, pitch_range=(-5, 5))
    d = dict(fake_onnx.DICT)
    d['entries'] = d['entries'] + [{'grapheme': k, 'phonemes': v} for k, v in EXTRA.items()]
    for f in vb.rglob('dsdict*.yaml'):
        f.write_text(yaml.safe_dump(d, allow_unicode=True), encoding='utf-8')
    mfa = fakes.make_mfa(out / 'mfa')
    tagger = fakes.make_imagegen(out / 'dem', out / 'tagger')
    ckpt = out / 'anime.safetensors'
    ckpt.write_bytes(b'x')
    ffmpeg = shutil.which('ffmpeg') or ''
    if not ffmpeg:
        raise SystemExit('ffmpeg 가 PATH 에 없습니다 (뮤비 영상 시험에 필요)')

    smp = out / 'samples'
    rec = smp / 'rec'
    rec.mkdir(parents=True)
    t = np.arange(48000 * 2) / 48000
    for i, text in enumerate(['신고 가다', '없어', '안녕하세요']):
        sf.write(rec / f'take_{i + 1:04d}.wav', (0.3 * np.sin(2 * np.pi * (220 + 20 * i) * t)).astype('float32'), 48000)
        (rec / f'take_{i + 1:04d}.lab').write_text(text, encoding='utf-8')
    songs = smp / 'songs'
    songs.mkdir()
    for name in ('a', 'b'):
        sf.write(songs / f'{name}.wav', (0.2 * np.sin(2 * np.pi * 330 * np.arange(44100) / 44100)).astype('float32'), 44100)
    (songs / 'a.lyrics.txt').write_text('[verse]\n안녕', encoding='utf-8')
    (songs / 'b.caption.txt').write_text('lofi piano', encoding='utf-8')
    sine(smp / 'guide.wav', 4.0, 262.0, ch=1)
    sine(smp / 'acc.wav', 6.0, 110.0)
    sine(smp / 'src.wav', 5.0, 196.0)
    from PIL import Image, ImageDraw
    photo = smp / 'photo.jpg'
    im = Image.new('RGB', (900, 1200), (70, 90, 120))
    ImageDraw.Draw(im).ellipse([300, 200, 600, 600], fill=(230, 200, 170))
    im.save(photo)
    chord_midi(smp / 'chord.mid')

    info = {
        'python': sys.executable, 'pythonpath': str(out / 'dem'),
        'acestep_root': str(out / 'ace'), 'applio_root': str(out / 'applio'), 'diffsinger_root': str(out / 'ds'),
        'voicebank': str(vb), 'mfa': str(mfa),
        'rec': str(rec), 'songs': str(songs), 'guide': str(smp / 'guide.wav'), 'acc': str(smp / 'acc.wav'),
        'src': str(smp / 'src.wav'), 'chord_mid': str(smp / 'chord.mid'),
        'tagger': str(tagger), 'checkpoint': str(ckpt), 'ffmpeg': ffmpeg, 'photo': str(photo),
    }
    (out / 'fakes.json').write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(info, ensure_ascii=False))


if __name__ == '__main__':
    main()
