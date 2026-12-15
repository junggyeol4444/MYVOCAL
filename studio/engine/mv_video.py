"""뮤비 영상 만들기 — 유튜브 커버송 영상처럼 그림 + 천천히 움직이는 화면 + 가사 자막 + (선택) 소리 파형.

ffmpeg 하나로 만듭니다.
- 그림마다: 화면을 꽉 채우는 흐린 배경 + 비율 그대로 맞춘 그림 -> 천천히 확대/축소(번갈아) -> 그림 사이 겹쳐 바뀜(xfade)
- 가사: ASS 자막 파일을 만들어 영상에 입힘 (줄마다 시작·끝 시간, 나타나고 사라질 때 부드럽게)
- 제목·부른 사람: 처음 몇 초 왼쪽 위
가사 시간은 화면에서 고치거나, LRC 파일로 넣거나, 보컬 소절을 찾아 자동으로 맞춥니다(lyric_times).
"""
import math
import re

SIZES = {'16:9': (1920, 1080), '9:16': (1080, 1920), '1:1': (1080, 1080)}
FPS = 30
FADE = 1.0               # 그림 바뀔 때 겹치는 시간(초)
ZOOM = 0.08              # 그림 하나 동안 확대/축소 정도


class VideoError(ValueError):
    pass


# ---------------- 가사 시간 ----------------

LRC_RE = re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')


def parse_lrc(text):
    """LRC -> [{'start','end','text'}] (끝 = 다음 줄 시작, 마지막 줄은 +4초)."""
    items = []
    for raw in str(text or '').splitlines():
        stamps = LRC_RE.findall(raw)
        body = LRC_RE.sub('', raw).strip()
        for m, s in stamps:
            items.append([int(m) * 60 + float(s), body])
    items.sort(key=lambda x: x[0])
    out = []
    for i, (t, body) in enumerate(items):
        end = items[i + 1][0] if i + 1 < len(items) else t + 4.0
        if body:
            out.append({'start': round(t, 3), 'end': round(end, 3), 'text': body})
    return out


def to_lrc(lines):
    out = []
    for ln in lines:
        t = max(0.0, float(ln['start']))
        out.append(f'[{int(t // 60):02d}:{t % 60:05.2f}]{ln["text"]}')
    return '\n'.join(out) + '\n'


def lyric_lines(text):
    """가사 글 -> 화면에 낼 줄 목록 ([Verse] 같은 구간 표시·빈 줄 뺌)."""
    out = []
    for raw in str(text or '').splitlines():
        s = re.sub(r'\[[^\]]*\]', '', raw).strip()
        if s:
            out.append(s)
    return out


def _weight(line):
    """줄 길이(부를 글자 수 기준, 최소 1)."""
    return max(1, sum(1 for ch in line if ch.isalnum()))


def lyric_times(lines, phrases):
    """가사 줄을 보컬 소절 시간에 맞춤.
    phrases: [(시작, 끝)] (보컬이 나오는 구간). 줄 수 = 소절 수면 하나씩, 아니면 소리 나는 시간을 글자 수 비율로 나눔."""
    if not lines:
        return []
    if not phrases:
        raise VideoError('보컬 소절을 찾지 못해 가사 시간을 맞출 수 없습니다')
    if len(lines) == len(phrases):
        return [{'start': round(a, 3), 'end': round(b, 3), 'text': t} for t, (a, b) in zip(lines, phrases)]
    total = sum(b - a for a, b in phrases)

    def at(frac, start):   # 소리 나는 시간 기준 비율 -> 실제 시각 (줄 시작은 소절 경계면 다음 소절 시작으로)
        want = frac * total
        for a, b in phrases:
            if want < b - a - 1e-9 or (not start and want <= b - a + 1e-9):
                return a + want
            want -= b - a
        return phrases[-1][1]
    w = [_weight(t) for t in lines]
    s, acc, out = sum(w), 0, []
    for t, wi in zip(lines, w):
        a, b = at(acc / s, True), at((acc + wi) / s, False)
        out.append({'start': round(a, 3), 'end': round(max(b, a + 0.5), 3), 'text': t})
        acc += wi
    return out


