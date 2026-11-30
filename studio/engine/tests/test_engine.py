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
import fakes  # noqa: E402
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

    def test_midi(self):
        data = sc.score_to_midi_bytes(SCORE)
        self.assertEqual(data[:4], b'MThd')
        self.assertIn(b'MTrk', data)
        self.assertIn('녕'.encode('utf-8'), data)
        self.assertTrue(data.endswith(b'\x00\xff\x2f\x00'))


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
