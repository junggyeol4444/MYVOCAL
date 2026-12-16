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
import melody  # noqa: E402
import mv_video  # noqa: E402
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
                 '읽어': '일거', '값이': '갑씨', '꽃': '꼳', '안녕하세요': '안녕하세요', '앉아': '안자', '맑다': '막따'}
        for src, want in cases.items():
            self.assertEqual(''.join(g2p.pronounce(list(src))), want, src)

    def test_standard_examples(self):
        """표준 발음법(제9~17항·제19~21항·제23항) 예시. 젊다·밟는 은 형태소 분석이 있어야 맞음 (장음 표시 생략)."""
        import korean_morph as km
        cases = [
            ('닦다', '닥따'), ('옷', '옫'), ('있다', '읻따'), ('젖', '젇'), ('빚다', '빋따'), ('꽃', '꼳'), ('쫓다', '쫃따'), ('솥', '솓'),
            ('뱉다', '밷따'), ('앞', '압'), ('덮다', '덥따'), ('넋', '넉'), ('넋과', '넉꽈'), ('여덟', '여덜'), ('외곬', '외골'), ('값', '갑'),
            ('없다', '업따'), ('닭', '닥'), ('흙과', '흑꽈'), ('맑다', '막따'), ('늙지', '늑찌'), ('삶', '삼'), ('젊다', '점따'),
            ('읊고', '읍꼬'), ('읊다', '읍따'), ('놓고', '노코'), ('좋던', '조턴'), ('쌓지', '싸치'), ('많고', '만코'), ('않던', '안턴'),
            ('닳지', '달치'), ('각하', '가카'), ('먹히다', '머키다'), ('밝히다', '발키다'), ('맏형', '마텽'), ('좁히다', '조피다'), ('넓히다', '널피다'),
            ('꽂히다', '꼬치다'), ('앉히다', '안치다'), ('숱하다', '수타다'), ('닿소', '다쏘'), ('많소', '만쏘'), ('싫소', '실쏘'), ('놓는', '논는'),
            ('쌓네', '싼네'), ('않네', '안네'), ('않는', '안는'), ('뚫네', '뚤레'), ('뚫는', '뚤른'), ('낳은', '나은'), ('놓아', '노아'),
            ('쌓이다', '싸이다'), ('많아', '마나'), ('않은', '아는'), ('닳아', '다라'), ('싫어도', '시러도'), ('깎아', '까까'), ('옷이', '오시'),
            ('있어', '이써'), ('낮이', '나지'), ('꽂아', '꼬자'), ('꽃을', '꼬츨'), ('쫓아', '쪼차'), ('밭에', '바테'), ('앞으로', '아프로'),
            ('덮이다', '더피다'), ('넋이', '넉씨'), ('앉아', '안자'), ('닭을', '달글'), ('젊어', '절머'), ('곬이', '골씨'), ('핥아', '할타'),
            ('읊어', '을퍼'), ('값을', '갑쓸'), ('없어', '업써'), ('곧이듣다', '고지듣따'), ('굳이', '구지'), ('미닫이', '미다지'), ('땀받이', '땀바지'),
            ('밭이', '바치'), ('벼훑이', '벼훌치'), ('굳히다', '구치다'), ('닫히다', '다치다'), ('묻히다', '무치다'), ('먹는', '멍는'), ('국물', '궁물'),
            ('깎는', '깡는'), ('키읔만', '키응만'), ('몫몫이', '몽목씨'), ('긁는', '긍는'), ('흙만', '흥만'), ('닫는', '단는'), ('짓는', '진는'),
            ('옷맵시', '온맵씨'), ('있는', '인는'), ('맞는', '만는'), ('젖멍울', '전멍울'), ('쫓는', '쫀는'), ('꽃망울', '꼰망울'), ('붙는', '분는'),
            ('놓는', '논는'), ('잡는', '잠는'), ('밥물', '밤물'), ('앞마당', '암마당'), ('밟는', '밤는'), ('읊는', '음는'), ('없는', '엄는'),
            ('값매다', '감매다'), ('담력', '담녁'), ('침략', '침냑'), ('강릉', '강능'), ('항로', '항노'), ('대통령', '대통녕'), ('막론', '망논'),
            ('백리', '뱅니'), ('협력', '혐녁'), ('십리', '심니'), ('난로', '날로'), ('신라', '실라'), ('천리', '철리'), ('광한루', '광할루'),
            ('대관령', '대괄령'), ('칼날', '칼랄'), ('물난리', '물랄리'), ('할는지', '할른지'), ('닳는', '달른'), ('뚫는', '뚤른'), ('핥네', '할레'),
            ('국밥', '국빱'), ('깎다', '깍따'), ('넋받이', '넉빠지'), ('삯돈', '삭똔'), ('닭장', '닥짱'), ('칡범', '칙뻠'), ('뻗대다', '뻗때다'),
            ('옷고름', '옫꼬름'), ('있던', '읻떤'), ('꽂고', '꼳꼬'), ('꽃다발', '꼳따발'), ('낯설다', '낟썰다'), ('밭갈이', '받까리'), ('솥전', '솓쩐'),
            ('곱돌', '곱똘'), ('덮개', '덥깨'), ('옆집', '엽찝'), ('넓죽하다', '넙쭈카다'), ('읊조리다', '읍쪼리다'), ('값지다', '갑찌다'),
            ('희망', '히망'), ('무늬', '무니'), ('띄어쓰기', '띠어쓰기'), ('씌어', '씨어'), ('틔어', '티어'), ('희어', '히어'), ('유희', '유히'),
        ]
        morph_only = {'젊다', '밟는'}
        for src, want in cases:
            sy = list(src)
            if src in morph_only:
                if km.available():
                    self.assertEqual(''.join(g2p.pronounce(sy, hints=km.analyze(sy))), want, src)
                continue
            self.assertEqual(''.join(g2p.pronounce(sy)), want, src)
        P = lambda txt, ws: ''.join(g2p.pronounce(list(txt), ws))
        self.assertEqual(P('옷한벌', [0, 1, 1]), '오탄벌')      # 제12항 붙임 2 (단어 사이)
        self.assertEqual(P('낮한때', [0, 1, 0]), '나탄때')
        self.assertEqual(P('꽃한송이', [0, 1, 1, 0]), '꼬탄송이')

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
                   {'position': 480, 'duration': 480, 'tone': 55, 'lyric': 'a'},        # 화음 -> 화음 층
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
            # 템포 변화는 그대로 유지 (4박에서 60 BPM), 음표는 파일의 박 위치 그대로
            self.assertEqual(r['score']['bpm'], 120)
            self.assertEqual(r['score']['tempos'], [[4.0, 60.0]])
            self.assertEqual((notes[3]['start'], notes[3]['length']), (5.0, 1.0))
            self.assertEqual(notes[3]['pitch'], 84)
            self.assertEqual(r['harmony'], [[{'start': 2.0, 'length': 1.0, 'pitch': 55, 'lyric': '라'}]])
            secs = sc.validate_score(r['score'])
            self.assertAlmostEqual(secs[3]['start'], 3.0)    # 4박(2초) + 1박(60 BPM, 1초)
            self.assertAlmostEqual(secs[3]['end'], 4.0)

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
        fakes.make_imagegen(t / 'dem', t / 'tagger')
        (t / 'anime.safetensors').write_bytes(b'x')
        os.environ['PYTHONPATH'] = str(t / 'dem')
        os.environ['FAKE_IMAGE_LOG'] = str(t / 'image_log.jsonl')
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
            'imagegen': {'python': py, 'checkpoint': str(t / 'anime.safetensors'), 'tagger': str(t / 'tagger'),
                         'config': str(t / 'tagger'), 'device': 'cpu'},
            'ffmpeg': {'command': 'ffmpeg'},
        })

    def tearDown(self):
        os.environ.pop('PYTHONPATH', None)
        os.environ.pop('FAKE_IMAGE_LOG', None)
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

    def test_tempo_morph_gender_end_to_end(self):
        """템포 변화 + 형태소 규칙 + gender/velocity 를 DiffSinger·ONNX 렌더 흐름 전체에서 확인."""
        import yaml
        import korean_morph as km
        (self.t / 'ds' / 'checkpoints' / 'myexp' / 'config.yaml').write_text(yaml.safe_dump({
            'use_key_shift_embed': True, 'use_speed_embed': True,
            'augmentation_args': {'random_pitch_shifting': {'range': [-5, 5]}}}))
        pts = lambda v: [[k / 4, v] for k in range(0, 41)]
        s = {'bpm': 120, 'tempos': [[2, 60]], 'korean_morph': True, 'notes': [
            {'start': 0, 'length': 1, 'pitch': 60, 'lyric': '신'}, {'start': 1, 'length': 1, 'pitch': 60, 'lyric': '고'},
            {'start': 2, 'length': 1, 'pitch': 62, 'lyric': '가', 'ws': True},
            {'start': 3, 'length': 1, 'pitch': 62, 'lyric': '다'}],
            'curves': {'gender': pts(30), 'velocity': pts(150)}}
        res = self.wait(self.call('score.render', {'engine': 'diffsinger', 'score': s, 'acoustic_exp': 'myexp'}))
        final = json.loads(next(Path(res['folder']).rglob('score_final.ds')).read_text(encoding='utf-8'))
        self.assertIn('gender', final[0])
        self.assertIn('velocity', final[0])
        total = sum(float(x) for x in final[0]['note_dur'].split())
        self.assertAlmostEqual(final[0]['offset'] + total, 3.0 + sc.TAIL_SEC, places=3)   # 2박(1초) + 2박(60BPM, 2초)
        logs = '\n'.join(e['text'] for e in self.events if e.get('event') == 'log')
        self.assertIn('곡선 적용: gender, velocity', logs)
        if km.available():
            self.assertIn('꼬', final[0]['text'])
        vb = fake_onnx.make_voicebank(self.t / 'vbe', with_variance=False, pitch_range=(-5, 5))
        d = dict(fake_onnx.DICT)                     # 가짜 사전에 이 악보의 발음 음절 추가
        d['entries'] = d['entries'] + [{'grapheme': g, 'phonemes': ph} for g, ph in (
            ('신', ['s', 'e', 'n']), ('꼬', ['k', 'yo']), ('고', ['k', 'yo']), ('가', ['k', 'a']), ('다', ['n', 'a']))]
        (vb / 'dsdict-ko.yaml').write_text(yaml.safe_dump(d, allow_unicode=True), encoding='utf-8')
        res2 = self.wait(self.call('score.render', {'engine': 'onnx', 'score': s, 'voicebank': str(vb)}))
        self.assertGreater(sf.info(res2['vocal']).duration, 3.0)
        args = json.loads((Path(res2['vocal']).parent / 'onnx_args.json').read_text(encoding='utf-8'))
        self.assertEqual([n.get('said') for n in args['score']['notes']],
                         ['신', '꼬' if km.available() else '고', '가', '다'])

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

    def test_cover_extract_rmvpe_and_yin(self):
        src = self.t / 'song.wav'
        sf.write(src, np.zeros((44100, 2), 'float32'), 44100)
        res = self.wait(self.call('cover.extract', {'input': str(src), 'lyrics': '안녕', 'bpm': 100}))
        notes = res['score']['notes']
        # 가짜 Demucs 보컬 = 440Hz(A4=69) 3초 -> 한 음을 두 음절로 나눔
        self.assertEqual([n['lyric'] for n in notes], ['안', '녕'])
        self.assertEqual({n['pitch'] for n in notes}, {69})
        self.assertEqual(res['score']['bpm'], 100.0)
        self.assertTrue(Path(res['midi']).is_file() and Path(res['score_path']).is_file())
        self.assertTrue(Path(res['accompaniment']).is_file())
        sc.validate_score(res['score'])
        yin = self.wait(self.call('cover.extract', {'input': str(src), 'f0_method': 'yin', 'transpose': -12}))
        self.assertEqual({n['pitch'] for n in yin['score']['notes']}, {57})
        self.assertTrue(any('라' in w for w in yin['warnings']))
        r = self.eng.handle({'id': 2, 'method': 'cover.extract', 'params': {'input': str(src), 'transpose': 3}})
        self.assertIn('옥타브', r['error'])

    def test_cover_resing_and_acestep(self):
        src = self.t / 'song.wav'
        sf.write(src, np.zeros((44100, 2), 'float32'), 44100)
        voice = {'name': 'me', 'pth': str(self.t / 'me.pth'), 'index': ''}
        Path(voice['pth']).write_bytes(b'x')
        res = self.wait(self.call('cover.create', {'input': str(src), 'method': 'resing', 'lyrics': '라라',
                                                   'engine': 'diffsinger', 'acoustic_exp': 'myexp',
                                                   'variance_exp': 'myexp', 'voice': voice,
                                                   'master': {'lufs': -14}}))
        self.assertTrue(res['final'].endswith('mix.wav'))
        self.assertTrue(Path(res['my_vocals']).is_file())
        self.assertEqual([n['lyric'] for n in res['score']['notes']], ['라', '라'])
        # AI 커버 + 원곡 반주 유지
        res = self.wait(self.call('cover.create', {'input': str(src), 'method': 'acestep', 'caption': 'acoustic',
                                                   'lyrics': '라', 'cover_strength': 0.4, 'voice': voice,
                                                   'keep_accompaniment': True}))
        got = json.loads((Path(res['folder']) / 'acestep' / 'received.json').read_text(encoding='utf-8'))
        self.assertEqual((got['params']['task_type'], got['params']['audio_cover_strength']), ('cover', 0.4))
        self.assertEqual(got['params']['src_audio'], str(src))
        self.assertIn('original_stems', res['original']['accompaniment'])
        self.assertTrue(Path(res['final']).is_file())
        # 목소리 없이 AI 커버만
        res = self.wait(self.call('cover.create', {'input': str(src), 'method': 'acestep', 'caption': 'x', 'lyrics': '라'}))
        self.assertEqual(res['final'], res['song'])
        r = self.eng.handle({'id': 3, 'method': 'cover.create', 'params': {'input': str(src), 'method': 'x'}})
        self.assertIn('커버 방식', r['error'])

    def image_log(self):
        p = self.t / 'image_log.jsonl'
        return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.is_file() else []

    def png(self, name, size=(640, 480)):
        from PIL import Image
        p = self.t / name
        Image.new('RGB', size, (30, 60, 90)).save(p)
        return str(p)

    def test_mv_analyze_stylize_draw(self):
        keys = [x['key'] for x in self.call('mv.poses_list')]
        self.assertIn('sing_mic', keys)
        art = self.png('char.png', (500, 800))
        res = self.wait(self.call('mv.analyze', {'image': art}))
        self.assertEqual([t for t, _ in res['general']], ['long hair', 'standing', 'red eyes', '^_^'])
        self.assertEqual([t for t, _ in res['character']], ['hatsune miku'])
        self.assertEqual(res['prompt'], 'hatsune miku, long hair, red eyes, ^_^')   # 자세 태그(standing)는 뺌
        # 사진 -> 그림
        photo = self.png('me.jpg', (1200, 900))
        res = self.wait(self.call('mv.stylize', {'images': [photo], 'style': 'anime style', 'strength': 0.6, 'seed': 7}))
        self.assertEqual(len(res['images']), 1)
        call = [x for x in self.image_log() if x['event'] == 'call'][-1]
        self.assertEqual((call['mode'], call['strength'], call['seed']), (3, 0.6, 7))
        w, h = call['size']
        self.assertTrue(w % 64 == 0 and h % 64 == 0 and abs(w / h - 4 / 3) < 0.1, call['size'])
        # 그림 -> 여러 자세 (분석 태그 + 자세 설명)
        res = self.wait(self.call('mv.draw', {'reference': res['images'][0], 'size': '16:9', 'ip_scale': 0.6,
                                              'poses': [{'key': 'sing_mic'}, {'key': 'both_up', 'closeup': True}],
                                              'prompt': 'stage lights'}))
        self.assertEqual(len(res['images']), 2)
        self.assertIn('hatsune miku', res['tags'])
        calls = [x for x in self.image_log() if x['event'] == 'call'][-2:]
        self.assertEqual([c['mode'] for c in calls], [0, 0])
        self.assertEqual(calls[0]['size'], [1344, 768])
        self.assertIn('holding microphone', calls[0]['prompt'])
        self.assertIn('stage lights', calls[0]['prompt'])
        self.assertIn('close-up', calls[1]['prompt'])
        self.assertEqual(calls[0]['ip_scale'], 0.6)
        self.assertTrue(Path(res['folder'], 'pose_01_skeleton.png').is_file())
        self.assertTrue(all(x['config'] == str(self.t / 'tagger') for x in self.image_log() if x['event'] == 'single_file'))
        loads = [x for x in self.image_log() if x['event'] == 'load']
        self.assertIn('image_encoder', loads[-1]['parts'])
        for bad in ({'reference': art, 'poses': [{'key': 'nope'}]}, {'reference': art, 'poses': [{'key': 'stand'}], 'size': '4:3'},
                    {'reference': art, 'poses': []}, {'reference': art, 'poses': ['stand']}):
            r = self.eng.handle({'id': 5, 'method': 'mv.draw', 'params': bad})
            self.assertIn('error', r)   # 작업 등록 전에 바로 오류
        r = self.eng.handle({'id': 4, 'method': 'mv.stylize', 'params': {'images': [str(self.t / 'x.txt')]}})
        self.assertIn('error', r)

    def test_mv_lyrics_and_video(self):
        song = self.t / 'song.wav'
        sf.write(song, np.zeros((44100 * 5, 2), 'float32'), 44100)
        # 자동: 가짜 Demucs 보컬(3초 한 소절)에 가사 두 줄을 글자 수 비율로
        res = self.wait(self.call('mv.lyrics_timing', {'audio': str(song), 'lyrics': '[Verse]\n안녕\n반가워요', 'f0_method': 'yin'}))
        self.assertEqual([x['text'] for x in res['lines']], ['안녕', '반가워요'])
        self.assertEqual(len(res['phrases']), 1)
        a, b = res['phrases'][0]
        self.assertAlmostEqual(res['lines'][0]['start'], a, places=2)
        self.assertAlmostEqual(res['lines'][1]['end'], b, places=2)
        self.assertAlmostEqual(res['lines'][0]['end'] - a, (b - a) * 2 / 6, places=2)
        self.assertTrue(Path(res['lrc']).read_text(encoding='utf-8').startswith('[00:0'))
        res = self.wait(self.call('mv.lyrics_timing', {'timing': 'lrc', 'lrc': '[00:01.00]첫 줄\n[00:03.50]둘째 줄'}))
        self.assertEqual(res['lines'][1], {'start': 3.5, 'end': 7.5, 'text': '둘째 줄'})
        # 영상
        imgs = [self.png('a.png', (800, 1200)), self.png('b.jpg', (1600, 900))]
        lines = [{'start': 0.5, 'end': 2.0, 'text': '안녕 {하세요}'}, {'start': 2.5, 'end': 4.5, 'text': '반가워요'}]
        res = self.wait(self.call('mv.video', {'audio': str(song), 'images': imgs, 'lines': lines, 'title': '제목',
                                               'artist': '독고필', 'wave': True, 'preset': 'ultrafast', 'crf': 30}))
        out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,width,height:format=duration',
                              '-of', 'json', res['video']], capture_output=True, text=True, check=True)
        info = json.loads(out.stdout)
        v = [x for x in info['streams'] if x['codec_type'] == 'video'][0]
        self.assertEqual((v['width'], v['height']), (1920, 1080))
        self.assertTrue(any(x['codec_type'] == 'audio' for x in info['streams']))
        self.assertAlmostEqual(float(info['format']['duration']), 5.0, delta=0.15)
        ass = (Path(res['folder']) / 'lyrics.ass').read_text(encoding='utf-8')
        self.assertIn('안녕 (하세요)', ass)
        self.assertIn('독고필', ass)
        for bad in ({'audio': str(song), 'images': []}, {'audio': str(song), 'images': imgs, 'size': '4:3'},
                    {'audio': str(song), 'images': imgs, 'color': 'red'}, {'audio': str(song), 'images': [str(song)]}):
            r = self.eng.handle({'id': 6, 'method': 'mv.video', 'params': bad})
            self.assertIn('error', r)
        job = self.call('mv.video', {'audio': str(song), 'images': imgs, 'lines': [{'start': 9, 'end': 10, 'text': 'x'}]})
        self.eng.jobs.wait_idle(30)
        self.assertIn('시간이 올바르지', self.eng.jobs.jobs[job['id']].error)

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