def check_lines(lines, duration):
    out = []
    for i, ln in enumerate(lines or []):
        try:
            a, b, text = float(ln['start']), float(ln['end']), str(ln['text'])
        except (KeyError, TypeError, ValueError):
            raise VideoError(f'가사 {i + 1}번째 줄 형식이 올바르지 않습니다') from None
        if not (0 <= a < b) or (duration and a >= duration):
            raise VideoError(f'가사 {i + 1}번째 줄 시간이 올바르지 않습니다 ({a}~{b}초)')
        if text.strip():
            out.append({'start': a, 'end': min(b, duration) if duration else b, 'text': text.strip()})
    return sorted(out, key=lambda x: x['start'])


# ---------------- 자막 (ASS) ----------------

def _ass_time(t):
    t = max(0.0, t)
    cs = int(round(t * 100))
    return f'{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}'


def _ass_text(s):
    s = str(s).replace('\\', '\\\\').replace('{', '(').replace('}', ')')
    return s.replace('\r', '').replace('\n', '\\N')


def _hex(hexrgb):
    h = str(hexrgb or '#FFFFFF').lstrip('#')
    if not re.fullmatch(r'[0-9a-fA-F]{6}', h):
        raise VideoError(f'색은 #RRGGBB 형식: {hexrgb}')
    return h.upper()


def _ass_color(hexrgb, alpha=0):
    h = str(hexrgb or '#FFFFFF').lstrip('#')
    if not re.fullmatch(r'[0-9a-fA-F]{6}', h):
        raise VideoError(f'색은 #RRGGBB 형식: {hexrgb}')
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f'&H{alpha:02X}{b}{g}{r}'.upper()


def build_ass(lines, size, title='', artist='', font='Malgun Gothic', color='#FFFFFF', outline='#000000',
              position='bottom', font_scale=1.0):
    w, h = size
    fs = int(round(min(w, h) * 0.06 * float(font_scale)))
    tfs = int(round(min(w, h) * 0.04))
    align = {'bottom': 2, 'middle': 5, 'top': 8}.get(position)
    if align is None:
        raise VideoError('가사 위치는 bottom, middle, top')
    margin_v = int(h * (0.08 if position != 'middle' else 0))
    head = [
        '[Script Info]', 'ScriptType: v4.00+', f'PlayResX: {w}', f'PlayResY: {h}', 'WrapStyle: 0',
        'ScaledBorderAndShadow: yes', '',
        '[V4+ Styles]',
        'Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, '
        'Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, '
        'MarginR, MarginV, Encoding',
        f'Style: Lyrics,{font},{fs},{_ass_color(color)},{_ass_color(color)},{_ass_color(outline)},&H80000000,'
        f'1,0,0,0,100,100,0,0,1,{max(2, fs // 14)},{max(1, fs // 30)},{align},{int(w * 0.06)},{int(w * 0.06)},{margin_v},1',
        f'Style: Title,{font},{tfs},{_ass_color(color)},{_ass_color(color)},{_ass_color(outline)},&H80000000,'
        f'1,0,0,0,100,100,0,0,1,{max(2, tfs // 14)},1,7,{int(w * 0.04)},{int(w * 0.04)},{int(h * 0.05)},1',
        '',
        '[Events]',
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
    ]
    ev = []
    if title or artist:
        t = _ass_text(title)
        if artist:
            t += ('\\N' if t else '') + '{\\fs' + str(int(tfs * 0.75)) + '}' + _ass_text(artist)
        ev.append(f'Dialogue: 1,{_ass_time(0.5)},{_ass_time(6.0)},Title,,0,0,0,,{{\\fad(600,600)}}{t}')
    for ln in lines:
        ev.append(f'Dialogue: 0,{_ass_time(ln["start"])},{_ass_time(ln["end"])},Lyrics,,0,0,0,,'
                  f'{{\\fad(200,250)}}{_ass_text(ln["text"])}')
    return '\n'.join(head + ev) + '\n'


# ---------------- 그림 순서 ----------------

