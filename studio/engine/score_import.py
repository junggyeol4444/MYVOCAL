"""악보 파일 가져오기: MIDI(.mid, 가사 메타 이벤트 포함) / OpenUtau 프로젝트(.ustx).

결과: {'tracks': [{'index', 'name', 'notes', 'lyrics'}], 'track': 선택된 번호,
       'score': {'bpm', 'notes': [{start, length, pitch, lyric}]}, 'warnings': [...]}
악보는 한 번에 한 음(단음)만 지원하므로, 겹치는 음은 앞 음을 잘라 맞춥니다.
"""
import struct
from pathlib import Path

import korean_g2p as g2p

MAX_NOTES = 2000


class ImportError_(ValueError):
    pass


def _decode(raw):
    for enc in ('utf-8', 'cp949', 'shift_jis'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1')


def _lyric(text):
    """가사 -> 한글 한 글자 또는 '-' (아니면 None)."""
    t = (text or '').strip()
    if not t:
        return None
    if t.startswith('+') or t in ('-', 'ー'):
        return '-'
    if g2p.is_hangul_syllable(t):
        return t
    return None


# ---------------- MIDI ----------------

def _vlq(data, i):
    v = 0
    while True:
        b = data[i]
        i += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, i


def read_midi(path):
    data = Path(path).read_bytes()
    if data[:4] != b'MThd':
        raise ImportError_('MIDI 파일이 아닙니다')
    hlen, fmt, ntrks, division = struct.unpack('>IHHH', data[4:14])
    if division & 0x8000:
        raise ImportError_('SMPTE 시간 단위 MIDI는 지원하지 않습니다')
    i = 8 + hlen
    tracks = []
    for _ in range(ntrks):
        if data[i:i + 4] != b'MTrk':
            break
        tlen = struct.unpack('>I', data[i + 4:i + 8])[0]
        body = data[i + 8:i + 8 + tlen]
        i += 8 + tlen
        ev, j, tick, status, name = [], 0, 0, 0, ''
        while j < len(body):
            delta, j = _vlq(body, j)
            tick += delta
            b = body[j]
            if b == 0xFF:
                mtype = body[j + 1]
                ln, j = _vlq(body, j + 2)
                payload = body[j:j + ln]
                j += ln
                if mtype == 0x51 and ln == 3:
                    ev.append((tick, 'tempo', int.from_bytes(payload, 'big')))
                elif mtype in (0x05, 0x01):
                    ev.append((tick, 'lyric' if mtype == 0x05 else 'text', _decode(payload)))
                elif mtype == 0x03:
                    name = _decode(payload)
                elif mtype == 0x2F:
                    break
                continue
            if b in (0xF0, 0xF7):
                ln, j = _vlq(body, j + 1)
                j += ln
                continue
            if b & 0x80:
                status = b
                j += 1
            kind = status & 0xF0
            if kind in (0xC0, 0xD0):
                j += 1
                continue
            d1, d2 = body[j], body[j + 1]
            j += 2
            if kind == 0x90 and d2 > 0:
                ev.append((tick, 'on', d1))
            elif kind == 0x80 or (kind == 0x90 and d2 == 0):
                ev.append((tick, 'off', d1))
        tracks.append({'name': name, 'events': ev})
    return division, tracks


def _tempo_map(tracks):
    tempos = sorted((t, v) for tr in tracks for t, k, v in tr['events'] if k == 'tempo')
    if not tempos or tempos[0][0] > 0:
        tempos = [(0, 500000)] + tempos
    return tempos


def _tick_to_sec(tick, tempos, division):
    sec, prev_tick, prev_tempo = 0.0, 0, tempos[0][1]
    for t, tempo in tempos[1:]:
        if t >= tick:
            break
        sec += (t - prev_tick) * prev_tempo / 1e6 / division
        prev_tick, prev_tempo = t, tempo
    return sec + (tick - prev_tick) * prev_tempo / 1e6 / division


def import_midi(path, track=None):
    division, tracks = read_midi(path)
    tempos = _tempo_map(tracks)
    bpm = round(60e6 / tempos[0][1], 3)
    info = []
    for idx, tr in enumerate(tracks):
        n_on = sum(1 for e in tr['events'] if e[1] == 'on')
        n_ly = sum(1 for e in tr['events'] if e[1] in ('lyric', 'text') and _lyric(e[2]))
        info.append({'index': idx, 'name': tr['name'] or f'트랙 {idx + 1}', 'notes': n_on, 'lyrics': n_ly})
    candidates = [t for t in info if t['notes']]
    if not candidates:
        raise ImportError_('음표가 있는 트랙이 없습니다')
    if track is None:
        track = max(candidates, key=lambda t: (t['lyrics'], t['notes']))['index']
    if not 0 <= track < len(tracks) or not info[track]['notes']:
        raise ImportError_('선택한 트랙에 음표가 없습니다')
    ev = sorted(tracks[track]['events'], key=lambda e: (e[0], 0 if e[1] == 'off' else 1))
    lyrics = {}
    for t, k, v in ev:
        if k in ('lyric', 'text'):
            lyrics.setdefault(t, []).append(v)
    open_notes, raw = {}, []
    for t, k, v in ev:
        if k == 'on':
            open_notes[v] = t
        elif k == 'off' and v in open_notes:
            raw.append((open_notes.pop(v), t, v))
    sec_per_beat = 60.0 / bpm
    notes = []
    for a, b, pitch in raw:
        if b <= a:
            continue
        lyr_list = lyrics.get(a, [])
        notes.append({'start_sec': _tick_to_sec(a, tempos, division), 'end_sec': _tick_to_sec(b, tempos, division),
                      'pitch': pitch, 'raw_lyric': lyr_list[-1] if lyr_list else ''})
    warnings = []
    if len(tempos) > 1:
        warnings.append(f'템포 변화 {len(tempos) - 1}번을 첫 템포({bpm} BPM) 기준 시간으로 바꿨습니다 (실제 시간은 유지)')
    return _finish(notes, bpm, sec_per_beat, info, track, warnings)


# ---------------- USTX ----------------

def import_ustx(path, track=None):
    import yaml
    try:
        doc = yaml.safe_load(Path(path).read_text(encoding='utf-8'))
    except (OSError, yaml.YAMLError) as exc:
        raise ImportError_(f'USTX 파일을 읽을 수 없습니다: {exc}') from exc
    if not isinstance(doc, dict):
        raise ImportError_('USTX 형식이 아닙니다')
    res = int(doc.get('resolution') or 480)
    tempos = sorted(((int(t.get('position', 0)), float(t['bpm'])) for t in doc.get('tempos') or []), key=lambda x: x[0])
    if not tempos:
        tempos = [(0, float(doc.get('bpm', 120)))]
    if tempos[0][0] > 0:
        tempos = [(0, tempos[0][1])] + tempos
    bpm = round(tempos[0][1], 3)
    parts = doc.get('voice_parts') or []
    info = [{'index': i, 'name': p.get('name') or f'파트 {i + 1}', 'notes': len(p.get('notes') or []),
             'lyrics': sum(1 for n in p.get('notes') or [] if _lyric(str(n.get('lyric', ''))))}
            for i, p in enumerate(parts)]
    candidates = [t for t in info if t['notes']]
    if not candidates:
        raise ImportError_('음표가 있는 보컬 파트가 없습니다')
    if track is None:
        track = candidates[0]['index']
    if not 0 <= track < len(parts) or not info[track]['notes']:
        raise ImportError_('선택한 파트에 음표가 없습니다')

    def tick_to_sec(tick):
        sec, prev_t, prev_bpm = 0.0, 0, tempos[0][1]
        for t, b in tempos[1:]:
            if t >= tick:
                break
            sec += (t - prev_t) / res * 60.0 / prev_bpm
            prev_t, prev_bpm = t, b
        return sec + (tick - prev_t) / res * 60.0 / prev_bpm

    part = parts[track]
    base = int(part.get('position', 0))
    notes = []
    for n in part.get('notes') or []:
        a = base + int(n['position'])
        b = a + int(n['duration'])
        notes.append({'start_sec': tick_to_sec(a), 'end_sec': tick_to_sec(b), 'pitch': int(n['tone']),
                      'raw_lyric': str(n.get('lyric', ''))})
    warnings = []
    if len(tempos) > 1:
        warnings.append(f'템포 변화 {len(tempos) - 1}번을 첫 템포({bpm} BPM) 기준 시간으로 바꿨습니다 (실제 시간은 유지)')
    return _finish(notes, bpm, 60.0 / bpm, info, track, warnings)


# ---------------- 공통 정리 ----------------

def _finish(notes, bpm, sec_per_beat, info, track, warnings):
    if not 20 <= bpm <= 300:
        warnings.append(f'BPM {bpm}은 지원 범위(20~300) 밖이라 바꿨습니다 (실제 시간은 유지)')
        bpm = min(300.0, max(20.0, bpm))
    sec_per_beat = 60.0 / bpm
    notes.sort(key=lambda n: (n['start_sec'], -n['pitch']))
    mono, dropped, cut = [], 0, 0
    for n in notes:
        if mono and abs(n['start_sec'] - mono[-1]['start_sec']) < 1e-6:
            dropped += 1          # 같은 시각의 화음: 가장 높은 음만
            continue
        if mono and n['start_sec'] < mono[-1]['end_sec'] - 1e-6:
            mono[-1]['end_sec'] = n['start_sec']
            cut += 1
        mono.append(n)
    out, bad_lyrics, clamped = [], 0, 0
    for i, n in enumerate(mono):
        length = (n['end_sec'] - n['start_sec']) / sec_per_beat
        if length * sec_per_beat < 0.03:
            dropped += 1
            continue
        lyric = _lyric(n['raw_lyric'])
        if lyric is None or (lyric == '-' and not out):
            lyric = '라'
            bad_lyrics += 1
        if lyric == '-' and out and abs(out[-1]['start'] + out[-1]['length'] - n['start_sec'] / sec_per_beat) > 1e-3:
            lyric = out[-1]['lyric'] if out[-1]['lyric'] != '-' else '라'
        pitch = n['pitch']
        if not 36 <= pitch <= 84:
            pitch = min(84, max(36, pitch))
            clamped += 1
        out.append({'start': round(n['start_sec'] / sec_per_beat, 6), 'length': round(length, 6),
                    'pitch': pitch, 'lyric': lyric})
    if len(out) > MAX_NOTES:
        warnings.append(f'음표가 많아서 앞의 {MAX_NOTES}개만 가져왔습니다')
        out = out[:MAX_NOTES]
    if dropped:
        warnings.append(f'화음·너무 짧은 음 {dropped}개를 뺐습니다 (한 번에 한 음만 지원)')
    if cut:
        warnings.append(f'겹친 음 {cut}개는 앞 음을 잘라 맞췄습니다')
    if bad_lyrics:
        warnings.append(f'한글 한 글자가 아닌 가사 {bad_lyrics}개는 "라"로 바꿨습니다')
    if clamped:
        warnings.append(f'편집 범위(C2~C6)를 벗어난 음 {clamped}개를 범위 안으로 옮겼습니다')
    if not out:
        raise ImportError_('가져올 수 있는 음표가 없습니다')
    return {'tracks': info, 'track': track, 'score': {'bpm': bpm, 'notes': out}, 'warnings': warnings}


def import_file(path, track=None):
    ext = Path(path).suffix.lower()
    if ext in ('.mid', '.midi'):
        return import_midi(path, track)
    if ext == '.ustx':
        return import_ustx(path, track)
    raise ImportError_('지원하는 파일: .mid / .midi / .ustx')