class MelodyTest(unittest.TestCase):
    SR = 16000

    def tone(self, midi, sec):
        t = np.arange(int(sec * self.SR)) / self.SR
        f = 440 * 2 ** ((midi - 69) / 12)
        env = np.minimum(1, np.minimum(t / 0.02, (sec - t) / 0.03))
        return sum(0.3 / k * np.sin(2 * np.pi * f * k * t) for k in range(1, 6)) * env

    def run_extract(self, y, lyrics='', bpm=120):
        f0, _ = melody.yin_f0(y)
        return melody.extract(f0, melody.frame_rms_db(y, len(f0)), lyrics, bpm)

    def test_segment_repeated_and_phrases(self):
        sil = np.zeros(int(0.5 * self.SR))
        y = np.concatenate([self.tone(60, .4), self.tone(62, .4), self.tone(64, .35), self.tone(64, .35),
                            sil, self.tone(67, .8)])
        f0, _ = melody.yin_f0(y)
        notes = melody.segment_notes(f0, melody.frame_rms_db(y, len(f0)))
        self.assertEqual([n['pitch'] for n in notes], [60, 62, 64, 64, 67])   # 같은 음 반복도 나눔
        self.assertAlmostEqual(notes[-1]['start'], 2.0, delta=0.05)
        r = self.run_extract(y, '도레 미미\n솔')
        self.assertEqual([n['lyric'] for n in r['score']['notes']], ['도', '레', '미', '미', '솔'])
        self.assertTrue(r['score']['notes'][2].get('ws'))
        self.assertEqual(r['warnings'], [])

    def test_vibrato_and_glide(self):
        sr = self.SR

        def sing(curve):
            ph = 2 * np.pi * np.cumsum(440 * 2 ** ((curve - 69) / 12)) / sr
            return sum(0.3 / k * np.sin(ph * k) for k in range(1, 6))
        t = np.arange(int(1.2 * sr)) / sr
        y = sing(64 + 0.6 * np.sin(2 * np.pi * 5.5 * t))
        f0, _ = melody.yin_f0(y)
        self.assertEqual([n['pitch'] for n in melody.segment_notes(f0, melody.frame_rms_db(y, len(f0)))], [64])
        c = np.concatenate([np.full(int(.5 * sr), 60.), np.linspace(60, 65, int(.08 * sr)), np.full(int(.5 * sr), 65.)])
        y = sing(c)
        f0, _ = melody.yin_f0(y)
        self.assertEqual([n['pitch'] for n in melody.segment_notes(f0, melody.frame_rms_db(y, len(f0)))], [60, 65])

    def test_many_notes(self):
        rng = np.random.default_rng(1)
        parts, truth, t = [], [], 0.0
        for i in range(120):
            m = int(rng.integers(55, 72))
            if truth and truth[-1][1] == m:
                m += 2
            d = float(rng.uniform(.2, .5))
            parts.append(self.tone(m, d))
            truth.append((t, m))
            t += d
            if i % 8 == 7:
                parts.append(np.zeros(int(.4 * self.SR)))
                t += .4
        y = np.concatenate(parts)
        f0, _ = melody.yin_f0(y)
        notes = melody.segment_notes(f0, melody.frame_rms_db(y, len(f0)))
        hit = sum(1 for st, m in truth if any(abs(n['start'] - st) < 0.06 and n['pitch'] == m for n in notes))
        self.assertGreaterEqual(hit, 115)

    def test_lyrics_more_and_fewer(self):
        notes = [{'start': 0.0, 'end': 0.5, 'pitch': 60}, {'start': 0.5, 'end': 1.0, 'pitch': 62},
                 {'start': 1.0, 'end': 2.0, 'pitch': 64}]
        w = []
        out = melody.assign_lyrics(notes, [{'syll': '아', 'ws': False}, {'syll': '이', 'ws': False}], w)
        self.assertEqual([n['lyric'] for n in out].count('-'), 1)       # 남는 음표는 이어 부르기
        self.assertEqual(out[0]['lyric'], '아')
        out = melody.assign_lyrics(notes, [{'syll': c, 'ws': False} for c in '가나다라'], w)
        self.assertEqual([n['lyric'] for n in out], ['가', '나', '다', '라'])   # 긴 음표를 나눔
        out = melody.assign_lyrics(notes[:1], [{'syll': c, 'ws': False} for c in '가나다라마'], w)
        self.assertTrue(any('뺐습니다' in x for x in w))
        lines, skipped = melody.parse_lyrics('[Verse]\nHello 안녕, 세상!\n')
        self.assertEqual(skipped, 5)
        self.assertEqual([s['syll'] for s in lines[0]], ['안', '녕', '세', '상'])
        self.assertTrue(lines[0][2]['ws'])

    def test_score_valid_and_errors(self):
        notes = [{'start': 0.0, 'end': 0.5, 'pitch': 60, 'lyric': '-'}, {'start': 0.5, 'end': 0.52, 'pitch': 60, 'lyric': '라'}]
        s = melody.to_score(notes, 90)
        sc.validate_score(s)
        self.assertEqual(len(s['notes']), 1)
        self.assertEqual(s['notes'][0]['lyric'], '라')                  # 첫 음은 이어 부르기가 될 수 없음
        with self.assertRaises(melody.MelodyError):
            melody.to_score(notes, 500)
        with self.assertRaises(melody.MelodyError):
            melody.extract(np.zeros(100), np.zeros(100))



