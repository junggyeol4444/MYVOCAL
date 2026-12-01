"""테스트용 가짜 OpenUtau DiffSinger 보이스뱅크 (ONNX 입력 이름·모양·자료형만 맞춘 작은 모델)."""
import struct
from pathlib import Path

import onnx
import yaml
from onnx import TensorProto, helper

BINS = 16
HOP = 512


def _save(nodes, inputs, outputs, path, inits=()):
    g = helper.make_graph(nodes, 'g', inputs, outputs, initializer=list(inits))
    m = helper.make_model(g, opset_imports=[helper.make_opsetid('', 13)])
    m.ir_version = 8
    onnx.checker.check_model(m)
    onnx.save(m, str(path))


def _vi(name, t, shape):
    return helper.make_tensor_value_info(name, t, shape)


def acoustic(path, extra=()):
    """mel[1,T,BINS] = f0[1,T,1] * ones[BINS]. 다른 입력은 받기만 함. T==sum(durations) 검사 출력 포함."""
    ins = [_vi('tokens', TensorProto.INT64, [1, 'N']), _vi('durations', TensorProto.INT64, [1, 'N']),
           _vi('f0', TensorProto.FLOAT, [1, 'T']), _vi('speedup', TensorProto.INT64, [1])]
    for name, t, shape in extra:
        ins.append(_vi(name, t, shape))
    ones = helper.make_tensor('ones', TensorProto.FLOAT, [BINS], [1e-3] * BINS)
    axes = helper.make_tensor('axes', TensorProto.INT64, [1], [2])
    nodes = [helper.make_node('Unsqueeze', ['f0', 'axes'], ['f0u']),
             helper.make_node('Mul', ['f0u', 'ones'], ['mel']),
             helper.make_node('ReduceSum', ['durations'], ['dsum'], keepdims=0),
             helper.make_node('Shape', ['f0'], ['f0shape'])]
    outs = [_vi('mel', TensorProto.FLOAT, [1, 'T', BINS]), _vi('dsum', TensorProto.INT64, []),
            _vi('f0shape', TensorProto.INT64, [2])]
    _save(nodes, ins, outs, path, [ones, axes])


def vocoder(path):
    """waveform[1, T*HOP] = Tile(f0, HOP) * 0.0001"""
    ins = [_vi('mel', TensorProto.FLOAT, [1, 'T', BINS]), _vi('f0', TensorProto.FLOAT, [1, 'T'])]
    reps = helper.make_tensor('reps', TensorProto.INT64, [2], [1, HOP])
    k = helper.make_tensor('k', TensorProto.FLOAT, [], [1e-4])
    nodes = [helper.make_node('Tile', ['f0', 'reps'], ['tiled']), helper.make_node('Mul', ['tiled', 'k'], ['waveform'])]
    _save(nodes, ins, [_vi('waveform', TensorProto.FLOAT, [1, 'S'])], path, [reps, k])


def linguistic(path):
    ins = [_vi('tokens', TensorProto.INT64, [1, 'N']), _vi('word_div', TensorProto.INT64, [1, 'W']),
           _vi('word_dur', TensorProto.INT64, [1, 'W'])]
    ones = helper.make_tensor('ones', TensorProto.FLOAT, [8], [1.0] * 8)
    axes = helper.make_tensor('axes', TensorProto.INT64, [1], [2])
    nodes = [helper.make_node('Cast', ['tokens'], ['tf'], to=TensorProto.FLOAT),
             helper.make_node('Unsqueeze', ['tf', 'axes'], ['tu']),
             helper.make_node('Mul', ['tu', 'ones'], ['encoder_out']),
             helper.make_node('Equal', ['tokens', 'tokens'], ['x_masks'])]
    _save(nodes, ins, [_vi('encoder_out', TensorProto.FLOAT, [1, 'N', 8]), _vi('x_masks', TensorProto.BOOL, [1, 'N'])],
          path, [ones, axes])


def linguistic_ph(path):
    """ph_dur 방식 linguistic (predict_dur: false)."""
    ins = [_vi('tokens', TensorProto.INT64, [1, 'N']), _vi('ph_dur', TensorProto.INT64, [1, 'N'])]
    ones = helper.make_tensor('ones', TensorProto.FLOAT, [8], [1.0] * 8)
    axes = helper.make_tensor('axes', TensorProto.INT64, [1], [2])
    nodes = [helper.make_node('Cast', ['tokens'], ['tf'], to=TensorProto.FLOAT),
             helper.make_node('Unsqueeze', ['tf', 'axes'], ['tu']),
             helper.make_node('Mul', ['tu', 'ones'], ['encoder_out'])]
    _save(nodes, ins, [_vi('encoder_out', TensorProto.FLOAT, [1, 'N', 8])], path, [ones, axes])


