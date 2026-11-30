// 피아노롤 악보 편집기 (캔버스). 음표 단위: 박(beat)
'use strict';

const PR = {
  LOW: 36,          // C2
  HIGH: 84,         // C6
  ROW: 16,          // 음 높이 한 칸(px)
  BEAT: 64,         // 1박 너비(px)
  KEYS: 46,         // 왼쪽 건반 너비
  TOP: 20,          // 위쪽 마디 번호 영역
  NAMES: ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'],
};

class PianoRoll {
  constructor(canvas, onChange) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.onChange = onChange || (() => {});
    this.notes = [];
    this.snap = 0.5;
    this.bpm = 100;
    this.selected = null;
    this.drag = null;
    this.playhead = -1;
    this.editor = null;
    this.lastLength = 1;
    canvas.addEventListener('mousedown', (e) => this.down(e));
    window.addEventListener('mousemove', (e) => this.move(e));
    window.addEventListener('mouseup', () => this.up());
    canvas.addEventListener('dblclick', (e) => this.dbl(e));
    canvas.addEventListener('contextmenu', (e) => this.ctxmenu(e));
    canvas.tabIndex = 0;
    canvas.addEventListener('keydown', (e) => this.key(e));
    this.resize();
  }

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
  snapBeat(b) { return Math.max(0, Math.round(b / this.snap) * this.snap); }
  floorSnap(b) { return Math.max(0, Math.floor(b / this.snap) * this.snap); }

  pos(e) {
    const r = this.canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  hit(p) {
    for (let i = this.notes.length - 1; i >= 0; i--) {
      const n = this.notes[i];
      const x0 = this.xOf(n.start), x1 = this.xOf(n.start + n.length), y0 = this.yOf(n.pitch);
      if (p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y < y0 + PR.ROW) {
        return { note: n, edge: x1 - p.x <= 6 };
      }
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

  down(e) {
    this.closeEditor(true);
    this.canvas.focus();
    if (e.button !== 0) return;
    const p = this.pos(e);
    if (p.x < PR.KEYS) { if (p.y > PR.TOP) this.preview(this.pitchAt(p.y)); return; }
    if (p.y < PR.TOP) return;
    const h = this.hit(p);
    if (h) {
      this.selected = h.note;
      this.drag = h.edge
        ? { mode: 'resize', note: h.note }
        : { mode: 'move', note: h.note, dx: this.beatAt(p.x) - h.note.start, dp: 0 };
    } else {
      const n = { start: this.floorSnap(this.beatAt(p.x)), length: this.lastLength, pitch: this.pitchAt(p.y), lyric: '라' };
      this.notes.push(n);
      this.selected = n;
      this.drag = { mode: 'resize', note: n, created: true };
      this.preview(n.pitch);
    }
    this.draw();
  }

  move(e) {
    if (!this.drag) return;
    const p = this.pos(e);
    const n = this.drag.note;
    if (this.drag.mode === 'move') {
      n.start = this.snapBeat(this.beatAt(p.x) - this.drag.dx);
      const pitch = Math.min(PR.HIGH, Math.max(PR.LOW, this.pitchAt(p.y)));
      if (pitch !== n.pitch) { n.pitch = pitch; this.preview(pitch); }
    } else {
      n.length = Math.max(this.snap, this.snapBeat(this.beatAt(p.x)) - n.start);
    }
    this.drag.moved = true;
    this.draw();
  }

  up() {
    if (!this.drag) return;
    if (this.drag.mode === 'resize') this.lastLength = this.drag.note.length;
    this.drag = null;
    this.resize();
    this.onChange();
  }

  dbl(e) {
    const h = this.hit(this.pos(e));
    if (h) this.openEditor(h.note);
  }

  ctxmenu(e) {
    e.preventDefault();
    const h = this.hit(this.pos(e));
    if (h) this.remove(h.note);
  }

  key(e) {
    if (this.editor) return;
    const n = this.selected;
    if (!n) return;
    if (e.key === 'Delete' || e.key === 'Backspace') { this.remove(n); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { n.pitch = Math.min(PR.HIGH, n.pitch + 1); this.preview(n.pitch); this.changed(); e.preventDefault(); }
    else if (e.key === 'ArrowDown') { n.pitch = Math.max(PR.LOW, n.pitch - 1); this.preview(n.pitch); this.changed(); e.preventDefault(); }
    else if (e.key === 'Enter') { this.openEditor(n); e.preventDefault(); }
  }

  changed() { this.resize(); this.onChange(); }

  remove(n) {
    this.notes = this.notes.filter((x) => x !== n);
    if (this.selected === n) this.selected = null;
    this.changed();
  }

  sorted() { return [...this.notes].sort((a, b) => a.start - b.start); }

  openEditor(n) {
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
        if (next) { this.selected = next; this.openEditor(next); this.draw(); }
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

  setLyrics(text) {
    const chars = [...text.replace(/\s+/g, '')];
    const list = this.sorted();
    list.forEach((n, i) => { if (i < chars.length) n.lyric = chars[i]; });
    this.changed();
    return { applied: Math.min(chars.length, list.length), notes: list.length, chars: chars.length };
  }

  toScore() {
    return {
      bpm: this.bpm,
      notes: this.sorted().map((n) => ({ start: n.start, length: n.length, pitch: n.pitch, lyric: n.lyric })),
    };
  }

  load(score) {
    this.bpm = Number(score.bpm) || 100;
    this.notes = (score.notes || []).map((n) => ({
      start: Number(n.start), length: Number(n.length), pitch: Number(n.pitch), lyric: String(n.lyric || '라'),
    }));
    this.selected = null;
    this.changed();
  }

  // ---------- 미리듣기 (단순 음색) ----------
  audio() {
    if (!this.ac) this.ac = new AudioContext();
    return this.ac;
  }

  preview(pitch) {
    const ac = this.audio();
    const t = ac.currentTime;
    this.tone(ac, pitch, t, 0.25);
  }

  tone(ac, pitch, t, dur) {
    const o = ac.createOscillator();
    const g = ac.createGain();
    o.type = 'triangle';
    o.frequency.value = 440 * Math.pow(2, (pitch - 69) / 12);
    g.gain.setValueAtTime(0, t);
    g.gain.linearRampToValueAtTime(0.2, t + 0.02);
    g.gain.setValueAtTime(0.2, t + Math.max(0.03, dur - 0.05));
    g.gain.linearRampToValueAtTime(0, t + dur);
    o.connect(g).connect(ac.destination);
    o.start(t);
    o.stop(t + dur + 0.02);
    this.playing = this.playing || [];
    this.playing.push(o);
  }

  play() {
    this.stop();
    const ac = this.audio();
    const spb = 60 / this.bpm;
    const t0 = ac.currentTime + 0.1;
    for (const n of this.notes) this.tone(ac, n.pitch, t0 + n.start * spb, n.length * spb);
    const end = this.notes.reduce((m, n) => Math.max(m, n.start + n.length), 0);
    const tick = () => {
      const beat = (ac.currentTime - t0) / spb;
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
    cancelAnimationFrame(this.raf);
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
      if (bar) { c.fillStyle = '#9a9caa'; c.font = '11px sans-serif'; c.fillText(String(b / 4 + 1), x + 3, 14); }
    }
    const bad = this.overlaps();
    for (const n of this.notes) {
      const x = this.xOf(n.start), y = this.yOf(n.pitch), w = n.length * PR.BEAT;
      c.fillStyle = bad.has(n) ? '#b33' : n === this.selected ? '#f07b7f' : (n.lyric === '-' ? '#7d5a9c' : '#e0474c');
      c.fillRect(x + 1, y + 1, Math.max(3, w - 2), PR.ROW - 2);
      c.fillStyle = '#fff';
      c.font = '12px "Malgun Gothic", sans-serif';
      c.fillText(n.lyric, x + 4, y + 12);
    }
    if (this.playhead >= 0) {
      c.fillStyle = '#4c8de0';
      c.fillRect(this.xOf(this.playhead), 0, 2, H);
    }
  }
}

if (typeof module !== 'undefined') module.exports = { PianoRoll, PR };