class MvVideoTest(unittest.TestCase):
    def test_lrc_and_times(self):
        lines = mv_video.parse_lrc('[ti:x]\n[00:10.5]둘\n[00:02.00][00:20.00]하나\n[00:30.00]')
        self.assertEqual([(x['start'], x['text']) for x in lines], [(2.0, '하나'), (10.5, '둘'), (20.0, '하나')])
        self.assertEqual(lines[1]['end'], 20.0)
        self.assertEqual(mv_video.parse_lrc(mv_video.to_lrc(lines))[0]['text'], '하나')
        self.assertEqual(mv_video.lyric_lines('[Chorus]\n\n 가 나 \n[x]다'), ['가 나', '다'])
        same = mv_video.lyric_times(['가', '나'], [(1, 2), (5, 6)])
        self.assertEqual([(x['start'], x['end']) for x in same], [(1, 2), (5, 6)])
        split = mv_video.lyric_times(['가나', '다라마바'], [(0, 3), (10, 13), (20, 23)])   # 소리 9초를 2:4 로
        self.assertEqual([(x['start'], x['end']) for x in split], [(0, 3), (10, 23)])   # 둘째 줄은 다음 소절에서 시작
        split = mv_video.lyric_times(['가', '나다', '라'], [(0, 8)])
        self.assertEqual([(x['start'], x['end']) for x in split], [(0, 2), (2, 6), (6, 8)])
        with self.assertRaises(mv_video.VideoError):
            mv_video.lyric_times(['가'], [])

    def test_schedule_and_ass(self):
        plan = mv_video.schedule(3, 60.0)
        self.assertEqual(sum(d for _, _, d in plan), 60.0)
        self.assertEqual([k for k, _, _ in plan], [0, 1, 2])
        lines = [{'start': t, 'end': t + 2, 'text': 'x'} for t in (3, 8, 21, 30, 41)]
        plan = mv_video.schedule(2, 50.0, lines)
        self.assertTrue(all(a in (0.0, 21, 41) for _, a, _ in plan), plan)          # 가사 줄 시작에서 장면 바꿈
        plan = mv_video.schedule(2, 21.0, per_image=5)
        self.assertEqual([k for k, _, _ in plan], [0, 1, 0, 1])
        self.assertAlmostEqual(plan[-1][2], 6.0)                                      # 짧은 끝 장면은 앞과 합침
        ass = mv_video.build_ass([{'start': 61.234, 'end': 63, 'text': 'a\\b {c}\nd'}], (1920, 1080), color='#FF8800')
        self.assertIn('0:01:01.23', ass)
        self.assertIn('a\\\\b (c)\\Nd', ass)
        self.assertIn('&H000088FF', ass)
        with self.assertRaises(mv_video.VideoError):
            mv_video.build_ass([], (10, 10), position='left')
        cmd = mv_video.build_command('ffmpeg', ['a.png', 'b.png'], 's.wav', [(0, 0, 5.0), (1, 5.0, 5.0)], (1920, 1080), 'l.ass')
        graph = cmd[cmd.index('-filter_complex') + 1]
        self.assertIn('xfade=transition=fade:duration=1.0:offset=5.000', graph)
        self.assertEqual(cmd[cmd.index('-i') - 1], '6.000')                           # 첫 그림 = 5초 + 겹침 1초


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


