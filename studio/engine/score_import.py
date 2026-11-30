"""악보 파일 가져오기: MIDI(.mid, 가사 메타 이벤트 포함) / OpenUtau 프로젝트(.ustx).

결과: {'tracks': [{'index', 'name', 'notes', 'lyrics'}], 'track': 선택된 번호,
       'score': {'bpm', 'tempos'(있을 때), 'notes': [{start, length, pitch, lyric}]},
       'harmony': [[음표...], ...], 'warnings': [...]}
악보 한 트랙은 한 번에 한 음(단음)이므로, 같은 시각에 시작하는 화음은 가장 높은 음을 'score' 에 두고
나머지는 'harmony' 층(단음 목록)으로 나눕니다. 시작 시각이 다른 겹침은 앞 음을 잘라 맞춥니다.
음표 위치는 파일의 박 그대로이고, 템포 변화는 'tempos' 로 유지합니다.
"""
import struct
from pathlib import Path

import korean_g2p as g2p
import tempo as tempo_mod

MAX_NOTES = 2000
MAX_HARMONY = 7           # 화음 층(추가 트랙) 최대 개수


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
    """[(tick, 마이크로초/박)] — 첫 템포 이벤트 전은 MIDI 기본값 120 BPM.
    같은 틱에 여러 개면 파일 순서상 나중 것이 남도록 틱으로만 (안정) 정렬."""
    tempos = sorted(((t, v) for tr in tracks for t, k, v in tr['events'] if k == 'tempo'), key=lambda x: x[0])
    if not tempos or tempos[0][0] > 0:
        tempos = [(0, 500000)] + tempos
    return tempos


def import_midi(path, track=None):
    division, tracks = read_midi(path)
    tempos = [(t / division, 60e6 / us) for t, us in _tempo_map(tracks) if us > 0]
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
    notes = []
    for a, b, pitch in raw:
        if b <= a:
            continue
        lyr_list = lyrics.get(a, [])
        notes.append({'start': a / division, 'end': b / division, 'pitch': pitch,
                      'raw_lyric': lyr_list[-1] if lyr_list else ''})
    return _finish(notes, tempos, info, track, [])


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
    tempos = sorted(((int(t.get('position', 0)) / res, float(t['bpm'])) for t in doc.get('tempos') or []),
                    key=lambda x: x[0])
    if not tempos:
        tempos = [(0.0, float(doc.get('bpm', 120)))]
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
    part = parts[track]
    base = int(part.get('position', 0))
    notes = []
    for n in part.get('notes') or []:
        a = base + int(n['position'])
        b = a + int(n['duration'])
        notes.append({'start': a / res, 'end': b / res, 'pitch': int(n['tone']), 'raw_lyric': str(n.get('lyric', ''))})
    return _finish(notes, tempos, info, track, [])


# ---------------- 공통 정리 ----------------

def _clean_tempos(points, warnings):
    """[(박, bpm)] -> (처음 bpm, [[박, bpm], ...] 0박 뒤 변화). 범위 밖 BPM 은 20~300 으로 바꿈."""
    by_beat = {}
    for beat, bpm in sorted(points, key=lambda x: x[0]):
        by_beat[round(max(0.0, beat), 6)] = bpm          # 같은 위치면 나중 값
    pts = sorted(by_beat.items())
    if pts[0][0] > 0:
        pts.insert(0, (0.0, 120.0))
    clamped = 0
    out = []
    for beat, bpm in pts:
        if not 20 <= bpm <= 300:
            bpm = min(300.0, max(20.0, bpm))
            clamped += 1
        bpm = round(bpm, 3)
        if out and abs(out[-1][1] - bpm) < 1e-9:
            continue                                     # 같은 템포 반복은 생략
        out.append((beat, bpm))
    if clamped:
        warnings.append(f'지원 범위(20~300) 밖 BPM {clamped}개를 범위 안으로 바꿨습니다 (그 구간의 실제 시간이 달라짐)')
    if len(out) - 1 > tempo_mod.MAX_CHANGES:
        warnings.append(f'템포 변화가 많아서 앞의 {tempo_mod.MAX_CHANGES}개만 가져왔습니다')
        out = out[:tempo_mod.MAX_CHANGES + 1]
    return out[0][1], [[b, v] for b, v in out[1:]]


