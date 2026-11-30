// 피아노롤 악보 편집기 (캔버스). 음표 단위: 박(beat)
// 조작: 빈 곳 클릭=추가, Shift+빈 곳 끌기=범위 선택, Shift/Ctrl+클릭=선택 추가/해제, 끌기=이동(선택된 음표 함께),
//       오른쪽 끝 끌기=길이, 더블클릭/Enter=가사, 우클릭/Delete=삭제, ↑↓=반음(Shift: 옥타브),
//       Ctrl+A 전체 선택, Ctrl+C/X/V 복사/잘라내기/붙여넣기, Ctrl+Z 실행취소, Ctrl+Y/Ctrl+Shift+Z 다시 실행
'use strict';

const PR = {
  LOW: 36,          // C2
  HIGH: 84,         // C6
  ROW: 16,          // 음 높이 한 칸(px)
  BEAT: 64,         // 1박 너비(px)
  KEYS: 46,         // 왼쪽 건반 너비
  TOP: 32,          // 위쪽 마디 번호·템포 표시 영역
  HISTORY: 200,     // 실행취소 단계 수
};

// 한글 모음 -> 대략적인 포먼트(Hz). 미리듣기 음색용
const VOWEL_FORMANTS = {
  a: [800, 1200, 2700], e: [480, 1850, 2600], i: [300, 2250, 3000], o: [480, 820, 2600],
  u: [340, 800, 2400], eo: [600, 1000, 2600], eu: [380, 1400, 2500],
};
const JUNG_VOWEL = ['a', 'e', 'a', 'e', 'eo', 'e', 'eo', 'e', 'o', 'a', 'e', 'e', 'o', 'u', 'eo', 'e', 'i', 'u', 'eu', 'i', 'i'];

function vowelOf(lyric) {
  const c = (lyric || '').charCodeAt(0);
  if (c >= 0xac00 && c <= 0xd7a3) return JUNG_VOWEL[Math.floor(((c - 0xac00) % 588) / 28)];
  return 'a';
}