def _raw_midi(notes, tpq=480, bpm=120):
    """화음이 있는 형식 0 MIDI (notes: [(시작박, 길이박, 음높이, 가사 또는 None)])."""
    import struct as st
    ev = [(0, -1, b'\xff\x51\x03' + int(60_000_000 / bpm).to_bytes(3, 'big'))]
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
        body += sc._vlq(tick - last) + data
        last = tick
    body += b'\x00\xff\x2f\x00'
    return b'MThd' + st.pack('>IHHH', 6, 0, 1, tpq) + b'MTrk' + st.pack('>I', len(body)) + bytes(body)


class TempoTest(unittest.TestCase):
    def test_tempo_map(self):
        import tempo
        tm = tempo.TempoMap({'bpm': 120, 'tempos': [[4, 60], [8, 240]]})
        self.assertAlmostEqual(tm.to_sec(4), 2.0)
        self.assertAlmostEqual(tm.to_sec(5), 3.0)
        self.assertAlmostEqual(tm.to_sec(8), 6.0)
        self.assertAlmostEqual(tm.to_sec(10), 6.5)
        self.assertAlmostEqual(tm.to_beat(3.0), 5.0)
        self.assertAlmostEqual(tm.to_beat(6.5), 10.0)
        self.assertAlmostEqual(tm.to_sec(-1), -0.5)          # 0박 앞은 처음 템포로
        b = np.linspace(0, 12, 97)
        self.assertTrue(np.allclose(tm.to_beat(tm.to_sec(b)), b))
        for bad in ([[0, 90]], [[4, 90], [4, 100]], [[4, 10]], [['x', 90]], [[4]]):
            with self.assertRaises(tempo.TempoError):
                tempo.TempoMap({'bpm': 120, 'tempos': bad})
        with self.assertRaises(sc.ScoreError):
            sc.validate_score({'bpm': 120, 'tempos': [[0, 90]], 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '가'}]})

    def test_score_curves_midi_with_tempos(self):
        s = {'bpm': 120, 'tempos': [[4, 60]], 'notes': [
            {'start': 3, 'length': 2, 'pitch': 60, 'lyric': '가'},
            {'start': 5, 'length': 1, 'pitch': 62, 'lyric': '나', 'vib': {'depth': 1, 'rate': 5, 'start': 0}}]}
        notes = sc.validate_score(s)
        self.assertAlmostEqual(notes[0]['start'], 1.5)
        self.assertAlmostEqual(notes[0]['end'], 3.0)       # 3~4박 0.5초 + 4~5박 1초
        self.assertAlmostEqual(notes[1]['end'], 4.0)
        import curves
        c = curves.ScoreCurves({**s, 'curves': {'pitch': [[5.0, 1.0], [5.25, 1.0]]}})
        self.assertAlmostEqual(c.vibratos[0][0], 3.0)
        self.assertAlmostEqual(c.vibratos[0][1], 4.0)
        self.assertEqual(float(c.values('pitch', [3.125])[0]), 1.0)   # 3.125초 = 5.125박
        ds = sc.score_to_ds(s)
        self.assertAlmostEqual(sum(float(x) for x in ds[0]['note_dur'].split()), 4.0 - ds[0]['offset'] + sc.TAIL_SEC, places=4)
        import score_import
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 't.mid'
            data = sc.score_to_midi_bytes(s)
            self.assertEqual(data.count(b'\xff\x51\x03'), 2)
            p.write_bytes(data)
            r = score_import.import_file(p)
            self.assertEqual(r['score']['bpm'], 120)
            self.assertEqual(r['score']['tempos'], [[4.0, 60.0]])
            self.assertEqual([(n['start'], n['length']) for n in r['score']['notes']], [(3.0, 2.0), (5.0, 1.0)])

    def test_midi_tempo_events_order_and_clamp(self):
        """형식 1: 템포는 0번 트랙, 같은 틱 두 개면 파일 순서상 나중 것, 첫 템포 전은 120, 범위 밖은 바꿈."""
        import struct as st
        import score_import

        def trk(events):
            body, last = bytearray(), 0
            for tick, data in events:
                body += sc._vlq(tick - last) + data
                last = tick
            body += b'\x00\xff\x2f\x00'
            return b'MTrk' + st.pack('>I', len(body)) + bytes(body)
        tempo = lambda bpm: b'\xff\x51\x03' + int(60_000_000 / bpm).to_bytes(3, 'big')
        t0 = trk([(960, tempo(90)), (960, tempo(100)), (1920, tempo(10)), (2880, tempo(100))])
        t1 = trk([(0, bytes([0x90, 60, 90])), (480, bytes([0x80, 60, 0])), (960, bytes([0x90, 62, 90])), (1440, bytes([0x80, 62, 0]))])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'f1.mid'
            p.write_bytes(b'MThd' + st.pack('>IHHH', 6, 1, 2, 480) + t0 + t1)
            r = score_import.import_file(p)
        self.assertEqual(r['score']['bpm'], 120)
        self.assertEqual(r['score']['tempos'], [[2.0, 100.0], [4.0, 20.0], [6.0, 100.0]])
        self.assertTrue(any('범위' in w for w in r['warnings']))

    def test_chord_layers(self):
        import score_import
        notes = [(0, 2, 72, '사'), (0, 2, 67, None), (0, 2, 64, None), (2, 1, 74, '랑'), (2, 1, 65, None), (3, 1, 76, '해')]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'c.mid'
            p.write_bytes(_raw_midi(notes))
            r = score_import.import_file(p)
        mel = [(n['start'], n['pitch'], n['lyric']) for n in r['score']['notes']]
        self.assertEqual(mel, [(0.0, 72, '사'), (2.0, 74, '랑'), (3.0, 76, '해')])    # 예전 단음 결과와 같음
        harm = [[(n['start'], n['pitch'], n['lyric']) for n in layer] for layer in r['harmony']]
        self.assertEqual(harm, [[(0.0, 67, '사'), (2.0, 65, '랑')], [(0.0, 64, '사')]])   # 같은 시각 가사 공유
        self.assertNotIn('tempos', r['score'])
        for layer in r['harmony']:
            sc.validate_score({'bpm': r['score']['bpm'], 'notes': layer})