def schedule(n_images, duration, lines=None, per_image=None):
    """그림 n장으로 duration 초를 채우는 [(그림 번호, 시작, 길이)].
    per_image(초)가 있으면 그 간격으로 돌려 쓰고, 없으면 가사 줄 경계에 맞춰 장면을 나눔(없으면 고르게)."""
    if n_images < 1:
        raise VideoError('그림을 한 장 이상 고르세요')
    if duration <= 0:
        raise VideoError('노래 길이가 0초입니다')
    if per_image:
        per = float(per_image)
        if per < 2:
            raise VideoError('그림 한 장 시간은 2초 이상')
        cuts = [i * per for i in range(1, int(math.ceil(duration / per)))]
    else:
        per = max(4.0, duration / n_images)
        cuts = []
        if lines:
            # 가사 줄 시작 중에서, 대략 per 간격이 되는 곳을 장면 바꿀 곳으로
            starts = [ln['start'] for ln in lines if 2.0 < ln['start'] < duration - 2.0]
            last = 0.0
            for t in starts:
                if t - last >= per * 0.8:
                    cuts.append(t)
                    last = t
        if not cuts:
            k = max(1, int(round(duration / per)))
            cuts = [duration * i / k for i in range(1, k)]
    edges = [0.0] + [c for c in cuts if 2.0 <= c <= duration - 2.0] + [duration]
    out = []
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        if b - a > 1e-6:
            out.append((i % n_images, round(a, 3), round(b - a, 3)))
    # 마지막 장면이 너무 짧으면 앞과 합침
    if len(out) > 1 and out[-1][2] < 2.0:
        k, a, d = out[-2]
        out[-2:] = [(k, a, round(d + out[-1][2], 3))]
    return out


# ---------------- ffmpeg 명령 ----------------

def build_command(ffmpeg, images, audio_path, plan, size, ass_name=None, wave=False, wave_color='#FFFFFF',
                  out_path='mv.mp4', duration=None, crf=20, preset='medium'):
    """ffmpeg 명령 목록 (작업 폴더를 cwd 로 실행해야 자막 파일 이름이 맞음)."""
    w, h = size
    W2, H2 = w * 2, h * 2                       # 확대 움직임이 떨리지 않게 두 배 크기에서 자름
    cmd = [ffmpeg, '-hide_banner', '-y']
    lens = []
    for i, (k, _start, d) in enumerate(plan):
        ln = d + (FADE if i < len(plan) - 1 else 0)
        lens.append(ln)
        cmd += ['-loop', '1', '-framerate', str(FPS), '-t', f'{ln:.3f}', '-i', str(images[k])]
    cmd += ['-i', str(audio_path)]
    a_idx = len(plan)
    parts = []
    for i, ln in enumerate(lens):
        frames = max(1, int(round(ln * FPS)))
        zin = i % 2 == 0
        z = f"1+{ZOOM}*on/{frames}" if zin else f"{1 + ZOOM}-{ZOOM}*on/{frames}"
        parts.append(
            f'[{i}:v]format=rgb24,split[b{i}][f{i}];'
            f'[b{i}]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,crop={w // 4}:{h // 4},'
            f'boxblur=10:3,eq=brightness=-0.12,scale={W2}:{H2}[bb{i}];'   # 흐린 배경은 작게 흐린 뒤 키움 (빠름)
            f'[f{i}]scale={W2}:{H2}:force_original_aspect_ratio=decrease[ff{i}];'
            f'[bb{i}][ff{i}]overlay=(W-w)/2:(H-h)/2,'
            f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={FPS},"
            f'setsar=1,format=yuv420p[v{i}]')
    last = 'v0'
    offset = 0.0
    for i in range(1, len(plan)):
        offset += plan[i - 1][2]
        parts.append(f'[{last}][v{i}]xfade=transition=fade:duration={FADE}:offset={offset:.3f}[x{i}]')
        last = f'x{i}'
    if wave:
        wh = int(h * 0.12)
        parts.append(f'[{a_idx}:a]showwaves=s={w}x{wh}:mode=cline:rate={FPS}:draw=full:'
                     f'colors=0x{_hex(wave_color)}@0.7,format=yuva420p[wv]')
        parts.append(f'[{last}][wv]overlay=0:H-h-{int(h * 0.02)}[wo]')
        last = 'wo'
    if ass_name:
        parts.append(f'[{last}]ass={ass_name}[vo]')
        last = 'vo'
    cmd += ['-filter_complex', ';'.join(parts), '-map', f'[{last}]', '-map', f'{a_idx}:a',
            '-c:v', 'libx264', '-preset', preset, '-crf', str(int(crf)), '-pix_fmt', 'yuv420p', '-r', str(FPS),
            '-c:a', 'aac', '-b:a', '192k']
    if duration:
        cmd += ['-t', f'{duration:.3f}']
    cmd += ['-movflags', '+faststart', str(out_path)]
    return cmd