def duration(path):
    """모든 음소 길이를 3프레임으로 예측 (ph_dur_pred[1,N])."""
    ins = [_vi('encoder_out', TensorProto.FLOAT, [1, 'N', 8]), _vi('x_masks', TensorProto.BOOL, [1, 'N']),
           _vi('ph_midi', TensorProto.INT64, [1, 'N']), _vi('word_div', TensorProto.INT64, [1, 'W']),
           _vi('word_dur', TensorProto.INT64, [1, 'W'])]
    k0 = helper.make_tensor('k0', TensorProto.FLOAT, [], [0.0])
    k3 = helper.make_tensor('k3', TensorProto.FLOAT, [], [3.0])
    nodes = [helper.make_node('Cast', ['ph_midi'], ['mf'], to=TensorProto.FLOAT),
             helper.make_node('Mul', ['mf', 'k0'], ['z']),
             helper.make_node('Add', ['z', 'k3'], ['ph_dur_pred'])]
    _save(nodes, ins, [_vi('ph_dur_pred', TensorProto.FLOAT, [1, 'N'])], path, [k0, k3])


def pitch_model(path):
    """모든 프레임 음높이를 MIDI 62로 예측 (pitch_pred[1,T]). note_dur 합 == T 검사 출력 포함."""
    ins = [_vi('encoder_out', TensorProto.FLOAT, [1, 'N', 8]), _vi('note_midi', TensorProto.FLOAT, [1, 'M']),
           _vi('note_dur', TensorProto.INT64, [1, 'M']), _vi('ph_dur', TensorProto.INT64, [1, 'N']),
           _vi('pitch', TensorProto.FLOAT, [1, 'T']), _vi('retake', TensorProto.BOOL, [1, 'T']),
           _vi('speedup', TensorProto.INT64, [1]), _vi('note_rest', TensorProto.BOOL, [1, 'M'])]
    k0 = helper.make_tensor('k0', TensorProto.FLOAT, [], [0.0])
    k62 = helper.make_tensor('k62', TensorProto.FLOAT, [], [62.0])
    nodes = [helper.make_node('Mul', ['pitch', 'k0'], ['z']), helper.make_node('Add', ['z', 'k62'], ['pitch_pred']),
             helper.make_node('ReduceSum', ['note_dur'], ['nsum'], keepdims=0),
             helper.make_node('ReduceSum', ['ph_dur'], ['psum'], keepdims=0)]
    _save(nodes, ins, [_vi('pitch_pred', TensorProto.FLOAT, [1, 'T']), _vi('nsum', TensorProto.INT64, []),
                       _vi('psum', TensorProto.INT64, [])], path, [k0, k62])


def variance(path):
    ins = [_vi('encoder_out', TensorProto.FLOAT, [1, 'N', 8]), _vi('ph_dur', TensorProto.INT64, [1, 'N']),
           _vi('pitch', TensorProto.FLOAT, [1, 'T']), _vi('energy', TensorProto.FLOAT, [1, 'T']),
           _vi('breathiness', TensorProto.FLOAT, [1, 'T']), _vi('retake', TensorProto.BOOL, [1, 'T', 2]),
           _vi('speedup', TensorProto.INT64, [1])]
    k = helper.make_tensor('k', TensorProto.FLOAT, [], [0.0])
    nodes = [helper.make_node('Mul', ['pitch', 'k'], ['z']),
             helper.make_node('Add', ['z', 'energy'], ['energy_pred']),
             helper.make_node('Add', ['z', 'breathiness'], ['breathiness_pred'])]
    _save(nodes, ins, [_vi('energy_pred', TensorProto.FLOAT, [1, 'T']),
                       _vi('breathiness_pred', TensorProto.FLOAT, [1, 'T'])], path, [k])


PHONEMES = ['SP', 'AP', 'a', 'eo', 'yeo', 'e', 'yo', 'n', 'h', 's', 'ng', 'k', 'l']
DICT = {
    'symbols': [{'symbol': s, 'type': 'vowel'} for s in ('a', 'eo', 'yeo', 'e', 'yo')]
    + [{'symbol': s, 'type': 'stop'} for s in ('n', 'h', 's', 'ng', 'k', 'l')],
    'entries': [{'grapheme': '안', 'phonemes': ['a', 'n']}, {'grapheme': '녕', 'phonemes': ['n', 'yeo', 'ng']},
                {'grapheme': '하', 'phonemes': ['h', 'a']}, {'grapheme': '세', 'phonemes': ['s', 'e']},
                {'grapheme': '요', 'phonemes': ['yo']}],
}


