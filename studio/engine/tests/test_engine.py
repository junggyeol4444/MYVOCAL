import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import audio  # noqa: E402
import fake_onnx  # noqa: E402
import fakes  # noqa: E402
import labeling  # noqa: E402
import korean_g2p as g2p  # noqa: E402
import score as sc  # noqa: E402
from main import Engine  # noqa: E402

SCORE = {'bpm': 120, 'notes': [
    {'start': 1, 'length': 1, 'pitch': 60, 'lyric': '안'},
    {'start': 2, 'length': 1, 'pitch': 62, 'lyric': '녕'},
    {'start': 3, 'length': 0.5, 'pitch': 64, 'lyric': '-'},
    {'start': 4, 'length': 1, 'pitch': 65, 'lyric': '하'},
    {'start': 8, 'length': 2, 'pitch': 67, 'lyric': '세'},
    {'start': 10, 'length': 1, 'pitch': 64, 'lyric': '요'},
]}


class G2PTest(unittest.TestCase):
    def test_syllables(self):
        self.assertEqual(g2p.syllable_to_phonemes('가'), (['g'], ['a']))
        self.assertEqual(g2p.syllable_to_phonemes('안'), ([], ['a', 'N']))
        self.assertEqual(g2p.syllable_to_phonemes('닭'), (['d'], ['a', 'K']))
        self.assertEqual(g2p.syllable_to_phonemes('왕'), ([], ['wa', 'NG']))
        self.assertEqual(g2p.syllable_to_phonemes('쁠'), (['pp'], ['eu', 'L']))
        with self.assertRaises(ValueError):
            g2p.syllable_to_phonemes('a')

    def test_pronounce(self):
        cases = {'먹어': '머거', '좋아': '조아', '않아': '아나', '좋고': '조코', '같이': '가치', '굳이': '구지',
                 '국물': '궁물', '신라': '실라', '칼날': '칼랄', '국밥': '국빱', '밝히다': '발키다', '굳히다': '구치다',
                 '놓는': '논는', '뚫는': '뚤른', '침략': '침냑', '국립': '궁닙', '닭이': '달기', '희망': '히망',
                 '읽어': '일거', '값이': '갑시', '꽃': '꼳', '안녕하세요': '안녕하세요', '앉아': '안자', '맑다': '막따'}
        for src, want in cases.items():
            self.assertEqual(''.join(g2p.pronounce(list(src))), want, src)

    def test_rules_in_score(self):
        s = {'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '먹'},
                                   {'start': 1, 'length': 1, 'pitch': 60, 'lyric': '어'},
                                   {'start': 4, 'length': 1, 'pitch': 60, 'lyric': '어'}]}
        self.assertIn('머 거', sc.score_to_ds(s)[0]['text'])          # 이어지면 연음
        self.assertTrue(sc.score_to_ds(s)[1]['text'].startswith('SP 어'))  # 쉼 뒤는 그대로
        s['korean_rules'] = False
        self.assertIn('먹 어', sc.score_to_ds(s)[0]['text'])

    def test_word_boundary_and_fixed(self):
        P = lambda txt, ws=None, fx=None: ''.join(g2p.pronounce(list(txt), ws, fx))
        self.assertEqual(P('맛없다', [0, 1, 0]), '마덥따')     # 띄어쓰기: 대표음 후 연음
        self.assertEqual(P('맛없다'), '마섭따')                # 띄어쓰기 없으면 일반 연음
        self.assertEqual(P('닭앞에', [0, 1, 0]), '다가페')
        self.assertEqual(P('밥하다', [0, 1, 0]), '바파다')     # 격음화는 단어 사이에도
        self.assertEqual(P('맛있다', fx=['마', '싣', '따']), '마싣따')
        s = {'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '맛'},
                                   {'start': 1, 'length': 1, 'pitch': 60, 'lyric': '없', 'ws': True},
                                   {'start': 2, 'length': 1, 'pitch': 60, 'lyric': '다', 'pron': '다'}]}
        self.assertIn('마 덥 다', sc.score_to_ds(s)[0]['text'])
        s['korean_rules'] = False
        self.assertIn('맛 없 다', sc.score_to_ds(s)[0]['text'])
        with self.assertRaises(sc.ScoreError):
            sc.validate_score({'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '가', 'pron': 'ga'}]})

    def test_dictionary(self):
        lines = g2p.build_dictionary_text().splitlines()
        self.assertEqual(len(lines), 11172)
        for line in lines:
            word, phs = line.split('\t')
            self.assertTrue(all('/' not in p for p in phs.split()))
            self.assertTrue(all(p in g2p.all_phonemes() for p in phs.split()))


class ScoreTest(unittest.TestCase):
    def test_ds(self):
        ds = sc.score_to_ds(SCORE)
        self.assertEqual(len(ds), 2)  # 5~8박 사이 1.5초 쉼에서 나뉨
        for seg in ds:
            ph = seg['ph_seq'].split()
            dur = [float(x) for x in seg['ph_dur'].split()]
            nd = [float(x) for x in seg['note_dur'].split()]
            self.assertEqual(len(ph), len(dur))
            self.assertEqual(sum(map(int, seg['ph_num'].split())), len(ph))
            self.assertAlmostEqual(sum(dur), sum(nd), places=4)
            self.assertTrue(all(d > 0 for d in dur))
            self.assertEqual(len(seg['note_seq'].split()), len(nd))
            self.assertEqual(len(seg['note_slur'].split()), len(nd))
            frames = len(seg['f0_seq'].split())
            self.assertAlmostEqual(frames * 0.005, sum(nd), delta=0.01)
        first = ds[0]
        self.assertAlmostEqual(first['offset'], 0.2)  # 0.5초 - 앞쉼 0.3
        self.assertTrue(first['ph_seq'].startswith('SP a N n yeo NG'))
        self.assertIn('1', first['note_slur'].split())
        self.assertIn('C4', first['note_seq'].split())

    def test_errors(self):
        bad = {'bpm': 120, 'notes': [{'start': 0, 'length': 2, 'pitch': 60, 'lyric': '가'},
                                     {'start': 1, 'length': 1, 'pitch': 62, 'lyric': '나'}]}
        with self.assertRaises(sc.ScoreError):
            sc.validate_score(bad)
        with self.assertRaises(sc.ScoreError):
            sc.validate_score({'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': 'ab'}]})
        with self.assertRaises(sc.ScoreError):
            sc.validate_score({'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '-'}]})

    def test_midi_roundtrip_import(self):
        import score_import
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 's.mid'
            p.write_bytes(sc.score_to_midi_bytes(SCORE))
            r = score_import.import_file(p)
            self.assertEqual(r['score']['bpm'], 120)
            got = [(n['start'], n['length'], n['pitch'], n['lyric']) for n in r['score']['notes']]
            want = [(n['start'], n['length'], n['pitch'], n['lyric']) for n in SCORE['notes']]
            self.assertEqual(got, want)

    def test_ustx_import(self):
        import score_import
        import yaml
        doc = {'name': 'x', 'ustx_version': '0.6', 'resolution': 480,
               'tempos': [{'position': 0, 'bpm': 120}, {'position': 1920, 'bpm': 60}],
               'voice_parts': [{'name': 'vocal', 'position': 480, 'notes': [
                   {'position': 0, 'duration': 480, 'tone': 60, 'lyric': '안'},
                   {'position': 480, 'duration': 480, 'tone': 62, 'lyric': '+'},
                   {'position': 480, 'duration': 480, 'tone': 55, 'lyric': 'a'},        # 화음 -> 빠짐
                   {'position': 1440, 'duration': 480, 'tone': 64, 'lyric': 'hello'},   # 한글 아님 -> 라
                   {'position': 1920, 'duration': 480, 'tone': 100, 'lyric': '녕'}]}]}  # 범위 밖
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 's.ustx'
            p.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding='utf-8')
            r = score_import.import_file(p)
            notes = r['score']['notes']
            self.assertEqual([n['lyric'] for n in notes], ['안', '-', '라', '녕'])
            self.assertEqual(notes[1]['pitch'], 62)
            self.assertEqual(notes[0]['start'], 1.0)
            # 템포 60으로 바뀐 뒤(1920틱=4박 지점)의 음: 실제 시간 유지 -> 120BPM 기준으로 길이 2배
            self.assertAlmostEqual(notes[3]['length'], 2.0)
            self.assertEqual(notes[3]['pitch'], 84)
            self.assertTrue(any('템포' in w for w in r['warnings']))
            sc.validate_score(r['score'])

    def test_midi(self):
        data = sc.score_to_midi_bytes(SCORE)
        self.assertEqual(data[:4], b'MThd')
        self.assertIn(b'MTrk', data)
        self.assertIn('녕'.encode('utf-8'), data)
        self.assertTrue(data.endswith(b'\x00\xff\x2f\x00'))


class CurvesTest(unittest.TestCase):
    def test_sample_and_gaps(self):
        import curves
        sc_ = curves.ScoreCurves({'bpm': 60, 'notes': [], 'curves': {
            'pitch': [[1.0, 1.0], [1.125, 1.0], [3.0, -1.0]], 'breathiness': [[0, 50]]}})
        v = sc_.values('pitch', [1.0, 1.0625, 2.0, 3.0, 5.0])
        self.assertEqual(list(v), [1.0, 1.0, 0.0, -1.0, 0.0])      # 1.125~3.0 사이는 너무 멀어서 기본값
        self.assertEqual(float(sc_.values('expr', [0])[0]), 100.0)  # 기본값
        out = sc_.apply_variance('breathiness', np.array([-30.0], np.float32), [0.0])
        self.assertAlmostEqual(float(out[0]), -24.0)               # -30 + 50*12/100
        out = sc_.apply_variance('breathiness', np.array([-2.0], np.float32), [0.0])
        self.assertEqual(float(out[0]), 0.0)                        # 0 위로는 제한

    def test_vibrato_and_ds(self):
        import curves
        s = {'bpm': 60, 'notes': [{'start': 1, 'length': 2, 'pitch': 69, 'lyric': '아',
                                   'vib': {'depth': 1.0, 'rate': 5, 'start': 0.0}}],
             'curves': {'pitch': [[0.0, 0.5], [0.1, 0.5], [0.2, 0.5], [0.3, 0.5]]}}
        c = curves.ScoreCurves(s)
        t = np.linspace(1.2, 2.8, 200)
        off = c.pitch_offset(t)
        self.assertGreater(off.max(), 0.8)
        self.assertLess(off.min(), -0.8)
        ds = sc.score_to_ds(s)
        f0 = [float(x) for x in ds[0]['f0_seq'].split()]
        self.assertGreater(max(f0), 440 * 2 ** (0.8 / 12))         # 비브라토가 f0에 들어감
        with self.assertRaises(sc.ScoreError):
            sc.validate_score({'bpm': 60, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '아',
                                                     'vib': {'depth': 5}}]})