class PianoRoll {
  constructor(canvas, onChange, onSelect) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.onChange = onChange || (() => {});
    this.onSelect = onSelect || (() => {});
    this.notes = [];
    this.curves = {};          // {이름: [[박, 값], ...]} — 곡선 레인에서 편집
    this.ghosts = [];          // 다른 트랙 음표 (흐리게 표시)
    this.mode = 'notes';       // 'notes' 음표 편집 / 'pitch' 음높이 그리기
    this.snap = 0.5;
    this.bpm = 100;
    this.tempos = [];          // 템포 변화 [[박, bpm], ...] (0박 뒤) — 모든 트랙 공통
    this.selected = new Set();
    this.drag = null;
    this.playhead = -1;
    this.editor = null;
    this.lastLength = 1;
    this.cursorBeat = 0;
    this.clipboard = [];
    this.undoStack = [];
    this.redoStack = [];
    this.saved = '[]';
    canvas.addEventListener('mousedown', (e) => this.down(e));
    window.addEventListener('mousemove', (e) => this.move(e));
    window.addEventListener('mouseup', () => this.up());
    canvas.addEventListener('dblclick', (e) => this.dbl(e));
    canvas.addEventListener('contextmenu', (e) => this.ctxmenu(e));
    canvas.tabIndex = 0;
    canvas.addEventListener('keydown', (e) => this.key(e));
    this.resize();
  }

  // ---------- 실행취소 ----------
  snapshot() {
    return JSON.stringify({
      n: this.notes.map((n) => [n.start, n.length, n.pitch, n.lyric, n.pron || '', !!n.ws, n.vib || null]),
      c: this.curves,
    });
  }

  restore(json) {
    const d = JSON.parse(json);
    this.notes = d.n.map(([start, length, pitch, lyric, pron, ws, vib]) => PianoRoll.note({ start, length, pitch, lyric, pron, ws, vib }));
    this.curves = d.c || {};
    this.selected = new Set();
    this.saved = json;
    this.onSelect();
  }

  // 트랙 바꿀 때: 음표·곡선·실행취소 기록을 통째로 꺼내고 넣기
  exportState() {
    this.commit();
    return { notes: this.notes, curves: this.curves, undo: this.undoStack, redo: this.redoStack, saved: this.saved };
  }

  importState(st) {
    this.notes = st.notes || [];
    this.curves = st.curves || {};
    this.undoStack = st.undo || [];
    this.redoStack = st.redo || [];
    this.saved = st.saved || this.snapshot();
    this.selected = new Set();
    this.resize();
    this.onChange();
    this.onSelect();
  }

  static note(n) {
    const out = { start: Number(n.start), length: Number(n.length), pitch: Number(n.pitch), lyric: String(n.lyric || '라') };
    if (n.pron) out.pron = String(n.pron);
    if (n.ws) out.ws = true;
    if (n.vib && Number(n.vib.depth) > 0) {
      out.vib = { depth: Number(n.vib.depth), rate: Number(n.vib.rate ?? 5.5), start: Number(n.vib.start ?? 0.3) };
    }
    return out;
  }

  commit() {
    const now = this.snapshot();
    if (now === this.saved) return;
    this.undoStack.push(this.saved);
    if (this.undoStack.length > PR.HISTORY) this.undoStack.shift();
    this.redoStack = [];
    this.saved = now;
  }

  undo() {
    if (!this.undoStack.length) return false;
    this.redoStack.push(this.saved);
    this.restore(this.undoStack.pop());
    this.resize(); this.onChange();
    return true;
  }

  redo() {
    if (!this.redoStack.length) return false;
    this.undoStack.push(this.saved);
    this.restore(this.redoStack.pop());
    this.resize(); this.onChange();
    return true;
  }

  changed() { this.commit(); this.resize(); this.onChange(); }

  // ---------- 템포 (박 <-> 초) ----------
  tempoPoints() {
    const pts = [[0, this.bpm], ...this.tempos.filter(([b]) => b > 0)];
    return pts.sort((a, b) => a[0] - b[0]);
  }

  beatToSec(beat) {
    const pts = this.tempoPoints();
    let sec = 0;
    for (let i = 0; i < pts.length; i++) {
      const [b0, bpm] = pts[i];
      const b1 = i + 1 < pts.length ? pts[i + 1][0] : Infinity;
      if (beat <= b1 || i === pts.length - 1) return sec + (beat - b0) * 60 / bpm;
      sec += (b1 - b0) * 60 / bpm;
    }
    return sec;
  }

  secToBeat(t) {
    const pts = this.tempoPoints();
    let sec = 0;
    for (let i = 0; i < pts.length; i++) {
      const [b0, bpm] = pts[i];
      const b1 = i + 1 < pts.length ? pts[i + 1][0] : Infinity;
      const len = (b1 - b0) * 60 / bpm;
      if (t <= sec + len || i === pts.length - 1) return b0 + (t - sec) * bpm / 60;
      sec += len;
    }
    return 0;
  }

  // 템포 변화 넣기(같은 위치면 바꿈) / 빼기. beat <= 0 이면 처음 템포(BPM)를 바꿈
  setTempo(beat, bpm) {
    if (beat <= 1e-9) { this.bpm = bpm; this.draw(); return; }
    this.tempos = this.tempos.filter(([b]) => Math.abs(b - beat) > 1e-9);
    this.tempos.push([+beat.toFixed(6), bpm]);
    this.tempos.sort((a, b) => a[0] - b[0]);
    this.draw();
  }

  removeTempo(beat) {
    this.tempos = this.tempos.filter(([b]) => Math.abs(b - beat) > 1e-9);
    this.draw();
  }

  // ---------- 좌표 ----------
  beats() {
    const end = this.notes.reduce((m, n) => Math.max(m, n.start + n.length), 0);
    return Math.max(64, Math.ceil((end + 16) / 4) * 4);
  }

  resize() {
    const w = PR.KEYS + this.beats() * PR.BEAT;
    const h = PR.TOP + (PR.HIGH - PR.LOW + 1) * PR.ROW;
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
    this.draw();
  }

  yOf(pitch) { return PR.TOP + (PR.HIGH - pitch) * PR.ROW; }
  xOf(beat) { return PR.KEYS + beat * PR.BEAT; }
  pitchAt(y) { return PR.HIGH - Math.floor((y - PR.TOP) / PR.ROW); }
  beatAt(x) { return (x - PR.KEYS) / PR.BEAT; }
  snapBeat(b) { return Math.round(b / this.snap) * this.snap; }
  floorSnap(b) { return Math.max(0, Math.floor(b / this.snap) * this.snap); }

  pos(e) {
    const r = this.canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  // 위쪽 마디·템포 줄은 세로 스크롤해도 보이는 자리에 그림
  scrollY() { const p = this.canvas.parentElement; return p ? p.scrollTop : 0; }
  inRuler(p) { const y0 = this.scrollY(); return p.y >= y0 && p.y < y0 + PR.TOP; }

  hit(p) {
    for (let i = this.notes.length - 1; i >= 0; i--) {
      const n = this.notes[i];
      const x0 = this.xOf(n.start), x1 = this.xOf(n.start + n.length), y0 = this.yOf(n.pitch);
      if (p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y < y0 + PR.ROW) return { note: n, edge: x1 - p.x <= 6 };
    }
    return null;
  }

  overlaps() {
    const s = [...this.notes].sort((a, b) => a.start - b.start);
    const bad = new Set();
    for (let i = 1; i < s.length; i++) {
      if (s[i].start < s[i - 1].start + s[i - 1].length - 1e-6) { bad.add(s[i]); bad.add(s[i - 1]); }
    }
    return bad;
  }

  // ---------- 마우스 ----------
  down(e) {
    this.closeEditor(true);
    this.canvas.focus();
    const p = this.pos(e);
    if (this.mode === 'pitch' && p.x >= PR.KEYS && !this.inRuler(p) && p.y >= PR.TOP && (e.button === 0 || e.button === 2)) {
      const pt = { b: this.beatAt(p.x), m: this.midiAt(p.y) };
      this.drag = { mode: 'pitch', erase: e.button === 2, last: pt };
      this.drawPitch(pt, pt, e.button === 2);
      return;
    }
    if (e.button !== 0) return;
    if (p.x < PR.KEYS) { if (!this.inRuler(p) && p.y > PR.TOP) this.preview(this.pitchAt(p.y)); return; }
    if (this.inRuler(p) || p.y < PR.TOP) { this.cursorBeat = this.floorSnap(this.beatAt(p.x)); this.draw(); return; }
    const h = this.hit(p);
    const additive = e.shiftKey || e.ctrlKey || e.metaKey;
    if (h) {
      if (additive) {
        if (this.selected.has(h.note)) this.selected.delete(h.note); else this.selected.add(h.note);
        this.draw();
        return;
      }
      if (!this.selected.has(h.note)) this.selected = new Set([h.note]);
      if (h.edge) {
        this.drag = { mode: 'resize', note: h.note };
      } else {
        const group = [...this.selected].map((n) => ({ n, start: n.start, pitch: n.pitch }));
        this.drag = { mode: 'move', note: h.note, beat0: this.beatAt(p.x), pitch0: this.pitchAt(p.y), group };
      }
    } else if (e.shiftKey) {
      this.drag = { mode: 'box', x0: p.x, y0: p.y, x1: p.x, y1: p.y };
    } else {
      const n = { start: this.floorSnap(this.beatAt(p.x)), length: this.lastLength, pitch: this.pitchAt(p.y), lyric: '라' };
      this.notes.push(n);
      this.selected = new Set([n]);
      this.drag = { mode: 'resize', note: n, created: true };
      this.preview(n.pitch, n.lyric);
    }
    this.cursorBeat = this.floorSnap(this.beatAt(p.x));
    this.draw();
    this.onSelect();
  }

  move(e) {
    if (!this.drag) return;
    const p = this.pos(e);
    const d = this.drag;
    if (d.mode === 'pitch') {
      const pt = { b: this.beatAt(p.x), m: this.midiAt(p.y) };
      this.drawPitch(d.last, pt, d.erase);
      d.last = pt;
      return;
    }
    if (d.mode === 'move') {
      const db = this.snapBeat(this.beatAt(p.x) - d.beat0);
      const minStart = Math.min(...d.group.map((g) => g.start));
      const shift = Math.max(db, -minStart);
      let dp = this.pitchAt(p.y) - d.pitch0;
      const lo = Math.min(...d.group.map((g) => g.pitch)), hi = Math.max(...d.group.map((g) => g.pitch));
      dp = Math.max(PR.LOW - lo, Math.min(PR.HIGH - hi, dp));
      for (const g of d.group) { g.n.start = g.start + shift; g.n.pitch = g.pitch + dp; }
      if (dp !== d.lastDp) { d.lastDp = dp; this.preview(d.note.pitch, d.note.lyric); }
    } else if (d.mode === 'resize') {
      d.note.length = Math.max(this.snap, this.snapBeat(this.beatAt(p.x)) - d.note.start);
    } else if (d.mode === 'box') {
      d.x1 = p.x; d.y1 = p.y;
      const [xa, xb] = [Math.min(d.x0, d.x1), Math.max(d.x0, d.x1)];
      const [ya, yb] = [Math.min(d.y0, d.y1), Math.max(d.y0, d.y1)];
      this.selected = new Set(this.notes.filter((n) => {
        const x0 = this.xOf(n.start), x1 = this.xOf(n.start + n.length), y0 = this.yOf(n.pitch);
        return x1 >= xa && x0 <= xb && y0 + PR.ROW >= ya && y0 <= yb;
      }));
    }
    this.draw();
  }

  up() {
    if (!this.drag) return;
    const d = this.drag;
    this.drag = null;
    if (d.mode === 'resize') this.lastLength = d.note.length;
    if (d.mode === 'box') { this.draw(); this.onSelect(); return; }
    if (d.mode === 'pitch') { this.changed(); return; }
    this.changed();
    this.onSelect();
  }

  dbl(e) {
    const h = this.hit(this.pos(e));
    if (h) this.openEditor(h.note);
  }

  ctxmenu(e) {
    e.preventDefault();
    if (this.mode === 'pitch') return;
    const h = this.hit(this.pos(e));
    if (h) this.remove(this.selected.has(h.note) ? [...this.selected] : [h.note]);
  }

  // ---------- 키보드 ----------
  key(e) {
    if (this.editor) return;
    const ctrl = e.ctrlKey || e.metaKey;
    const k = e.key.toLowerCase();
    if (ctrl && k === 'z' && !e.shiftKey) { this.undo(); e.preventDefault(); return; }
    if (ctrl && (k === 'y' || (k === 'z' && e.shiftKey))) { this.redo(); e.preventDefault(); return; }
    if (ctrl && k === 'a') { this.selected = new Set(this.notes); this.draw(); this.onSelect(); e.preventDefault(); return; }
    if (ctrl && k === 'c') { this.copy(); e.preventDefault(); return; }
    if (ctrl && k === 'x') { this.copy(); this.remove([...this.selected]); e.preventDefault(); return; }
    if (ctrl && k === 'v') { this.paste(); e.preventDefault(); return; }
    const sel = [...this.selected];
    if (!sel.length) return;
    if (e.key === 'Delete' || e.key === 'Backspace') { this.remove(sel); e.preventDefault(); }
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      const step = (e.key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 12 : 1);
      if (sel.every((n) => n.pitch + step >= PR.LOW && n.pitch + step <= PR.HIGH)) {
        sel.forEach((n) => { n.pitch += step; });
        this.preview(sel[0].pitch, sel[0].lyric);
        this.changed();
      }
      e.preventDefault();
    } else if (e.key === 'Enter') { this.openEditor(this.sortedOf(sel)[0]); e.preventDefault(); }
    else if (e.key === 'Escape') { this.selected = new Set(); this.draw(); this.onSelect(); }
  }

  copy() {
    const sel = this.sortedOf([...this.selected]);
    if (!sel.length) return 0;
    const base = sel[0].start;
    this.clipboard = sel.map((n) => PianoRoll.note({ ...n, start: n.start - base }));
    return sel.length;
  }

  paste(at) {
    if (!this.clipboard.length) return 0;
    let base = at;
    if (base === undefined) {
      const sel = [...this.selected];
      base = sel.length ? Math.max(...sel.map((n) => n.start + n.length)) : this.cursorBeat;
    }
    const added = this.clipboard.map((c) => PianoRoll.note({ ...c, start: base + c.start }));
    this.notes.push(...added);
    this.selected = new Set(added);
    this.changed();
    this.onSelect();
    return added.length;
  }

  remove(list) {
    const kill = new Set(list);
    this.notes = this.notes.filter((x) => !kill.has(x));
    list.forEach((n) => this.selected.delete(n));
    this.changed();
    this.onSelect();
  }

  sorted() { return this.sortedOf(this.notes); }
  sortedOf(list) { return [...list].sort((a, b) => a.start - b.start || b.pitch - a.pitch); }

  // ---------- 가사 편집 ----------
  openEditor(n) {
    if (!n) return;
    this.closeEditor(true);
    const wrap = this.canvas.parentElement;
    const input = document.createElement('input');
    input.type = 'text';
    input.value = n.lyric;
    input.maxLength = 1;
    Object.assign(input.style, {
      position: 'absolute', left: `${this.canvas.offsetLeft + this.xOf(n.start)}px`,
      top: `${this.canvas.offsetTop + this.yOf(n.pitch) - 4}px`, width: '42px', minWidth: '42px',
      height: `${PR.ROW + 8}px`, padding: '0 4px', zIndex: 10, flex: 'none',
    });
    wrap.style.position = 'relative';
    wrap.appendChild(input);
    this.editor = { input, note: n };
    input.focus();
    input.select();
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { this.closeEditor(true); this.canvas.focus(); e.preventDefault(); }
      else if (e.key === 'Escape') { this.closeEditor(false); this.canvas.focus(); }
      else if (e.key === 'Tab') {
        e.preventDefault();
        const list = this.sorted();
        const next = list[list.indexOf(n) + (e.shiftKey ? -1 : 1)];
        this.closeEditor(true);
        if (next) { this.selected = new Set([next]); this.openEditor(next); this.draw(); }
      }
    });
    input.addEventListener('blur', () => setTimeout(() => this.closeEditor(true), 0));
  }

  closeEditor(commit) {
    if (!this.editor) return;
    const { input, note } = this.editor;
    this.editor = null;
    const v = input.value.trim();
    if (commit && v) note.lyric = v;
    input.remove();
    this.changed();
  }

  // 띄어쓰기는 단어 경계: 공백 다음 글자의 음표에 "단어 시작" 표시 (음운 변동 계산에 사용)
  setLyrics(text) {
    const tokens = [];
    let space = false;
    for (const ch of text) {
      if (/\s/.test(ch)) { space = true; continue; }
      tokens.push({ ch, ws: space && tokens.length > 0 && ch !== '-' });
      space = false;
    }
    const sel = this.sortedOf([...this.selected]);
    const list = sel.length > 1 ? sel : this.sorted();  // 여러 개 선택했으면 선택한 음표에만
    list.forEach((n, i) => {
      if (i >= tokens.length) return;
      n.lyric = tokens[i].ch;
      if (tokens[i].ws) n.ws = true; else delete n.ws;
      if (n.lyric === '-') delete n.pron;
    });
    this.changed();
    this.onSelect();
    return { applied: Math.min(tokens.length, list.length), notes: list.length, chars: tokens.length };
  }

  // 선택한 음표 하나의 가사/발음/단어 시작 바꾸기
  updateSelected(fields) {
    const sel = [...this.selected];
    if (sel.length !== 1) return false;
    const n = sel[0];
    if ('lyric' in fields && fields.lyric) n.lyric = fields.lyric;
    if ('pron' in fields) { if (fields.pron && n.lyric !== '-') n.pron = fields.pron; else delete n.pron; }
    if ('ws' in fields) { if (fields.ws) n.ws = true; else delete n.ws; }
    this.changed();
    return true;
  }

  toScore() {
    const curves = {};
    for (const [k, v] of Object.entries(this.curves)) if (v && v.length) curves[k] = v;
    const out = { bpm: this.bpm, notes: this.sorted().map((n) => PianoRoll.note(n)) };
    if (this.tempos.length) out.tempos = this.tempos.map(([b, v]) => [b, v]);
    if (Object.keys(curves).length) out.curves = curves;
    return out;
  }

  // 선택한 음표들의 비브라토 (depth 0 = 끄기)
  setVibrato(vib) {
    const sel = [...this.selected];
    if (!sel.length) return 0;
    sel.forEach((n) => { if (vib && vib.depth > 0) n.vib = { ...vib }; else delete n.vib; });
    this.changed();
    return sel.length;
  }

  // 세로 위치 -> 소수점 MIDI (칸 가운데가 정수)
  midiAt(y) { return PR.HIGH - (y - PR.TOP) / PR.ROW + 0.5; }

  noteAt(beat) {
    return this.notes.find((n) => beat >= n.start - 1e-9 && beat < n.start + n.length - 1e-9) || null;
  }

  // 음높이 그리기: a~b 구간을 1/16박 점으로, 음표가 있는 곳만 (그 음표 기준 편차, ±12반음)
  drawPitch(a, b, erase) {
    const step = 1 / 16;
    const [p, q] = a.b <= b.b ? [a, b] : [b, a];
    const lo = Math.round(p.b / step) * step, hi = Math.round(q.b / step) * step;
    const pts = (this.curves.pitch || []).filter(([x]) => x < lo - 1e-9 || x > hi + 1e-9);
    if (!erase) {
      for (let x = lo; x <= hi + 1e-9; x += step) {
        const n = this.noteAt(x);
        if (!n) continue;
        const t = q.b === p.b ? 0 : (x - p.b) / (q.b - p.b);
        const m = p.m + Math.min(1, Math.max(0, t)) * (q.m - p.m);
        pts.push([+x.toFixed(6), +Math.max(-12, Math.min(12, m - n.pitch)).toFixed(3)]);
      }
    }
    pts.sort((u, v) => u[0] - v[0]);
    if (pts.length) this.curves.pitch = pts; else delete this.curves.pitch;
    this.draw();
  }

  // 곡선 값 읽기 (엔진 curves.py 와 같은 규칙: 점 사이가 1/4박보다 멀면 기본값)
  curveAt(name, beat, def) {
    const pts = this.curves[name];
    if (!pts || !pts.length) return def;
    let lo = 0, hi = pts.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (pts[m][0] < beat) lo = m + 1; else hi = m; }
    if (lo < pts.length && Math.abs(pts[lo][0] - beat) < 1e-9) return pts[lo][1];
    if (lo > 0 && lo < pts.length && pts[lo][0] - pts[lo - 1][0] <= 0.25) {
      const [x0, y0] = pts[lo - 1], [x1, y1] = pts[lo];
      return y0 + (beat - x0) / (x1 - x0) * (y1 - y0);
    }
    return def;
  }

  pitchOffsetAt(beat, note) {
    let off = this.curveAt('pitch', beat, 0);
    if (note && note.vib && note.vib.depth > 0) {
      const s0 = this.beatToSec(note.start), s1 = this.beatToSec(note.start + note.length);
      const a = s0 + (s1 - s0) * note.vib.start, b = s1, t = this.beatToSec(beat);
      if (t >= a && t < b) {
        const fi = Math.min(1, (t - a) / 0.15), fo = Math.min(1, (b - t) / 0.08);
        off += note.vib.depth * Math.sin(2 * Math.PI * note.vib.rate * (t - a)) * fi * fo;
      }
    }
    return off;
  }

  load(score, keepHistory) {
    this.bpm = Number(score.bpm) || 100;
    this.tempos = Array.isArray(score.tempos) ? score.tempos.map(([b, v]) => [Number(b), Number(v)]) : [];
    this.notes = (score.notes || []).map((n) => PianoRoll.note(n));
    this.curves = score.curves ? JSON.parse(JSON.stringify(score.curves)) : {};
    this.selected = new Set();
    this.onSelect();
    if (keepHistory) this.commit();
    else { this.undoStack = []; this.redoStack = []; this.saved = this.snapshot(); }
    this.resize();
    this.onChange();
  }

  // ---------- 미리듣기: 톱니파 + 모음 포먼트 필터 + 비브라토 ----------
  audio() {
    if (!this.ac) this.ac = new AudioContext();
    return this.ac;
  }

  preview(pitch, lyric) {
    const ac = this.audio();
    this.voice(ac, pitch, ac.currentTime, 0.3, lyric, null);
  }

  voice(ac, pitch, t, dur, lyric, glideFrom) {
    const freq = 440 * Math.pow(2, (pitch - 69) / 12);
    const osc = ac.createOscillator();
    osc.type = 'sawtooth';
    if (glideFrom != null) {
      osc.frequency.setValueAtTime(440 * Math.pow(2, (glideFrom - 69) / 12), t);
      osc.frequency.exponentialRampToValueAtTime(freq, t + Math.min(0.06, dur / 3));
    } else {
      osc.frequency.setValueAtTime(freq, t);
    }
    // 비브라토: 0.25초 뒤부터 5.5Hz, ±0.3반음
    const lfo = ac.createOscillator();
    const lfoGain = ac.createGain();
    lfo.frequency.value = 5.5;
    lfoGain.gain.setValueAtTime(0, t);
    if (dur > 0.35) lfoGain.gain.linearRampToValueAtTime(freq * 0.017, t + Math.min(dur, 0.5));
    lfo.connect(lfoGain).connect(osc.frequency);
    const out = ac.createGain();
    const peak = 0.12;
    out.gain.setValueAtTime(0, t);
    out.gain.linearRampToValueAtTime(peak, t + 0.03);
    out.gain.setValueAtTime(peak, t + Math.max(0.04, dur - 0.06));
    out.gain.linearRampToValueAtTime(0, t + dur);
    const formants = VOWEL_FORMANTS[vowelOf(lyric)];
    formants.forEach((f, i) => {
      const bp = ac.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.value = f;
      bp.Q.value = 6 + i * 2;
      const g = ac.createGain();
      g.gain.value = [1, 0.6, 0.3][i] * 4;
      osc.connect(bp).connect(g).connect(out);
    });
    out.connect(ac.destination);
    osc.start(t); lfo.start(t);
    osc.stop(t + dur + 0.02); lfo.stop(t + dur + 0.02);
    this.playing = this.playing || [];
    this.playing.push(osc, lfo);
  }

  play() {
    this.stop();
    const ac = this.audio();
    const t0 = ac.currentTime + 0.1;
    const list = this.sorted();
    let prev = null;
    let lyric = '라';
    for (const n of list) {
      if (n.lyric !== '-') lyric = n.lyric;
      const tied = prev && Math.abs(prev.start + prev.length - n.start) < 1e-6;
      const s0 = this.beatToSec(n.start);
      this.voice(ac, n.pitch, t0 + s0, this.beatToSec(n.start + n.length) - s0, lyric, tied ? prev.pitch : null);
      prev = n;
    }
    const end = this.notes.reduce((m, n) => Math.max(m, n.start + n.length), 0);
    const tick = () => {
      const beat = this.secToBeat(ac.currentTime - t0);
      if (beat > end + 0.5 || !this.playing) { this.playhead = -1; this.draw(); return; }
      this.playhead = beat;
      this.draw();
      this.raf = requestAnimationFrame(tick);
    };
    this.raf = requestAnimationFrame(tick);
  }

  stop() {
    if (this.playing) this.playing.forEach((o) => { try { o.stop(); } catch { /* 이미 정지 */ } });
    this.playing = null;
    if (typeof cancelAnimationFrame !== 'undefined') cancelAnimationFrame(this.raf);
    this.playhead = -1;
    this.draw();
  }

  // ---------- 그리기 ----------
  draw() {
    const c = this.ctx, W = this.canvas.width, H = this.canvas.height;
    c.clearRect(0, 0, W, H);
    for (let p = PR.LOW; p <= PR.HIGH; p++) {
      const y = this.yOf(p);
      const black = [1, 3, 6, 8, 10].includes(p % 12);
      c.fillStyle = black ? '#121318' : '#17181d';
      c.fillRect(PR.KEYS, y, W, PR.ROW);
      c.fillStyle = black ? '#26272d' : '#d9d9de';
      c.fillRect(0, y, PR.KEYS - 2, PR.ROW - 1);
      if (p % 12 === 0) {
        c.fillStyle = '#333';
        c.font = '10px sans-serif';
        c.fillText(`C${p / 12 - 1}`, 4, y + 12);
        c.fillStyle = '#2b2d35';
        c.fillRect(PR.KEYS, y + PR.ROW - 1, W, 1);
      }
    }
    const beats = this.beats();
    for (let b = 0; b <= beats; b += this.snap) {
      const x = this.xOf(b);
      const bar = Math.abs(b % 4) < 1e-9, beat = Math.abs(b % 1) < 1e-9;
      c.fillStyle = bar ? '#4a4d58' : beat ? '#2c2e36' : '#1f2027';
      c.fillRect(x, PR.TOP, 1, H);
    }
    c.fillStyle = 'rgba(160,165,185,0.28)';
    for (const g of this.ghosts) c.fillRect(this.xOf(g.start) + 1, this.yOf(g.pitch) + 3, Math.max(3, g.length * PR.BEAT - 2), PR.ROW - 6);
    const bad = this.overlaps();
    for (const n of this.notes) {
      const x = this.xOf(n.start), y = this.yOf(n.pitch), w = n.length * PR.BEAT;
      c.fillStyle = bad.has(n) ? '#b33' : this.selected.has(n) ? '#f07b7f' : (n.lyric === '-' ? '#7d5a9c' : '#e0474c');
      c.fillRect(x + 1, y + 1, Math.max(3, w - 2), PR.ROW - 2);
      if (this.selected.has(n)) { c.strokeStyle = '#fff'; c.strokeRect(x + 1.5, y + 1.5, Math.max(3, w - 3), PR.ROW - 3); }
      c.fillStyle = '#fff';
      c.font = '12px "Malgun Gothic", sans-serif';
      c.fillText(n.pron ? `${n.lyric}(${n.pron})` : n.lyric, x + 4, y + 12);
      if (n.ws) { c.fillStyle = '#e0a447'; c.fillRect(x + 1, y + 1, 3, PR.ROW - 2); }
    }
    // 음높이 곡선·비브라토가 있으면 실제 부를 음높이를 선으로 표시
    if ((this.curves.pitch && this.curves.pitch.length) || this.notes.some((n) => n.vib)) {
      c.strokeStyle = '#ffd36b';
      c.lineWidth = 1.5;
      for (const n of this.notes) {
        c.beginPath();
        for (let b = n.start; b <= n.start + n.length + 1e-9; b += 1 / 32) {
          const y = this.yOf(n.pitch) + PR.ROW / 2 - this.pitchOffsetAt(b, n) * PR.ROW;
          if (b === n.start) c.moveTo(this.xOf(b), y); else c.lineTo(this.xOf(b), y);
        }
        c.stroke();
      }
      c.lineWidth = 1;
    }
    const d = this.drag;
    if (d && d.mode === 'box') {
      c.strokeStyle = '#4c8de0';
      c.setLineDash([4, 3]);
      c.strokeRect(Math.min(d.x0, d.x1), Math.min(d.y0, d.y1), Math.abs(d.x1 - d.x0), Math.abs(d.y1 - d.y0));
      c.setLineDash([]);
    }
    this.drawRuler(c, W, beats);
    if (this.playhead >= 0) {
      c.fillStyle = '#4c8de0';
      c.fillRect(this.xOf(this.playhead), 0, 2, H);
    }
  }

  // 마디 번호 + 템포(청록색 BPM) + 커서(주황) — 보이는 영역 맨 위에 고정
  drawRuler(c, W, beats) {
    const y0 = Math.min(this.scrollY(), Math.max(0, this.canvas.height - PR.TOP));
    c.fillStyle = '#101116';
    c.fillRect(0, y0, W, PR.TOP);
    c.fillStyle = '#2b2d35';
    c.fillRect(0, y0 + PR.TOP - 1, W, 1);
    c.font = '11px sans-serif';
    for (let b = 0; b <= beats; b += 4) {
      const x = this.xOf(b);
      c.fillStyle = '#4a4d58';
      c.fillRect(x, y0, 1, PR.TOP);
      c.fillStyle = '#9a9caa';
      c.fillText(String(b / 4 + 1), x + 3, y0 + 13);
    }
    c.font = '10px sans-serif';
    for (const [b, bpm] of this.tempoPoints()) {
      const x = this.xOf(b);
      c.fillStyle = '#5fc4a8';
      c.fillRect(x, y0 + 16, 2, PR.TOP - 16);
      c.fillText(`${+bpm.toFixed(2)} BPM`, x + 4, y0 + PR.TOP - 5);
    }
    c.fillStyle = '#e0a447';
    c.fillRect(this.xOf(this.cursorBeat) - 1, y0, 2, PR.TOP);
  }
}

if (typeof module !== 'undefined') module.exports = { PianoRoll, PR, vowelOf };