def make_voicebank(root, with_variance=True, with_speaker=True, with_dur=False, with_pitch=False, pitch_range=None):
    root = Path(root)
    (root / 'dsvocoder').mkdir(parents=True, exist_ok=True)
    (root / 'phonemes.txt').write_text('\n'.join(PHONEMES), encoding='utf-8')
    (root / 'dsdict-ko.yaml').write_text(yaml.safe_dump(DICT, allow_unicode=True), encoding='utf-8')
    extra = []
    cfg = {'phonemes': 'phonemes.txt', 'acoustic': 'acoustic.onnx', 'vocoder': 'nsf_hifigan',
           'sample_rate': 44100, 'hop_size': HOP, 'win_size': 2048, 'fft_size': 2048, 'num_mel_bins': BINS,
           'mel_base': 'e', 'use_key_shift_embed': True, 'use_speed_embed': True}
    extra += [('gender', TensorProto.FLOAT, [1, 'T']), ('velocity', TensorProto.FLOAT, [1, 'T'])]
    if pitch_range is not None:
        cfg['augmentation_args'] = {'random_pitch_shifting': {'range': list(pitch_range)}}
    if with_speaker:
        cfg['speakers'] = ['me']
        cfg['hidden_size'] = 4
        (root / 'me.emb').write_bytes(struct.pack('<4f', 0.1, 0.2, 0.3, 0.4))
        extra.append(('spk_embed', TensorProto.FLOAT, [1, 'T', 4]))
    if with_variance:
        cfg['use_energy_embed'] = True
        cfg['use_breathiness_embed'] = True
        extra += [('energy', TensorProto.FLOAT, [1, 'T']), ('breathiness', TensorProto.FLOAT, [1, 'T'])]
        vdir = root / 'dsvariance'
        vdir.mkdir(exist_ok=True)
        (vdir / 'phonemes.txt').write_text('\n'.join(PHONEMES), encoding='utf-8')
        (vdir / 'dsdict.yaml').write_text(yaml.safe_dump(DICT, allow_unicode=True), encoding='utf-8')
        (vdir / 'dsconfig.yaml').write_text(yaml.safe_dump({
            'phonemes': 'phonemes.txt', 'linguistic': 'linguistic.onnx', 'variance': 'variance.onnx',
            'predict_dur': True, 'predict_energy': True, 'predict_breathiness': True,
            'sample_rate': 44100, 'hop_size': HOP}), encoding='utf-8')
        linguistic(vdir / 'linguistic.onnx')
        variance(vdir / 'variance.onnx')
    if with_dur:
        d = root / 'dsdur'
        d.mkdir(exist_ok=True)
        (d / 'phonemes.txt').write_text('\n'.join(PHONEMES), encoding='utf-8')
        (d / 'dsdict-ko.yaml').write_text(yaml.safe_dump(DICT, allow_unicode=True), encoding='utf-8')
        (d / 'dsconfig.yaml').write_text(yaml.safe_dump({
            'phonemes': 'phonemes.txt', 'linguistic': 'linguistic.onnx', 'dur': 'dur.onnx', 'dur_type': 'rel',
            'sample_rate': 44100, 'hop_size': HOP}), encoding='utf-8')
        linguistic(d / 'linguistic.onnx')
        duration(d / 'dur.onnx')
    if with_pitch:
        d = root / 'dspitch'
        d.mkdir(exist_ok=True)
        (d / 'phonemes.txt').write_text('\n'.join(PHONEMES), encoding='utf-8')
        (d / 'dsdict.yaml').write_text(yaml.safe_dump(DICT, allow_unicode=True), encoding='utf-8')
        (d / 'dsconfig.yaml').write_text(yaml.safe_dump({
            'phonemes': 'phonemes.txt', 'linguistic': 'linguistic.onnx', 'pitch': 'pitch.onnx',
            'predict_dur': False, 'use_note_rest': True, 'sample_rate': 44100, 'hop_size': HOP}), encoding='utf-8')
        linguistic_ph(d / 'linguistic.onnx')
        pitch_model(d / 'pitch.onnx')
    acoustic(root / 'acoustic.onnx', extra)
    (root / 'dsconfig.yaml').write_text(yaml.safe_dump(cfg), encoding='utf-8')
    vocoder(root / 'dsvocoder' / 'vocoder.onnx')
    (root / 'dsvocoder' / 'vocoder.yaml').write_text(yaml.safe_dump({
        'model': 'vocoder.onnx', 'sample_rate': 44100, 'hop_size': HOP, 'win_size': 2048, 'fft_size': 2048,
        'num_mel_bins': BINS, 'mel_base': 'e', 'mel_scale': 'slaney'}), encoding='utf-8')
    return root