class PronunciationTest(unittest.TestCase):
    def test_fixed_neighbors(self):
        P = lambda txt, fx: ''.join(g2p.pronounce(list(txt), None, fx))
        self.assertEqual(P('각도', ['각', None]), '각또')      # 직접 지정한 음절은 그대로, 뒤 음절은 경음화
        self.assertEqual(P('국물', [None, '물']), '궁물')      # 앞 음절 비음화
        self.assertEqual(P('닭이', ['닭', None]), '닭이')      # 직접 지정한 음절이 바뀌는 변동(연음)은 안 함
        self.assertEqual(P('먹어', [None, '어']), '먹어')      # 연음은 직접 지정한 '어'를 바꾸므로 적용 안 함
        self.assertEqual(P('각도', ['각', '도']), '각도')      # 둘 다 직접 지정

    def test_hints(self):
        P = lambda txt, h, ws=None: ''.join(g2p.pronounce(list(txt), ws, hints=h))
        self.assertEqual(P('신고', {'tense': {1}}), '신꼬')
        self.assertEqual(P('솜이불', {'n_insert': {1}}), '솜니불')
        self.assertEqual(P('꽃잎', {'n_insert': {1}}), '꼰닙')
        self.assertEqual(P('솔잎', {'n_insert': {1}}), '솔립')
        self.assertEqual(P('맑게', {'rk': {0}}), '말께')
        self.assertEqual(P('밟고', {'balp': {0}, 'tense': {1}}), '밥꼬')
        self.assertEqual(P('밟는', {'balp': {0}}), '밤는')
        self.assertEqual(P('밟아', {'balp': {0}}), '발바')
        self.assertEqual(P('않고', {'tense': {1}}), '안코')            # 격음화가 먼저
        self.assertEqual(P('할것을', {'tense': {1}}, [0, 1, 0]), '할꺼슬')
        self.assertEqual(P('옷입다', {'n_insert': {1}}, [0, 1, 0]), '온닙따')   # ㄴ 첨가는 단어 경계 연음보다 먼저
        self.assertEqual(''.join(g2p.pronounce(list('신고'), fixed=[None, '고'], hints={'tense': {1}})), '신고')

    def test_hints_from_tokens(self):
        """Kiwi 분석 결과를 고정해 둔 토큰으로 규칙 단서 확인 (분석기 없이 실행)."""
        import korean_morph as km

        def H(text, toks):
            sylls, pos = [], {}
            for i, ch in enumerate(text):
                if ch != ' ':
                    pos[i] = len(sylls)
                    sylls.append(ch)
            return {k: sorted(v) for k, v in km.hints_from_tokens(toks, sylls, pos).items() if v}

        T = lambda *a: list(a)
        self.assertEqual(H('신고 가다', T(('신', 'VV', 0, 1), ('고', 'EC', 1, 1), ('가', 'VV', 3, 1), ('다', 'EF', 4, 1))), {'tense': [1]})
        self.assertEqual(H('신도 샀다', T(('신', 'NNG', 0, 1), ('도', 'JX', 1, 1), ('사', 'VV', 3, 1), ('었', 'EP', 3, 1), ('다', 'EF', 4, 1))), {})
        self.assertEqual(H('넓게', T(('넓', 'VA', 0, 1), ('게', 'EC', 1, 1))), {'tense': [1]})
        self.assertEqual(H('감기다', T(('감기', 'VV', 0, 2), ('다', 'EF', 2, 1))), {})
        self.assertEqual(H('안다', T(('알', 'VV', 0, 1), ('ᆫ다', 'EF', 0, 2))), {})
        self.assertEqual(H('할 것을', T(('하', 'VV', 0, 1), ('ᆯ', 'ETM', 0, 1), ('것', 'NNB', 2, 1), ('을', 'JKO', 3, 1))), {'tense': [1]})
        self.assertEqual(H('먹을 것', T(('먹', 'VV', 0, 1), ('을', 'ETM', 1, 1), ('것', 'NNB', 3, 1))), {'tense': [2]})
        self.assertEqual(H('할수록', T(('하', 'VV', 0, 1), ('ᆯ수록', 'EC', 0, 3))), {'tense': [1]})
        self.assertEqual(H('할게', T(('하', 'VV', 0, 1), ('ᆯ', 'ETM', 0, 1), ('것', 'NNB', 1, 1), ('이', 'JKS', 1, 1))), {'tense': [1]})
        self.assertEqual(H('할 일', T(('하', 'VV', 0, 1), ('ᆯ', 'ETM', 0, 1), ('일', 'NNG', 2, 1))), {'n_insert': [1]})
        self.assertEqual(H('맨입', T(('맨', 'XPN', 0, 1), ('입', 'NNG', 1, 1))), {'n_insert': [1]})
        self.assertEqual(H('불일치', T(('불', 'XPN', 0, 1), ('일치', 'NNG', 1, 2))), {})
        self.assertEqual(H('송별연', T(('송별', 'NNG', 0, 2), ('연', 'NNG', 2, 1))), {})
        self.assertEqual(H('영업용', T(('영업', 'NNG', 0, 2), ('용', 'XSN', 2, 1))), {'n_insert': [2]})
        self.assertEqual(H('꽃이 피는', T(('꽃', 'NNG', 0, 1), ('이', 'JKS', 1, 1), ('피', 'VV', 3, 1), ('는', 'ETM', 4, 1))), {})
        self.assertEqual(H('맑게', T(('맑', 'VA', 0, 1), ('게', 'EC', 1, 1))), {'rk': [0]})
        self.assertEqual(H('밟고', T(('밟', 'VV', 0, 1), ('고', 'EC', 1, 1))), {'tense': [1], 'balp': [0]})
        self.assertEqual(H('옷 입다', T(('옷', 'NNG', 0, 1), ('입', 'VV-R', 2, 1), ('다', 'EF', 3, 1))), {'n_insert': [1]})
        self.assertEqual(H('밤이야', T(('밤', 'NNG', 0, 1), ('이', 'VCP', 1, 1), ('야', 'EF', 2, 1))), {})

    def test_with_kiwi(self):
        import korean_morph as km
        if not km.available():
            self.skipTest('kiwipiepy 없음')
        cases = {'신고 가다': '신꼬가다', '앉고': '안꼬', '넓게': '널께', '할 것을': '할꺼슬', '할수록': '할쑤록',
                 '맨입': '맨닙', '맑게': '말께', '밟고': '밥꼬', '먹은 엿': '머근녇', '송별연': '송벼련', '꽃이 피는': '꼬치피는'}
        for text, want in cases.items():
            sylls, ws = [], []
            for w in text.split():
                for k, ch in enumerate(w):
                    ws.append(k == 0 and bool(sylls))
                    sylls.append(ch)
            got = ''.join(g2p.pronounce(sylls, ws, hints=km.analyze(sylls, ws)))
            self.assertEqual(got, want, text)
        self.assertEqual(labeling.lyric_syllables('신고 가다'), list('신꼬가다'))

    def test_score_pronunciations(self):
        import korean_morph as km
        s = {'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '신'},
                                   {'start': 1, 'length': 1, 'pitch': 60, 'lyric': '고'},
                                   {'start': 2, 'length': 1, 'pitch': 60, 'lyric': '-'},
                                   {'start': 3, 'length': 1, 'pitch': 60, 'lyric': '가', 'ws': True},
                                   {'start': 4, 'length': 1, 'pitch': 60, 'lyric': '다'}]}
        want = ['신', '꼬' if km.available() else '고', None, '가', '다']
        self.assertEqual(sc.pronunciations(s), want)
        self.assertEqual(sc.pronunciations({**s, 'korean_morph': False}), ['신', '고', None, '가', '다'])
        r = sc.resolve_pronunciation(s)
        self.assertEqual([n.get('said') for n in r['notes']], want)
        self.assertNotIn('said', s['notes'][0])                       # 원본은 그대로
        # 외부 렌더러: 미리 계산한 발음을 그대로 씀 (형태소 분석 규칙을 꺼도)
        notes = sc.validate_score({**r, 'korean_morph': False})
        _, words = sc.build_phrase_words(sc._split_segments(notes)[0], morph=False)
        self.assertEqual([w['syll'] for w in words if not w['rest']], [x for x in want if x])
        self.assertEqual(sc.resolve_pronunciation({**s, 'korean_rules': False})['notes'][1].get('said'), None)
        self.assertEqual(labeling.lyric_syllables('맛 없다'), list('마덥따'))   # 띄어쓰기 = 단어 경계