class MasteringTest(unittest.TestCase):
    def test_chain_and_master(self):
        import mastering
        sr = 44100
        t = np.arange(sr * 6) / sr
        x = (0.5 * np.sin(2 * np.pi * 220 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.7 * t)))[:, None].astype('float32')
        v = mastering.vocal_chain(x, sr, {'eq': 'bright', 'comp': 'strong', 'reverb': 0.4})
        self.assertEqual(v.shape, (len(x), 2))                    # 리버브로 스테레오
        self.assertTrue(np.isfinite(v).all())
        y, info = mastering.master(v * 0.1, sr, {'lufs': -14, 'ceiling_db': -1})
        self.assertAlmostEqual(info['lufs_after'], -14, delta=0.5)
        self.assertLessEqual(info['peak_db'], -1.0 + 1e-3)
        self.assertLessEqual(info['true_peak_db'], -1.0 + 1e-3)
        loud, info2 = mastering.master(v * 4, sr, {'lufs': None, 'ceiling_db': -1})
        self.assertLessEqual(info2['peak_db'], -1.0 + 1e-3)       # 리미터만

    def test_true_peak(self):
        import mastering
        sr = 44100
        t = np.arange(sr * 3) / sr
        x = np.stack([0.9 * np.sin(2 * np.pi * 11025 * t + 0.785)] * 2, 1)   # 샘플 사이에 피크가 있는 신호
        self.assertGreater(mastering.true_peak_db(x, sr), 20 * np.log10(np.abs(x).max()) + 0.3)
        y, info = mastering.master(x * 3, sr, {'lufs': None, 'ceiling_db': -1})
        self.assertLessEqual(info['true_peak_db'], -1.0 + 1e-3)