def _layers(notes):
    """음표들을 단음 층으로 나눔. 0층 = 같은 시각 화음에서 가장 높은 음 + 겹치면 앞 음을 자름 (예전 단음 결과와 같음),
    같은 시각에 시작하는 나머지 음은 다음 층으로."""
    notes = sorted(notes, key=lambda n: (n['start'], -n['pitch']))
    layers, cut = [], 0
    for n in notes:
        for layer in layers:
            last = layer[-1]
            if abs(n['start'] - last['start']) < 1e-6:
                continue
            if n['start'] < last['end'] - 1e-6:
                last['end'] = n['start']
                cut += 1
            layer.append(n)
            break
        else:
            layers.append([n])
    return layers, cut


def _finish(notes, tempo_points, info, track, warnings):
    bpm, tempos = _clean_tempos(tempo_points, warnings)
    tm = tempo_mod.TempoMap({'bpm': bpm, 'tempos': tempos})
    layers, cut = _layers(notes)
    extra = len(layers) - 1 - MAX_HARMONY
    if extra > 0:
        warnings.append(f'화음 층이 많아서 {extra}개 층은 뺐습니다 (화음 트랙은 최대 {MAX_HARMONY}개)')
        layers = layers[:MAX_HARMONY + 1]
    dropped, bad_lyrics, clamped = 0, 0, 0
    outs = []
    for layer in layers:
        out = []
        for n in layer:
            length = n['end'] - n['start']
            if tm.to_sec(n['end']) - tm.to_sec(n['start']) < 0.03:
                dropped += 1
                continue
            lyric = _lyric(n['raw_lyric'])
            if lyric is None or (lyric == '-' and not out):
                lyric = '라'
                bad_lyrics += 1
            if lyric == '-' and out and abs(out[-1]['start'] + out[-1]['length'] - n['start']) > 1e-3:
                lyric = out[-1]['lyric'] if out[-1]['lyric'] != '-' else '라'
            pitch = n['pitch']
            if not 36 <= pitch <= 84:
                pitch = min(84, max(36, pitch))
                clamped += 1
            out.append({'start': round(n['start'], 6), 'length': round(length, 6), 'pitch': pitch, 'lyric': lyric})
        if len(out) > MAX_NOTES:
            warnings.append(f'음표가 많아서 앞의 {MAX_NOTES}개만 가져왔습니다')
            out = out[:MAX_NOTES]
        outs.append(out)
    if dropped:
        warnings.append(f'너무 짧은 음 {dropped}개를 뺐습니다')
    if cut:
        warnings.append(f'겹친 음 {cut}개는 앞 음을 잘라 맞췄습니다')
    if bad_lyrics:
        warnings.append(f'한글 한 글자가 아닌 가사 {bad_lyrics}개는 "라"로 바꿨습니다')
    if clamped:
        warnings.append(f'편집 범위(C2~C6)를 벗어난 음 {clamped}개를 범위 안으로 옮겼습니다')
    harmony = [o for o in outs[1:] if o]
    if harmony:
        warnings.append(f'같은 시각에 시작하는 화음 음표를 화음 층 {len(harmony)}개로 나눴습니다')
    if not outs or not outs[0]:
        raise ImportError_('가져올 수 있는 음표가 없습니다')
    score = {'bpm': bpm, 'notes': outs[0]}
    if tempos:
        score['tempos'] = tempos
    return {'tracks': info, 'track': track, 'score': score, 'harmony': harmony, 'warnings': warnings}


def import_file(path, track=None):
    ext = Path(path).suffix.lower()
    if ext in ('.mid', '.midi'):
        return import_midi(path, track)
    if ext == '.ustx':
        return import_ustx(path, track)
    raise ImportError_('지원하는 파일: .mid / .midi / .ustx')