class F0Test(unittest.TestCase):
    def test_yin(self):
        from scipy.signal import sawtooth
        sr = 44100
        rng = np.random.default_rng(0)
        t = np.arange(sr) / sr
        for f in (82.4, 110.0, 220.0, 440.0, 880.0):
            y = 0.3 * sawtooth(2 * np.pi * f * t) + 0.003 * rng.standard_normal(len(t))
            f0, step = labeling.estimate_f0(y, sr)
            v = f0[20:-20]
            self.assertTrue((v > 0).all(), f)
            self.assertLess(float(np.max(np.abs(v / f - 1))), 0.01, f)
        f0, _ = labeling.estimate_f0(np.zeros(sr), sr)
        self.assertFalse((f0 > 0).any())
        f0, _ = labeling.estimate_f0(0.3 * rng.standard_normal(sr), sr)
        self.assertLess(float((f0 > 0).mean()), 0.05)
        # 프레임 i 의 중심 = i*hop: 220Hz 0.5초 -> 쉼 0.25초 -> 330Hz
        y = np.concatenate([0.3 * sawtooth(2 * np.pi * 220 * np.arange(sr // 2) / sr), np.zeros(sr // 4),
                            0.3 * sawtooth(2 * np.pi * 330 * np.arange(sr // 2) / sr)])
        f0, step = labeling.estimate_f0(y, sr)
        self.assertAlmostEqual(f0[int(0.25 / step)], 220, delta=2)
        self.assertEqual(f0[int(0.62 / step)], 0)
        self.assertAlmostEqual(f0[int(1.0 / step)], 330, delta=3)
        self.assertEqual(labeling.note_for_span(f0, step, 0.0, 0.5), 'A3')
        # 직류 치우침이 있는 녹음: 조용한 구간은 무성음
        y = np.concatenate([0.3 * np.sin(2 * np.pi * 220 * t[:sr // 2]) + 0.2, np.full(sr // 2, 0.2)])
        f0, step = labeling.estimate_f0(y, sr)
        self.assertAlmostEqual(float(np.median(f0[10:int(0.45 / step)])), 220, delta=1)
        self.assertFalse((f0[int(0.6 / step):] > 0).any())
        self.assertFalse((labeling.estimate_f0(np.full(sr, 0.5), sr)[0] > 0).any())


class TruePeakFilterTest(unittest.TestCase):
    def test_bs1770_filter(self):
        import mastering
        h = mastering.TRUE_PEAK_PHASES
        self.assertEqual(h.shape, (4, 12))
        self.assertTrue(np.array_equal(h[3], h[0][::-1]))         # 표의 대칭
        self.assertTrue(np.array_equal(h[2], h[1][::-1]))
        x = np.zeros(1000)
        x[500] = 1.0
        self.assertAlmostEqual(mastering.true_peak_db(x, 48000), 20 * np.log10(0.97216796875), places=6)
        n = np.arange(48000)
        x = np.sin(np.pi * n / 2 + np.pi / 4)                    # 샘플 피크 -3.01dB, 실제 최대 1.0
        self.assertGreater(mastering.true_peak_db(x, 48000), -0.5)


class GenderVelocityTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _score(self):
        pts = lambda v: [[k / 4, v] for k in range(4, 49)]      # 1박(0.5초)부터 그린 곡선
        return {**SCORE, 'curves': {'gender': pts(50), 'velocity': pts(200)}}

    def test_curve_formulas(self):
        import curves
        self.assertTrue(np.allclose(curves.gender_to_model([-100, 0, 50, 100], [-5, 5]), [2.4, 0, -1.2, -2.4]))
        self.assertTrue(np.allclose(curves.velocity_to_model([0, 100, 200]), [0.5, 1, 2]))

    def test_onnx_inputs(self):
        from onnx_voicebank import Voicebank, VoicebankError
        from curves import ScoreCurves
        s = self._score()
        vb = Voicebank(fake_onnx.make_voicebank(self.t / 'g', with_variance=False, pitch_range=(-5, 5)), device='cpu')
        notes = sc.validate_score(s)
        offset, words = sc.build_phrase_words(sc._split_segments(notes)[0], allow_negative=True)
        seen = {}
        orig = vb.acoustic.run
        vb.acoustic.run = lambda feeds: (seen.update(feeds), orig(feeds))[1]
        vb.render_phrase(words, offset=offset, curves=ScoreCurves(s))
        self.assertTrue(np.isclose(seen['gender'], -1.2).any())
        self.assertTrue(np.isclose(seen['velocity'], 2.0).any())
        self.assertTrue(np.isclose(seen['velocity'], 1.0).any())          # 곡선 밖(앞 패딩)은 기본값
        no_range = Voicebank(fake_onnx.make_voicebank(self.t / 'n', with_variance=False), device='cpu')
        with self.assertRaises(VoicebankError):
            no_range.render_phrase(words, offset=offset, curves=ScoreCurves(s))
        self.assertEqual(no_range.unused_curves(ScoreCurves(s)), [])

    def test_ckpt_ds(self):
        s = self._score()
        hp = {'use_key_shift_embed': True, 'use_speed_embed': True,
              'augmentation_args': {'random_pitch_shifting': {'range': [-5, 5]}}}
        ds, applied, unused = sc.apply_gender_velocity(sc.score_to_ds(s), s, hp)
        self.assertEqual((applied, unused), (['gender', 'velocity'], []))
        g = [float(x) for x in ds[0]['gender'].split()]
        self.assertEqual(len(g), len(ds[0]['f0_seq'].split()))
        self.assertIn(-1.2, [round(x, 4) for x in g])
        self.assertIn(2.0, [round(float(x), 4) for x in ds[0]['velocity'].split()])
        ds2, applied2, unused2 = sc.apply_gender_velocity(sc.score_to_ds(s), s, {})
        self.assertEqual((applied2, unused2), ([], ['gender', 'velocity']))
        self.assertNotIn('gender', ds2[0])


class MorphProtocolTest(unittest.TestCase):
    def test_methods(self):
        with tempfile.TemporaryDirectory() as d:
            eng = Engine(Path(d), lambda obj: None)
            st = eng.handle({'id': 1, 'method': 'korean.morph_status'})['result']
            self.assertIn('available', st)
            r = eng.handle({'id': 2, 'method': 'score.pronounce', 'params': {'score': SCORE}})['result']
            self.assertEqual(len(r['said']), len(SCORE['notes']))
            self.assertIsNone(r['said'][2])                               # '-' 음표
            bad = eng.handle({'id': 3, 'method': 'score.pronounce', 'params': {'score': {'bpm': 999, 'notes': []}}})
            self.assertIn('error', bad)

    def test_bad_input_does_not_crash(self):
        """예상 못 한 입력에도 엔진이 오류 응답을 돌려주고 계속 동작."""
        with tempfile.TemporaryDirectory() as d:
            eng = Engine(Path(d), lambda obj: None)
            bad_curve = {'bpm': 120, 'notes': [{'start': 0, 'length': 1, 'pitch': 60, 'lyric': '가'}],
                         'curves': {'pitch': [[None, 1]]}}
            for method, params in (('score.validate', {'score': bad_curve}), ('score.pronounce', {'score': [1, 2]}),
                                   ('score.import', {'path': 12}), ('score.export_midi', {'score': None, 'path': 3}),
                                   ('score.render', {'tracks': 'x'})):
                r = eng.handle({'id': 1, 'method': method, 'params': params})
                self.assertIn('error', r, method)
            self.assertIn('result', eng.handle({'id': 2, 'method': 'ping'}))