class AudioTest(unittest.TestCase):
    def test_mix(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            sf.write(d / 'a.wav', np.ones((44100, 2), 'float32') * 0.8, 44100)
            sf.write(d / 'b.wav', np.ones(40000, 'float32') * 0.8, 40000)
            r = audio.mix([{'path': d / 'a.wav'}, {'path': d / 'b.wav', 'offset_sec': 0.5}], d / 'o.wav')
            y, sr = sf.read(d / 'o.wav')
            self.assertEqual(sr, 44100)
            self.assertEqual(y.shape[1], 2)
            self.assertAlmostEqual(r['seconds'], 1.5, places=2)
            self.assertLessEqual(np.abs(y).max(), 10 ** (-1 / 20) + 1e-3)


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.t = t
        fakes.make_acestep(t / 'ace')
        fakes.make_demucs(t / 'dem')
        fakes.make_applio(t / 'applio')
        fakes.make_diffsinger(t / 'ds')
        os.environ['PYTHONPATH'] = str(t / 'dem')
        self.events = []
        self.eng = Engine(t / 'data', self.events.append)
        py = sys.executable
        self.eng.settings.save({
            'acestep': {'python': py, 'root': str(t / 'ace'), 'lm_model': 'acestep-5Hz-lm-0.6B'},
            'demucs': {'python': py},
            'applio': {'python': py, 'root': str(t / 'applio')},
            'diffsinger': {'python': py, 'root': str(t / 'ds')},
            'onnx': {'python': py, 'device': 'cpu'},
            'mfa': {'command': str(fakes.make_mfa(t / 'mfa'))},
        })

    def tearDown(self):
        os.environ.pop('PYTHONPATH', None)
        self.tmp.cleanup()

    def call(self, method, params=None):
        r = self.eng.handle({'id': 1, 'method': method, 'params': params or {}})
        self.assertNotIn('error', r, r.get('error'))
        return r['result']

    def wait(self, job):
        self.assertTrue(self.eng.jobs.wait_idle(60))
        info = self.eng.jobs.jobs[job['id']].info()
        logs = '\n'.join(e['text'] for e in self.events if e.get('event') == 'log')
        self.assertEqual(info['status'], 'done', f"{info['error']}\n{logs}")
        return info['result']

    def test_tools_check(self):
        rep = self.call('tools.check')
        self.assertTrue(all(v['ok'] for v in rep.values()), rep)

    def test_train_then_song_with_my_voice(self):
        # 녹음 저장
        buf = io.BytesIO()
        sf.write(buf, np.zeros(48000, 'float32'), 48000, format='WAV')
        rec = self.call('recording.save', {'dataset': 'me', 'wav_base64': base64.b64encode(buf.getvalue()).decode()})
        self.assertTrue(Path(rec['path']).is_file())
        self.assertEqual(self.call('datasets.list')[0]['files'], 1)
        # 목소리 학습 (Applio 가짜)
        model = self.wait(self.call('voice.train', {'name': 'me', 'dataset': str(Path(rec['path']).parent)}))
        self.assertTrue(model['pth'].endswith('.pth'))
        self.assertTrue(model['index'].endswith('.index'))
        self.assertEqual(len(self.call('voices.list')), 1)
        # A: 곡 생성 + 내 목소리
        res = self.wait(self.call('song.create', {'caption': '발라드', 'lyrics': '[verse]\n안녕', 'duration': 30,
                                                  'voice': model}))
        self.assertTrue(Path(res['final']).is_file())
        y, sr = sf.read(res['final'])
        self.assertEqual(sr, 44100)
        got = json.loads((Path(res['folder']) / 'acestep' / 'received.json').read_text(encoding='utf-8'))
        self.assertEqual(got['params']['vocal_language'], 'ko')
        self.assertEqual(got['params']['lyrics'], '[verse]\n안녕')
        self.assertTrue(got['llm'])
        self.assertEqual(got['config']['audio_format'], 'wav')

    def test_score_diffsinger_with_mix(self):
        self.assertEqual(self.call('diffsinger.list'), ['myexp'])
        acc = self.t / 'acc.wav'
        sf.write(acc, np.zeros((44100 * 7, 2), 'float32'), 44100)
        res = self.wait(self.call('score.render', {'engine': 'diffsinger', 'score': SCORE,
                                                   'acoustic_exp': 'myexp', 'variance_exp': 'myexp',
                                                   'accompaniment': str(acc)}))
        self.assertTrue(res['final'].endswith('mix.wav'))
        self.assertGreater(sf.info(res['final']).duration, 5.0)

    def test_cover_and_repaint(self):
        src = self.t / 'src.wav'
        sf.write(src, np.zeros((44100, 2), 'float32'), 44100)
        res = self.wait(self.call('song.create', {'caption': 'jazz', 'lyrics': '라', 'task': 'repaint',
                                                  'src_audio': str(src), 'repaint_start': 1, 'repaint_end': 2}))
        got = json.loads((Path(res['folder']) / 'acestep' / 'received.json').read_text(encoding='utf-8'))
        self.assertEqual(got['params']['task_type'], 'repaint')
        self.assertEqual(got['params']['src_audio'], str(src))
        self.assertEqual(got['params']['repainting_end'], 2.0)
        self.assertEqual(got['params']['chunk_mask_mode'], 'explicit')
        res = self.wait(self.call('song.create', {'caption': 'rock', 'lyrics': '라', 'task': 'cover',
                                                  'src_audio': str(src), 'cover_strength': 0.3}))
        got = json.loads((Path(res['folder']) / 'acestep' / 'received.json').read_text(encoding='utf-8'))
        self.assertEqual((got['params']['task_type'], got['params']['audio_cover_strength']), ('cover', 0.3))
        r = self.eng.handle({'id': 3, 'method': 'song.create', 'params': {'caption': 'x', 'task': 'cover'}})
        job = r['result']
        self.eng.jobs.wait_idle(10)
        self.assertEqual(self.eng.jobs.jobs[job['id']].status, 'failed')  # 원본 오디오 없음

    def test_onnx_voicebank_render(self):
        vb = fake_onnx.make_voicebank(self.t / 'vb')
        acc = self.t / 'acc.wav'
        sf.write(acc, np.zeros((44100 * 7, 2), 'float32'), 44100)
        res = self.wait(self.call('score.render', {'engine': 'onnx', 'score': SCORE, 'voicebank': str(vb),
                                                   'accompaniment': str(acc), 'vocal_offset': 0.5}))
        self.assertTrue(res['vocal'].endswith('vocal.wav'))
        info = sf.info(res['vocal'])
        self.assertEqual(info.samplerate, 44100)
        self.assertGreater(info.duration, 5.0)

    def test_onnx_shapes(self):
        """가짜 acoustic 모델의 검사 출력으로 durations 합계 == f0 프레임 수 확인."""
        from onnx_voicebank import Voicebank
        vb = Voicebank(fake_onnx.make_voicebank(self.t / 'vb2', with_variance=True), device='cpu')
        notes = sc.validate_score(SCORE)
        offset, words = sc.build_phrase_words(sc._split_segments(notes)[0])
        captured = {}
        orig = vb.acoustic.run

        def spy(feeds):
            out = orig(feeds)
            captured.update(out)
            captured['feeds'] = feeds
            return out
        vb.acoustic.run = spy
        vb.render_phrase(words)
        self.assertEqual(int(captured['dsum']), int(captured['f0shape'][1]))
        self.assertEqual(captured['feeds']['spk_embed'].shape[1], int(captured['dsum']))
        self.assertIn('energy', captured['feeds'])
        # 사전에 없는 음절은 알기 쉬운 오류
        bad = {'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '뷁'}]}
        with self.assertRaises(Exception) as cm:
            vb.render_phrase(sc.build_phrase_words(sc._split_segments(sc.validate_score(bad))[0])[1])
        self.assertIn('붹', str(cm.exception))   # 받침 대표음 적용된 발음
        self.assertIn('뷁', str(cm.exception))   # 원래 가사도 함께 표시

    def test_autolabel(self):
        ds = self.t / 'rec'
        ds.mkdir()
        for i, text in enumerate(['안녕하세요', '먹어']):
            t = np.arange(48000 * 2) / 48000
            sf.write(ds / f'take_{i}.wav', (0.3 * np.sin(2 * np.pi * 220 * t)).astype('float32'), 48000)
        sf.write(ds / 'no_lyrics.wav', np.zeros(48000, 'float32'), 48000)
        files = self.call('dataset.files', {'path': str(ds)})
        self.assertEqual(len(files), 3)
        for f, text in zip(files[1:], ['안녕하세요', '먹어']):
            self.call('dataset.set_lyrics', {'path': f['path'], 'lyrics': text})
        res = self.wait(self.call('diffsinger.autolabel', {'dataset': str(ds)}))
        self.assertEqual(res['items'], 2)
        import csv
        rows = list(csv.DictReader(open(Path(res['raw_dir']) / 'transcriptions.csv', encoding='utf-8')))
        self.assertEqual(len(rows), 2)
        for row in rows:
            ph, du = row['ph_seq'].split(), [float(x) for x in row['ph_dur'].split()]
            self.assertEqual(len(ph), len(du))
            self.assertEqual(sum(map(int, row['ph_num'].split())), len(ph))
            self.assertEqual(len(row['note_seq'].split()), len(row['ph_num'].split()))
            self.assertAlmostEqual(sum(du), 2.0, places=3)
            self.assertAlmostEqual(sum(float(x) for x in row['note_dur'].split()), 2.0, places=3)
        meogeo = next(r for r in rows if r['name'] == 'take_1')
        self.assertEqual(meogeo['ph_seq'], 'SP m eo g eo SP')       # 음운 변동(연음) 적용
        self.assertIn('A3', meogeo['note_seq'].split())             # 220Hz 추정
        cfg = self.call('diffsinger.make_config', {'raw_dir': res['raw_dir'], 'kind': 'acoustic'})
        self.assertTrue(Path(cfg['config']).is_file())

    def test_onnx_dur_pitch_models(self):
        from onnx_voicebank import Voicebank
        root = fake_onnx.make_voicebank(self.t / 'vb3', with_dur=True, with_pitch=True)
        vb = Voicebank(root, device='cpu')
        self.assertIsNotNone(vb.duration)
        self.assertIsNotNone(vb.pitch)
        for seg in sc._split_segments(sc.validate_score(SCORE)):
            _, words = sc.build_phrase_words(seg)
            lay = vb.layout(words)
            total = sum(sum(n[1] for n in w['notes']) for w in words)
            self.assertAlmostEqual(sum(d for _, d in lay), total, places=4)
            self.assertTrue(all(d > 0 for _, d in lay))
        cap = {}
        prun, arun = vb.pitch.model.run, vb.acoustic.run
        vb.pitch.model.run = lambda f: (cap.update(r := prun(f)) or r)
        vb.acoustic.run = lambda f: (cap.update({'f0': f['f0']}) or arun(f))
        _, words = sc.build_phrase_words(sc._split_segments(sc.validate_score(SCORE))[0])
        vb.render_phrase(words)
        self.assertEqual(int(cap['nsum']), int(cap['psum']))                  # 음표 길이 합 == 프레임 수
        self.assertAlmostEqual(float(cap['f0'][0, 20]), 293.665, places=2)    # 예측 음높이(MIDI 62) 사용
        off = Voicebank(root, device='cpu', use_dur=False, use_pitch=False)
        self.assertIsNone(off.duration)
        self.assertIsNone(off.pitch)
        res = self.wait(self.call('score.render', {'engine': 'onnx', 'score': SCORE, 'voicebank': str(root),
                                                   'use_dur': True, 'use_pitch': True}))
        self.assertTrue(Path(res['vocal']).is_file())

    def test_label_edit(self):
        ds = self.t / 'rec2'
        ds.mkdir()
        t = np.arange(48000 * 2) / 48000
        sf.write(ds / 'a.wav', (0.3 * np.sin(2 * np.pi * 220 * t)).astype('float32'), 48000)
        (ds / 'a.lab').write_text('먹어', encoding='utf-8')
        res = self.wait(self.call('diffsinger.autolabel', {'dataset': str(ds)}))
        raw = res['raw_dir']
        self.assertEqual(self.call('labels.list', {'raw_dir': raw})[0]['name'], 'a')
        lab = self.call('labels.get', {'raw_dir': raw, 'name': 'a', 'columns': 400})
        self.assertEqual(len(lab['peaks']), 400)
        self.assertEqual(lab['ph_seq'], ['SP', 'm', 'eo', 'g', 'eo', 'SP'])
        dur = lab['ph_dur'][:]
        dur[1] += 0.1
        dur[2] -= 0.1                                            # 경계 이동
        seq = ['SP', 'm', 'eo', 'k', 'eo', 'SP']                  # 음소 수정
        saved = self.call('labels.save', {'raw_dir': raw, 'name': 'a', 'ph_seq': seq, 'ph_dur': dur})
        self.assertEqual(saved['ph_seq'], ' '.join(seq))
        self.assertEqual(saved['ph_num'], '2 2 1 1')              # SP+m / eo+k / eo / SP
        again = self.call('labels.get', {'raw_dir': raw, 'name': 'a'})
        self.assertAlmostEqual(again['ph_dur'][1], dur[1], places=5)
        r = self.eng.handle({'id': 9, 'method': 'labels.save',
                             'params': {'raw_dir': raw, 'name': 'a', 'ph_seq': ['SP', 'zz'], 'ph_dur': [1, 1]}})
        self.assertIn('zz', r['error'])
        r = self.eng.handle({'id': 9, 'method': 'labels.save',
                             'params': {'raw_dir': raw, 'name': 'a', 'ph_seq': ['SP'], 'ph_dur': [5]}})
        self.assertIn('녹음 길이', r['error'])

    def test_multitrack_fx_master(self):
        model = {'name': 'me', 'pth': str(self.t / 'me.pth'), 'index': ''}
        Path(model['pth']).write_bytes(b'x')
        acc = self.t / 'acc2.wav'
        sf.write(acc, (0.2 * np.random.default_rng(1).standard_normal((44100 * 7, 2))).astype('float32'), 44100)
        harmony = {'bpm': 120, 'notes': [{**n, 'pitch': n['pitch'] + 4} for n in SCORE['notes']]}
        tracks = [{'name': '메인', 'score': SCORE, 'voice': model, 'gain_db': 0, 'pan': 0},
                  {'name': '화음', 'score': harmony, 'gain_db': -6, 'pan': 0.5},
                  {'name': '꺼짐', 'score': SCORE, 'mute': True}]
        res = self.wait(self.call('score.render', {
            'engine': 'diffsinger', 'acoustic_exp': 'myexp', 'tracks': tracks, 'accompaniment': str(acc),
            'vocal_fx': {'eq': 'bright', 'comp': 'light', 'reverb': 0.2}, 'master': {'lufs': -14, 'ceiling_db': -1}}))
        self.assertEqual([t['name'] for t in res['tracks']], ['메인', '화음'])
        self.assertIn('my_vocals', res['tracks'][0])
        self.assertNotIn('my_vocals', res['tracks'][1])
        info = sf.info(res['final'])
        self.assertEqual(info.channels, 2)
        self.assertAlmostEqual(res['loudness'], -14, delta=0.5)
        r = self.eng.handle({'id': 1, 'method': 'score.render', 'params': {
            'engine': 'diffsinger', 'tracks': [{'name': 'x', 'score': {'bpm': 120, 'notes': []}}]}})
        self.assertIn('[x]', r['error'])
        r = self.eng.handle({'id': 1, 'method': 'score.render', 'params': {
            'engine': 'diffsinger', 'tracks': [{'name': 'x', 'score': SCORE, 'mute': True}]}})
        self.assertIn('트랙', r['error'])

    def test_per_track_engine(self):
        vb = fake_onnx.make_voicebank(self.t / 'vbt')
        guide = self.t / 'guide.wav'
        sf.write(guide, np.zeros(44100 * 4, 'float32'), 44100)
        tracks = [{'name': 'ds트랙', 'score': SCORE},                                   # 공통(diffsinger)
                  {'name': 'onnx트랙', 'score': SCORE, 'engine': 'onnx', 'voicebank': str(vb)},
                  {'name': '가이드트랙', 'score': SCORE, 'engine': 'guide', 'guide_wav': str(guide)}]
        res = self.wait(self.call('score.render', {'engine': 'diffsinger', 'acoustic_exp': 'myexp', 'tracks': tracks}))
        outs = [t['vocal'] for t in res['tracks']]
        self.assertTrue(outs[0].endswith(os.path.join('track01', 'acoustic', 'vocal.wav')))
        self.assertTrue(outs[1].endswith(os.path.join('onnx', 'vocal.wav')))
        self.assertEqual(outs[2], str(guide))
        r = self.eng.handle({'id': 1, 'method': 'score.render', 'params': {
            'engine': 'diffsinger', 'tracks': [{'name': 'x', 'score': SCORE, 'engine': 'nope'}]}})
        self.assertIn('합성 방식', r['error'])

    def test_variance_curves_ckpt(self):
        s = dict(SCORE, curves={'energy': [[b / 16, 50] for b in range(0, 250)],
                                'tension': [[b / 16, 50] for b in range(0, 250)]})
        res = self.wait(self.call('score.render', {'engine': 'diffsinger', 'score': s,
                                                   'acoustic_exp': 'myexp', 'variance_exp': 'myexp'}))
        final_ds = json.loads((Path(res['folder']) / 'score_final.ds').read_text(encoding='utf-8'))
        energy = [float(x) for x in final_ds[0]['energy'].split()]
        self.assertAlmostEqual(energy[50], -14.0, places=3)          # -20 + 50*12/100
        logs = '\n'.join(e['text'] for e in self.events if e.get('event') == 'log')
        self.assertIn('적용하지 못한 곡선: tension', logs)            # 가짜 모델은 tension 예측 안 함

    def test_first_note_consonant_dur_model(self):
        from onnx_voicebank import Voicebank
        vb = Voicebank(fake_onnx.make_voicebank(self.t / 'vbd', with_dur=True), device='cpu')
        s = {'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '하'},
                                   {'start': 1, 'length': 1, 'pitch': 62, 'lyric': '세'}]}
        seg = sc._split_segments(sc.validate_score(s))[0]
        offset, words = sc.build_phrase_words(seg, allow_negative=True)
        self.assertAlmostEqual(offset, -0.3)
        self.assertTrue(words[0]['rest'])                               # 앞 쉼이 생겨 'h'가 그 끝에 붙음
        calls = []
        orig = vb.duration.layout
        vb.duration.layout = lambda *a: (calls.append(1), orig(*a))[1]
        lay = vb.layout(words)
        self.assertEqual(calls, [1])                                    # 규칙 방식이 아니라 길이 예측 사용
        self.assertEqual([p for p, _ in lay][:2], ['SP', 'h'])
        wav, sr = vb.render([(offset, words)])
        self.assertGreater(len(wav) / sr, 1.0)                          # 0초 이전 부분은 잘려도 소리는 남음

    def test_curves_in_renders(self):
        from onnx_voicebank import Voicebank
        import curves
        vb = Voicebank(fake_onnx.make_voicebank(self.t / 'vb4'), device='cpu')
        s = dict(SCORE, curves={'pitch': [[b / 16, 1.0] for b in range(0, 200)],
                                'breathiness': [[b / 16, 100] for b in range(0, 200)]})
        cap = {}
        arun = vb.acoustic.run
        vb.acoustic.run = lambda f: (cap.update(f) or arun(f))
        notes = sc.validate_score(s)
        offset, words = sc.build_phrase_words(sc._split_segments(notes)[0])
        vb.render_phrase(words, offset=offset, curves=curves.ScoreCurves(s))
        f0 = cap['f0'][0]
        self.assertAlmostEqual(float(f0[30]), 261.626 * 2 ** (1 / 12), places=1)   # C4 + 1반음
        self.assertTrue(np.allclose(cap['breathiness'][0], 0.0))                   # 0 + 12 -> 0으로 제한
        res = self.wait(self.call('score.render', {'engine': 'diffsinger', 'score': s,
                                                   'acoustic_exp': 'myexp', 'variance_exp': 'myexp'}))
        final_ds = json.loads((Path(res['folder']) / 'score_final.ds').read_text(encoding='utf-8'))
        plain = sc.score_to_ds(SCORE)
        self.assertGreater(float(final_ds[0]['f0_seq'].split()[100]), float(plain[0]['f0_seq'].split()[100]))

    def test_lora_train_and_use(self):
        songs = self.t / 'songs'
        songs.mkdir()
        for name in ('a', 'b'):
            sf.write(songs / f'{name}.wav', np.zeros(44100, 'float32'), 44100)
        (songs / 'a.lyrics.txt').write_text('[verse]\n안녕', encoding='utf-8')
        (songs / 'b.caption.txt').write_text('lofi piano', encoding='utf-8')
        res = self.wait(self.call('lora.train', {'name': 'mystyle', 'folder': str(songs), 'epochs': 2,
                                                  'caption': 'korean ballad'}))
        cfg = json.loads((Path(res['path']) / 'adapter_config.json').read_text())
        self.assertEqual(cfg, {'r': 16, 'opt': 'adamw8bit', 'offload': True})     # 8~12GB용 기본값
        seen = json.loads((Path(res['folder']) / 'tensors' / 'seen.json').read_text(encoding='utf-8'))
        self.assertEqual(seen[0]['lyrics'], '[verse]\n안녕')
        self.assertFalse(seen[0]['is_instrumental'])
        self.assertEqual(seen[0]['caption'], 'korean ballad')
        self.assertEqual(seen[1]['caption'], 'lofi piano')
        loras = self.call('lora.list')
        self.assertEqual((loras[0]['name'], loras[0]['type']), ('mystyle', 'lora'))
        job = self.call('lora.train', {'name': 'mylokr', 'folder': str(songs), 'epochs': 3, 'adapter': 'lokr'})
        seen_progress = []
        self.eng.jobs.jobs[job['id']].manager.emit = lambda e, f=self.eng.jobs.emit: (
            seen_progress.append(e['job']['progress']) if e.get('event') == 'job' else None) or f(e)
        lk = self.wait(job)
        self.assertEqual(lk['type'], 'lokr')
        self.assertEqual(json.loads((Path(lk['path']) / 'lokr_weights.safetensors').read_text()), {'dim': 64, 'alpha': 128})
        self.assertEqual({l['name']: l['type'] for l in self.call('lora.list')}, {'mystyle': 'lora', 'mylokr': 'lokr'})
        song_k = self.wait(self.call('song.create', {'caption': 'x', 'lyrics': '라', 'lora': lk['path']}))
        got_k = json.loads((Path(song_k['folder']) / 'acestep' / 'received.json').read_text(encoding='utf-8'))
        self.assertEqual(got_k['lora'], lk['path'])
        song = self.wait(self.call('song.create', {'caption': 'x', 'lyrics': '라', 'lora': loras[0]['path'],
                                                   'lora_scale': 0.7, 'master': {'lufs': -14}}))
        got = json.loads((Path(song['folder']) / 'acestep' / 'received.json').read_text(encoding='utf-8'))
        self.assertEqual((got['lora'], got['lora_scale'], got['use_lora'], got['llm']),
                         (loras[0]['path'], 0.7, True, False))
        self.assertTrue(song['final'].endswith('mastered.wav'))

    def test_history_survives_restart(self):
        job = self.wait(self.call('audio.mix', {'tracks': [{'path': str(self._wav())}]}))
        self.assertTrue(job['path'].endswith('mix.wav'))
        again = Engine(self.t / 'data', lambda e: None)
        kinds = [j['kind'] for j in again.jobs.list()]
        self.assertIn('mix', kinds)
        jid = again.jobs.list()[-1]['id']
        again.handle({'id': 1, 'method': 'jobs.forget', 'params': {'id': jid}})
        self.assertNotIn(jid, [j['id'] for j in again.jobs.list()])

    def _wav(self):
        p = self.t / 'one.wav'
        sf.write(p, np.zeros(4410, 'float32'), 44100)
        return p

    def test_errors_reported(self):
        r = self.eng.handle({'id': 2, 'method': 'score.render',
                             'params': {'engine': 'diffsinger', 'score': {'bpm': 1, 'notes': []}}})
        self.assertIn('error', r)
        job = self.call('voice.convert', {'input': '/없음.wav', 'voice': {'pth': '/x.pth'}})
        self.eng.jobs.wait_idle(10)
        self.assertEqual(self.eng.jobs.jobs[job['id']].status, 'failed')

    def test_make_config(self):
        raw = self.t / 'raw'
        (raw / 'wavs').mkdir(parents=True)
        (raw / 'wavs' / 'a.wav').write_bytes(b'')
        (raw / 'transcriptions.csv').write_text('name,ph_seq,ph_dur\n')
        r = self.call('diffsinger.make_config', {'raw_dir': str(raw), 'kind': 'acoustic'})
        import yaml
        cfg = yaml.safe_load(Path(r['config']).read_text(encoding='utf-8'))
        self.assertEqual(cfg['dictionaries'], {'ko': r['dictionary']})
        self.assertEqual(cfg['datasets'][0]['language'], 'ko')
        self.assertEqual(cfg['max_batch_frames'], 50000)  # 템플릿 값 유지
        job = self.call('diffsinger.train', {'config': r['config'], 'exp_name': 'my_ko'})
        self.wait(job)


class ProgressTest(unittest.TestCase):
    def test_parse_and_emit(self):
        from jobs import JobManager, parse_progress
        self.assertEqual(parse_progress(' 45%|####  | 9/20 [00:01<00:02]'), 0.45)
        self.assertEqual(parse_progress('Epoch 3/100 loss=0.2'), 0.03)
        self.assertIsNone(parse_progress('2024/11 날짜'))
        events = []
        mgr = JobManager(events.append)
        script = 'import time\nfor i in range(1, 5):\n    print(f"Epoch {i}/4", flush=True)\n    time.sleep(0.6)\n'

        def run(job, p):
            job.set_step(1, 2, '학습')
            job.run_tool([sys.executable, '-c', script])
        mgr.submit('x', {}, run)
        self.assertTrue(mgr.wait_idle(20))
        prog = [e['job']['progress'] for e in events if e.get('event') == 'job' and e['job']['status'] == 'running']
        self.assertTrue(any(0.5 < p < 1.0 for p in prog), prog)           # 단계 1/2 안에서 올라감


class CancelTest(unittest.TestCase):
    def test_cancel_running_tool(self):
        import time
        from jobs import JobManager
        mgr = JobManager(lambda e: None)
        job = mgr.submit('slow', {}, lambda j, p: j.run_tool([sys.executable, '-c', 'import time; time.sleep(30)']))
        queued = mgr.submit('next', {}, lambda j, p: 'never')
        time.sleep(1.0)
        mgr.cancel(queued['id'])
        t0 = time.time()
        mgr.cancel(job['id'])
        self.assertTrue(mgr.wait_idle(10))
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(mgr.jobs[job['id']].status, 'cancelled')
        self.assertEqual(mgr.jobs[queued['id']].status, 'cancelled')


class ProtocolTest(unittest.TestCase):
    def test_stdio(self):
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, str(ENGINE / 'main.py'), '--data-dir', d],
                               input='{"id":1,"method":"ping"}\n{"id":2,"method":"nope"}\n'
                                     '{"id":3,"method":"shutdown"}\n',
                               capture_output=True, text=True, encoding='utf-8', timeout=30)
            lines = [json.loads(x) for x in p.stdout.splitlines()]
            self.assertEqual(lines[0]['event'], 'ready')
            self.assertEqual(lines[1]['result']['version'], '0.1.0')
            self.assertIn('error', lines[2])
            self.assertTrue(lines[3]['result'])


if __name__ == '__main__':
    unittest.main()
