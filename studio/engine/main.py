"""MYVOCAL 엔진 — Electron 앱과 표준입출력(JSON 한 줄씩)으로 통신.

요청:  {"id": 1, "method": "song.create", "params": {...}}
응답:  {"id": 1, "result": ...}  또는  {"id": 1, "error": "메시지"}
알림:  {"event": "job", "job": {...}} / {"event": "log", "job_id": "...", "text": "..."}

네트워크 포트를 열지 않습니다. stdout은 통신 전용이고 진단 출력은 stderr로 보냅니다.
"""
import argparse
import base64
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audio  # noqa: E402
import korean_morph  # noqa: E402
import pipelines as pl  # noqa: E402
import score as score_mod  # noqa: E402
from jobs import JobManager, ToolError  # noqa: E402
from settings import Settings  # noqa: E402

VERSION = '0.1.0'


class Engine:
    def __init__(self, data_dir, write):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.settings = Settings(self.data_dir)
        self._write = write
        self.jobs = JobManager(self.emit, self.data_dir / 'jobs.json')

    def emit(self, msg):
        self._write(msg)

    def out_dir(self, kind):
        d = self.data_dir / 'outputs' / f'{time.strftime("%Y%m%d-%H%M%S")}-{kind}'
        n = 1
        base = d
        while d.exists():
            n += 1
            d = Path(f'{base}-{n}')
        d.mkdir(parents=True)
        return d

    # ---------- 동기 메서드 ----------
    def m_ping(self, p):
        return {'version': VERSION, 'data_dir': str(self.data_dir)}

    def m_settings_get(self, p):
        return self.settings.get()

    def m_settings_save(self, p):
        return self.settings.save(p)

    def m_tools_check(self, p):
        return self.settings.check()

    def m_jobs_list(self, p):
        return self.jobs.list()

    def m_jobs_cancel(self, p):
        return self.jobs.cancel(p['id'])

    def m_jobs_forget(self, p):
        """기록에서만 지움 (결과 파일은 그대로 둠)."""
        self.jobs.forget(p['id'])
        return True

    def m_voices_list(self, p):
        return pl.list_voice_models(self.settings)

    def m_diffsinger_list(self, p):
        return pl.list_diffsinger_exps(self.settings)

    def m_score_validate(self, p):
        notes = score_mod.validate_score(p['score'])
        return {'notes': len(notes), 'seconds': round(notes[-1]['end'], 3)}

    def m_score_pronounce(self, p):
        """음표마다 실제로 부를 발음 (렌더와 같은 계산) + 형태소 분석기 상태."""
        return {'said': score_mod.pronunciations(p['score']), 'morph': korean_morph.status()}

    def m_korean_morph_status(self, p):
        return korean_morph.status()

    def m_score_export_midi(self, p):
        data = score_mod.score_to_midi_bytes(p['score'])
        path = Path(p['path'])
        path.write_bytes(data)
        return {'path': str(path), 'bytes': len(data)}

    def m_score_export_ds(self, p):
        ds = score_mod.score_to_ds(p['score'])
        path = Path(p['path'])
        path.write_text(json.dumps(ds, ensure_ascii=False, indent=1), encoding='utf-8')
        return {'path': str(path), 'segments': len(ds)}

    def m_recording_save(self, p):
        """녹음(WAV 바이트, base64)을 목소리 데이터셋 폴더에 저장."""
        name = str(p['dataset']).strip()
        if not name or not all(c.isalnum() or c in '-_' for c in name):
            raise ToolError('데이터셋 이름은 영문/숫자/-/_ 만 사용하세요')
        folder = self.data_dir / 'datasets' / name
        folder.mkdir(parents=True, exist_ok=True)
        existing = len(list(folder.glob('*.wav')))
        path = folder / f'take_{existing + 1:04d}.wav'
        while path.exists():
            existing += 1
            path = folder / f'take_{existing + 1:04d}.wav'
        return audio.write_wav_bytes(base64.b64decode(p['wav_base64']), path)

    def m_datasets_list(self, p):
        root = self.data_dir / 'datasets'
        if not root.is_dir():
            return []
        out = []
        for d in sorted(x for x in root.iterdir() if x.is_dir()):
            files = sorted(d.glob('*.wav'))
            secs = 0.0
            for f in files:
                try:
                    secs += audio.sf.info(str(f)).duration
                except RuntimeError:
                    pass
            out.append({'name': d.name, 'path': str(d), 'files': len(files),
                        'seconds': round(secs, 1)})
        return out

    def m_dataset_files(self, p):
        """데이터셋 폴더의 WAV 목록 + 길이 + 가사(.lab/.txt)."""
        folder = Path(p['path'])
        out = []
        for f in sorted(folder.glob('*.wav')):
            lyric = next((f.with_suffix(e) for e in ('.lab', '.txt') if f.with_suffix(e).is_file()), None)
            try:
                secs = audio.sf.info(str(f)).duration
            except RuntimeError:
                secs = 0
            out.append({'path': str(f), 'name': f.name, 'seconds': round(secs, 2),
                        'lyrics': lyric.read_text(encoding='utf-8') if lyric else ''})
        return out

    def m_dataset_set_lyrics(self, p):
        wav = Path(p['path'])
        if wav.suffix.lower() != '.wav' or not wav.is_file():
            raise ToolError('WAV 파일이 아닙니다')
        lab = wav.with_suffix('.lab')
        lab.write_text(str(p.get('lyrics', '')).strip() + '\n', encoding='utf-8')
        return {'path': str(lab)}

    def m_labels_list(self, p):
        import labeling
        return labeling.list_labels(p['raw_dir'])

    def m_labels_get(self, p):
        import labeling
        return labeling.get_label(p['raw_dir'], p['name'], p.get('columns', 1600))

    def m_labels_save(self, p):
        import labeling
        return labeling.save_label(p['raw_dir'], p['name'], p['ph_seq'], p['ph_dur'])

    def m_score_import(self, p):
        import score_import
        track = p.get('track')
        return score_import.import_file(p['path'], None if track is None else int(track))

    def m_diffsinger_autolabel(self, p):
        def run(job, p):
            name = Path(p['dataset']).name
            return pl.autolabel(job, self.settings, p['dataset'], self.data_dir / 'labels' / name,
                                p.get('korean_rules', True), int(p.get('jobs', 2)))
        return self.jobs.submit('autolabel', p, run)

    def m_diffsinger_make_config(self, p):
        return pl.make_diffsinger_config(self.settings, p, self.data_dir / 'diffsinger' / p.get('kind', 'acoustic'))

    # ---------- 작업(비동기) 메서드 ----------
    def m_song_create(self, p):
        """A: 곡 생성 (+선택: 내 목소리로 변환, 보컬 처리·마스터링)."""
        def run(job, p):
            out = self.out_dir('song')
            voice = p.get('voice')
            master = p.get('master')
            total = (4 if voice else 1) + (1 if master and not voice else 0)
            job.set_step(0, total, 'ACE-Step 곡 생성')
            res = pl.generate_song(job, self.settings, p, out)
            res['folder'] = str(out)
            if not voice:
                res['final'] = res['song']
                if master:
                    job.set_step(1, total, '마스터링 (음량 맞춤·리미터)')
                    m = audio.mix([{'path': res['song']}], out / 'mastered.wav', master=master)
                    res['final'], res['loudness'], res['true_peak'] = m['path'], m.get('lufs_after'), m.get('true_peak_db')
                return res
            job.set_step(1, total, '보컬/반주 분리 (Demucs)')
            sep = pl.separate(job, self.settings, res['song'], out / 'stems')
            res.update(sep)
            job.set_step(2, total, '보컬을 내 목소리로 변환 (RVC)')
            conv = pl.convert_voice(job, self.settings, sep['vocals'], voice, out / 'my_vocals.wav',
                                    pitch=p.get('pitch', 0), index_rate=p.get('index_rate', 0.5))
            res['my_vocals'] = conv
            job.set_step(3, total, '반주와 합치기' + (' · 보컬 처리·마스터링' if p.get('vocal_fx') or master else ''))
            mixed = audio.mix([{'path': sep['accompaniment'], 'gain_db': p.get('accomp_db', 0)},
                               {'path': conv, 'gain_db': p.get('vocal_db', 0), 'fx': p.get('vocal_fx')}],
                              out / 'mix.wav', master=master)
            res['final'], res['loudness'], res['true_peak'] = mixed['path'], mixed.get('lufs_after'), mixed.get('true_peak_db')
            return res
        return self.jobs.submit('song', p, run)

    def _tracks_from(self, p):
        """악보 가창 요청 -> 렌더할 트랙 목록 (여러 트랙 또는 하나)."""
        engine = p.get('engine')
        if p.get('tracks') is not None:
            raw = [t for t in p['tracks'] if not t.get('mute')]
            if not raw:
                raise ToolError('켜져 있는 트랙이 없습니다')
        else:
            raw = [{'name': '보컬', 'score': p.get('score'), 'voice': p.get('voice'), 'pitch': p.get('pitch', 0),
                    'gain_db': p.get('vocal_db', 0), 'pan': None, 'guide_wav': p.get('guide_wav')}]
        tracks = []
        for i, t in enumerate(raw):
            name = str(t.get('name') or f'트랙 {i + 1}')
            eng = t.get('engine') or engine
            if eng not in ('diffsinger', 'onnx', 'guide'):
                raise ToolError(f'[{name}] 합성 방식이 올바르지 않습니다: {eng}')
            if eng in ('diffsinger', 'onnx'):
                try:
                    score_mod.validate_score(t.get('score'))
                except ValueError as exc:
                    raise ToolError(f'[{name}] {exc}') from exc
            tracks.append({**t, 'name': name})
        return tracks

    TRACK_KEYS = ('acoustic_exp', 'variance_exp', 'voicebank', 'speaker', 'guide_wav', 'key_shift')

    def _render_track(self, job, p, t, out, base, total):
        """트랙의 합성 방식·모델이 지정돼 있으면 그것을, 아니면 공통 설정을 씀."""
        engine = t.get('engine') or p.get('engine')
        o = {k: (t.get(k) if t.get(k) not in (None, '') else p.get(k)) for k in self.TRACK_KEYS}
        if t.get('no_variance'):
            o['variance_exp'] = ''
        label = f'[{t["name"]}] ' if p.get('tracks') is not None else ''
        if engine == 'diffsinger':
            return pl.render_diffsinger(job, self.settings, t['score'], out, o['acoustic_exp'] or '',
                                        o['variance_exp'] or '', o['key_shift'] or 0, steps_info=(base, total))
        if engine == 'onnx':
            job.set_step(base + 1, total, label + 'OpenUtau 보이스뱅크(ONNX) 렌더')
            return pl.render_onnx(job, self.settings, t['score'], out / 'onnx', o['voicebank'] or '',
                                  o['speaker'] or '', o['key_shift'] or 0, p.get('steps', 20),
                                  p.get('use_dur', True), p.get('use_pitch', True))
        job.set_step(base + 1, total, label + '가이드 보컬 확인')
        return str(pl._file(o['guide_wav'] or '', '가이드 보컬 WAV'))

    def m_score_render(self, p):
        """B: 악보 가창 (트랙 하나 또는 여러 개). engine: diffsinger / onnx / guide."""
        tracks = self._tracks_from(p)   # 악보 오류는 작업 등록 전에 바로 알림

        def run(job, p):
            out = self.out_dir('sing')
            accomp = p.get('accompaniment')
            multi = len(tracks) > 1 or p.get('tracks') is not None
            per = [2 + (1 if t.get('voice') else 0) for t in tracks]
            need_mix = bool(accomp or len(tracks) > 1 or p.get('vocal_fx') or p.get('master'))
            total = sum(per) + (1 if need_mix else 0)
            res = {'folder': str(out), 'tracks': []}
            base = 0
            for k, t in enumerate(tracks):
                tdir = out / f'track{k + 1:02d}' if multi else out
                tdir.mkdir(parents=True, exist_ok=True)
                vocal = self._render_track(job, p, t, tdir, base, total)
                item = {'name': t['name'], 'vocal': vocal}
                if t.get('voice'):
                    job.set_step(base + 2, total, f'[{t["name"]}] 내 목소리로 변환 (RVC)' if multi else '내 목소리로 변환 (RVC)')
                    item['my_vocals'] = pl.convert_voice(job, self.settings, vocal, t['voice'], tdir / 'my_vocals.wav',
                                                         pitch=t.get('pitch', 0), index_rate=p.get('index_rate', 0.5))
                item['out'] = item.get('my_vocals', vocal)
                res['tracks'].append(item)
                base += per[k]
            res['vocal'] = res['tracks'][0]['vocal']
            if res['tracks'][0].get('my_vocals'):
                res['my_vocals'] = res['tracks'][0]['my_vocals']
            if not need_mix:
                res['final'] = res['tracks'][0]['out']
                return res
            job.set_step(base, total, '트랙 합치기' + (' · 보컬 처리·마스터링' if p.get('vocal_fx') or p.get('master') else ''))
            mix_tracks = []
            if accomp:
                mix_tracks.append({'path': accomp, 'gain_db': p.get('accomp_db', 0)})
            for t, item in zip(tracks, res['tracks']):
                mix_tracks.append({'path': item['out'], 'gain_db': t.get('gain_db', 0), 'pan': t.get('pan'),
                                   'offset_sec': p.get('vocal_offset', 0), 'fx': p.get('vocal_fx')})
            mixed = audio.mix(mix_tracks, out / 'mix.wav', master=p.get('master'))
            res['final'], res['loudness'], res['true_peak'] = mixed['path'], mixed.get('lufs_after'), mixed.get('true_peak_db')
            return res
        return self.jobs.submit('sing', p, run)

    # ---------- 커버 ----------
    COVER_TRANSPOSE = (-24, -12, 0, 12, 24)

    def _cover_check(self, p):
        pl._file(p.get('input', ''), '원곡')
        method = p.get('method', 'resing')
        if method not in ('resing', 'acestep'):
            raise ToolError('커버 방식은 resing(멜로디 추출 → 다시 부르기) 또는 acestep(AI 커버)')
        if method == 'resing':
            if int(p.get('transpose', 0) or 0) not in self.COVER_TRANSPOSE:
                raise ToolError('멜로디 옮기기는 옥타브 단위(-24, -12, 0, 12, 24)만 됩니다 (반주 키는 그대로라서)')
            if p.get('engine', 'diffsinger') not in ('diffsinger', 'onnx'):
                raise ToolError('다시 부르기 합성 방식은 diffsinger 또는 onnx')
        return method

    def m_cover_extract(self, p):
        """원곡 -> 보컬/반주 분리 -> 멜로디 악보 (악보 화면에서 고친 뒤 가창 만들기에 씀)."""
        if int(p.get('transpose', 0) or 0) not in self.COVER_TRANSPOSE:
            raise ToolError('멜로디 옮기기는 옥타브 단위(-24, -12, 0, 12, 24)만 됩니다 (반주 키는 그대로라서)')
        pl._file(p.get('input', ''), '원곡')

        def run(job, p):
            out = self.out_dir('cover-melody')
            job.set_step(0, 2, '보컬/반주 분리 (Demucs)')
            sep = pl.separate(job, self.settings, p['input'], out / 'stems')
            job.set_step(1, 2, '멜로디 추출 (음높이 → 음표 → 가사 배정)')
            mel = pl.extract_melody(job, self.settings, sep['vocals'], out, p.get('lyrics', ''),
                                    p.get('bpm') or 120, p.get('f0_method', 'rmvpe'), p.get('transpose', 0))
            return {**sep, **mel, 'folder': str(out)}
        return self.jobs.submit('cover_extract', p, run)

    def m_cover_create(self, p):
        """커버. method=resing: 원곡 멜로디를 내 가창 모델로 다시 부름(원곡 반주 사용).
        method=acestep: ACE-Step 커버(+내 스타일 LoRA)로 새로 부르게 한 뒤 내 목소리로 변환."""
        method = self._cover_check(p)
        if method == 'resing':
            return self.jobs.submit('cover', p, self._cover_resing)
        return self.jobs.submit('cover', p, self._cover_acestep)

    def _cover_resing(self, job, p):
        out = self.out_dir('cover')
        voice = p.get('voice')
        total = 5 + (1 if voice else 0)   # 분리, 추출, 합성 2단계, (변환), 합치기
        job.set_step(0, total, '보컬/반주 분리 (Demucs)')
        sep = pl.separate(job, self.settings, p['input'], out / 'stems')
        job.set_step(1, total, '멜로디 추출 (음높이 → 음표 → 가사 배정)')
        mel = pl.extract_melody(job, self.settings, sep['vocals'], out / 'melody', p.get('lyrics', ''),
                                p.get('bpm') or 120, p.get('f0_method', 'rmvpe'), p.get('transpose', 0))
        res = {'folder': str(out), **sep, **mel}
        track = {'name': '보컬', 'engine': p.get('engine', 'diffsinger'), 'score': mel['score']}
        vocal = self._render_track(job, {**p, 'engine': p.get('engine', 'diffsinger')}, track,
                                   out / 'sing', 2, total)
        res['vocal'] = vocal
        step = 4
        if voice:
            job.set_step(step, total, '내 목소리로 변환 (RVC)')
            vocal = pl.convert_voice(job, self.settings, vocal, voice, out / 'my_vocals.wav',
                                     pitch=p.get('pitch', 0), index_rate=p.get('index_rate', 0.5))
            res['my_vocals'] = vocal
            step += 1
        job.set_step(step, total, '원곡 반주와 합치기' + (' · 보컬 처리·마스터링' if p.get('vocal_fx') or p.get('master') else ''))
        mixed = audio.mix([{'path': sep['accompaniment'], 'gain_db': p.get('accomp_db', 0)},
                           {'path': vocal, 'gain_db': p.get('vocal_db', 0), 'fx': p.get('vocal_fx')}],
                          out / 'mix.wav', master=p.get('master'))
        res['final'], res['loudness'], res['true_peak'] = mixed['path'], mixed.get('lufs_after'), mixed.get('true_peak_db')
        return res

    def _cover_acestep(self, job, p):
        out = self.out_dir('cover')
        voice = p.get('voice')
        keep = bool(p.get('keep_accompaniment'))
        total = 1 + (1 if keep else 0) + (3 if voice else 0) + (1 if not voice and p.get('master') else 0)
        step = 0
        res = {'folder': str(out)}
        if keep:
            job.set_step(step, total, '원곡 보컬/반주 분리 (Demucs)')
            res['original'] = pl.separate(job, self.settings, p['input'], out / 'original_stems')
            step += 1
        job.set_step(step, total, 'ACE-Step 커버 생성' + (' (내 스타일 LoRA)' if p.get('lora') else ''))
        gen = pl.generate_song(job, self.settings, {**p, 'task': 'cover', 'src_audio': p['input'],
                                                    'cover_strength': p.get('cover_strength', 0.5)}, out)
        res.update(gen)
        step += 1
        if not voice:
            res['final'] = gen['song']
            if p.get('master'):
                job.set_step(step, total, '마스터링 (음량 맞춤·리미터)')
                m = audio.mix([{'path': gen['song']}], out / 'mastered.wav', master=p['master'])
                res['final'], res['loudness'], res['true_peak'] = m['path'], m.get('lufs_after'), m.get('true_peak_db')
            return res
        job.set_step(step, total, '생성된 곡 보컬/반주 분리 (Demucs)')
        sep = pl.separate(job, self.settings, gen['song'], out / 'stems')
        res.update(sep)
        job.set_step(step + 1, total, '보컬을 내 목소리로 변환 (RVC)')
        conv = pl.convert_voice(job, self.settings, sep['vocals'], voice, out / 'my_vocals.wav',
                                pitch=p.get('pitch', 0), index_rate=p.get('index_rate', 0.5))
        res['my_vocals'] = conv
        accomp = res['original']['accompaniment'] if keep else sep['accompaniment']
        if keep:
            job.log('알림: 원곡 반주를 씁니다. AI가 다시 부른 보컬은 박자가 원곡과 조금 어긋날 수 있으니 결과를 들어 보세요')
        job.set_step(step + 2, total, ('원곡 반주' if keep else '반주') + '와 합치기')
        mixed = audio.mix([{'path': accomp, 'gain_db': p.get('accomp_db', 0)},
                           {'path': conv, 'gain_db': p.get('vocal_db', 0), 'fx': p.get('vocal_fx')}],
                          out / 'mix.wav', master=p.get('master'))
        res['final'], res['loudness'], res['true_peak'] = mixed['path'], mixed.get('lufs_after'), mixed.get('true_peak_db')
        return res

    # ---------- 뮤비 그림 ----------
    def m_mv_poses_list(self, p):
        import poses
        return [{'key': k, 'name': n} for k, n in poses.names()]

    def m_mv_analyze(self, p):
        """그림 분석 (WD 태거) -> 생김새 태그."""
        pl._image_file(p.get('image', ''), '분석할 그림')

        def run(job, p):
            out = self.out_dir('mv-analyze')
            job.set_step(0, 1, '그림 분석 (태그)')
            return {'folder': str(out), **pl.analyze_image(job, self.settings, p['image'], out)}
        return self.jobs.submit('mv_analyze', p, run)

    def m_mv_stylize(self, p):
        """사람 사진 -> 그림."""
        images = p.get('images') or []
        if not images:
            raise ToolError('그림으로 바꿀 사진을 고르세요')
        for i in images:
            pl._image_file(i, '사진')

        def run(job, p):
            out = self.out_dir('mv-drawing')
            job.set_step(0, 1, f'사진 {len(images)}장 → 그림 (SDXL + ControlNet 선화)')
            return {'folder': str(out), **pl.stylize_photos(job, self.settings, images, out, p)}
        return self.jobs.submit('mv_stylize', p, run)

    def m_mv_draw(self, p):
        """캐릭터 그림 -> 여러 자세. analyze=True 면 먼저 그림을 분석해 생김새 태그를 설명에 넣음."""
        pl._image_file(p.get('reference', ''), '캐릭터 그림')
        pl.check_draw(p)

        def run(job, p):
            out = self.out_dir('mv-poses')
            total = 2 if p.get('analyze', True) else 1
            q = dict(p)
            res = {'folder': str(out)}
            if p.get('analyze', True):
                job.set_step(0, total, '캐릭터 그림 분석 (생김새 태그)')
                info = pl.analyze_image(job, self.settings, p['reference'], out / 'analyze')
                res['tags'] = info['prompt']
                q['prompt'] = ', '.join(x for x in [info['prompt'], p.get('prompt', '')] if x)
                job.log('그림 분석 태그: ' + (info['prompt'] or '(없음)'))
            job.set_step(total - 1, total, f'자세 {len(p["poses"])}개 그리기 (SDXL + openpose + IP-Adapter)')
            res.update(pl.draw_poses(job, self.settings, p['reference'], out, q))
            return res
        return self.jobs.submit('mv_draw', p, run)

    def m_mv_lyrics_timing(self, p):
        """가사 줄 시간 맞추기. timing: auto(보컬 소절) / even(고르게) / lrc(LRC 글)."""
        if p.get('timing', 'auto') not in ('auto', 'even', 'lrc'):
            raise ToolError('가사 시간 방식은 auto, even, lrc')
        if p.get('timing', 'auto') != 'lrc':
            pl._file(p.get('audio', ''), '노래')

        def run(job, p):
            out = self.out_dir('mv-lyrics')
            job.set_step(0, 1, '가사 시간 맞추기' + (' (보컬 분리 → 소절 찾기)' if p.get('timing', 'auto') == 'auto' else ''))
            return {'folder': str(out), **pl.lyric_timing(job, self.settings, p, out)}
        return self.jobs.submit('mv_lyrics', p, run)

    def m_mv_video(self, p):
        """뮤비 영상: 그림들 + 노래 + 가사 자막 -> MP4."""
        pl.check_video(p)

        def run(job, p):
            out = self.out_dir('mv')
            job.set_step(0, 1, '뮤비 영상 만들기 (ffmpeg)')
            return {'folder': str(out), **pl.make_video(job, self.settings, p, out)}
        return self.jobs.submit('mv_video', p, run)

    def m_audio_separate(self, p):
        def run(job, p):
            out = self.out_dir('separate')
            job.set_step(0, 1, '보컬/반주 분리 (Demucs)')
            return pl.separate(job, self.settings, p['input'], out)
        return self.jobs.submit('separate', p, run)

    def m_voice_convert(self, p):
        def run(job, p):
            out = self.out_dir('convert')
            job.set_step(0, 1, '내 목소리로 변환 (RVC)')
            path = pl.convert_voice(job, self.settings, p['input'], p['voice'], out / 'converted.wav',
                                    pitch=p.get('pitch', 0), index_rate=p.get('index_rate', 0.5))
            return {'final': path, 'folder': str(out)}
        return self.jobs.submit('convert', p, run)

    def m_audio_mix(self, p):
        def run(job, p):
            out = self.out_dir('mix')
            job.set_step(0, 1, '믹스')
            return audio.mix(p['tracks'], out / 'mix.wav', master=p.get('master'))
        return self.jobs.submit('mix', p, run)

    def m_lora_list(self, p):
        return pl.list_loras(self.data_dir / 'lora')

    def m_lora_train(self, p):
        return self.jobs.submit('lora_train', p,
                                lambda job, p: pl.train_lora(job, self.settings, p, self.data_dir / 'lora'))

    def m_voice_train(self, p):
        return self.jobs.submit('voice_train', p, lambda job, p: pl.train_voice(job, self.settings, p))

    def m_diffsinger_train(self, p):
        return self.jobs.submit('diffsinger_train', p,
                                lambda job, p: pl.train_diffsinger(job, self.settings, p))

    # ---------- 처리 ----------
    def handle(self, msg):
        mid = msg.get('id')
        method = str(msg.get('method', ''))
        fn = getattr(self, 'm_' + method.replace('.', '_'), None)
        if fn is None:
            return {'id': mid, 'error': f'알 수 없는 명령: {method}'}
        try:
            return {'id': mid, 'result': fn(msg.get('params') or {})}
        except (ToolError, ValueError, KeyError, OSError, IndexError) as exc:
            return {'id': mid, 'error': str(exc)}
        except Exception as exc:          # 예상 못 한 입력·오류로 엔진이 꺼지지 않게 (자세한 내용은 stderr)
            import traceback
            traceback.print_exc(file=sys.stderr)
            return {'id': mid, 'error': f'처리 중 오류 ({type(exc).__name__}): {exc}'}


def serve(data_dir, stdin=sys.stdin, stdout=sys.stdout):
    lock = threading.Lock()

    def write(obj):
        line = json.dumps(obj, ensure_ascii=False)
        with lock:
            stdout.write(line + '\n')
            stdout.flush()

    engine = Engine(data_dir, write)
    write({'event': 'ready', 'version': VERSION})
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            write({'id': None, 'error': '잘못된 JSON'})
            continue
        if msg.get('method') == 'shutdown':
            write({'id': msg.get('id'), 'result': True})
            break
        write(engine.handle(msg))
    for job in list(engine.jobs.jobs.values()):
        if job.status in ('queued', 'running'):
            job.cancel()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data-dir', required=True)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stdin.reconfigure(encoding='utf-8')
    serve(args.data_dir)


if __name__ == '__main__':
    main()
