// 자동 라벨 확인·수정 화면: 파형 위 음소 경계 표시·끌기, 음소 이름 수정, 구간 재생
'use strict';

const LE = { H: 280, LABEL_Y: 22, SNAP_PX: 6, MIN_DUR: 0.01 };

class LabelEditor {
  constructor(canvas, audioEl, onChange) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.audio = audioEl;
    this.onChange = onChange || (() => {});
    this.data = null;
    this.phones = [];
    this.selected = -1;
    this.pxPerSec = 300;
    this.drag = null;
    this.playhead = -1;
    this.dirty = false;
    canvas.tabIndex = 0;
    canvas.addEventListener('mousedown', (e) => this.down(e));
    window.addEventListener('mousemove', (e) => this.move(e));
    window.addEventListener('mouseup', () => this.up());
    canvas.addEventListener('dblclick', () => this.playSelected());
    canvas.addEventListener('keydown', (e) => this.key(e));
    if (this.audio) this.audio.addEventListener('timeupdate', () => this.checkStop());
  }

  load(data) {
    this.data = data;
    this.phones = [];
    let t = 0;
    data.ph_seq.forEach((ph, i) => {
      const d = data.ph_dur[i];
      this.phones.push({ ph, start: t, end: t + d });
      t += d;
    });
    if (this.phones.length) this.phones[this.phones.length - 1].end = data.seconds;
    this.selected = -1;
    this.dirty = false;
    this.resize();
    this.onChange();
  }

  toLabel() {
    return { ph_seq: this.phones.map((p) => p.ph), ph_dur: this.phones.map((p) => +(p.end - p.start).toFixed(6)) };
  }

  setZoom(pxPerSec) { this.pxPerSec = pxPerSec; this.resize(); }

  resize() {
    const secs = this.data ? this.data.seconds : 1;
    const w = Math.max(400, Math.ceil(secs * this.pxPerSec) + 20);
    if (this.canvas.width !== w) this.canvas.width = w;
    this.canvas.height = LE.H;
    this.draw();
  }

  x(t) { return 10 + t * this.pxPerSec; }
  t(x) { return (x - 10) / this.pxPerSec; }

  pos(e) {
    const r = this.canvas.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  boundaryAt(px) {
    for (let i = 1; i < this.phones.length; i++) {
      if (Math.abs(this.x(this.phones[i].start) - px) <= LE.SNAP_PX) return i;
    }
    return -1;
  }

  down(e) {
    if (!this.data || e.button !== 0) return;
    this.canvas.focus();
    const p = this.pos(e);
    const b = this.boundaryAt(p.x);
    if (b > 0) { this.drag = { index: b }; return; }
    const t = this.t(p.x);
    this.selected = this.phones.findIndex((ph) => t >= ph.start && t < ph.end);
    this.draw();
    this.onChange();
  }

  move(e) {
    if (!this.drag) {
      if (this.data) this.canvas.style.cursor = this.boundaryAt(this.pos(e).x) > 0 ? 'ew-resize' : 'default';
      return;
    }
    const i = this.drag.index;
    const prev = this.phones[i - 1], cur = this.phones[i];
    const t = Math.min(cur.end - LE.MIN_DUR, Math.max(prev.start + LE.MIN_DUR, this.t(this.pos(e).x)));
    prev.end = t;
    cur.start = t;
    this.dirty = true;
    this.draw();
  }

  up() {
    if (!this.drag) return;
    this.drag = null;
    this.onChange();
  }

  key(e) {
    if (e.key === ' ') { this.playSelected(); e.preventDefault(); }
    else if (e.key === 'Delete' || e.key === 'Backspace') { this.merge(); e.preventDefault(); }
    else if (e.key === 'ArrowLeft' && this.selected > 0) { this.selected--; this.draw(); this.onChange(); e.preventDefault(); }
    else if (e.key === 'ArrowRight' && this.selected < this.phones.length - 1) { this.selected++; this.draw(); this.onChange(); e.preventDefault(); }
  }

  rename(ph) {
    if (this.selected < 0 || !ph) return;
    this.phones[this.selected].ph = ph;
    this.dirty = true;
    this.draw();
    this.onChange();
  }

  split() {
    const i = this.selected;
    if (i < 0) return;
    const p = this.phones[i];
    if (p.end - p.start < 2 * LE.MIN_DUR) return;
    const mid = (p.start + p.end) / 2;
    this.phones.splice(i + 1, 0, { ph: p.ph, start: mid, end: p.end });
    p.end = mid;
    this.dirty = true;
    this.draw();
    this.onChange();
  }

  // 선택 음소를 앞 음소(첫 음소면 뒤 음소)에 합침
  merge() {
    const i = this.selected;
    if (i < 0 || this.phones.length < 2) return;
    if (i > 0) { this.phones[i - 1].end = this.phones[i].end; this.phones.splice(i, 1); this.selected = i - 1; }
    else { this.phones[1].start = this.phones[0].start; this.phones.splice(0, 1); this.selected = 0; }
    this.dirty = true;
    this.draw();
    this.onChange();
  }

  play(start, end) {
    if (!this.audio || !this.data) return;
    this.stopAt = end;
    this.audio.currentTime = start;
    this.audio.play();
    const tick = () => {
      if (this.audio.paused) { this.playhead = -1; this.draw(); return; }
      this.playhead = this.audio.currentTime;
      this.checkStop();
      this.draw();
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  checkStop() {
    if (this.stopAt != null && this.audio.currentTime >= this.stopAt) { this.audio.pause(); this.stopAt = null; }
  }

  playSelected() {
    const p = this.phones[this.selected];
    if (p) this.play(p.start, p.end);
  }

  playAll() { if (this.data) this.play(0, this.data.seconds); }

  draw() {
    const c = this.ctx, W = this.canvas.width, H = this.canvas.height;
    c.clearRect(0, 0, W, H);
    if (!this.data) {
      c.fillStyle = '#9a9caa';
      c.font = '13px sans-serif';
      c.fillText('라벨 폴더를 고르고 불러오기를 누르세요', 20, 40);
      return;
    }
    const mid = (H + LE.LABEL_Y) / 2, amp = (H - LE.LABEL_Y) / 2 - 10;
    // 선택 구간 배경
    const sel = this.phones[this.selected];
    if (sel) { c.fillStyle = 'rgba(76,141,224,0.18)'; c.fillRect(this.x(sel.start), 0, (sel.end - sel.start) * this.pxPerSec, H); }
    // 파형
    const peaks = this.data.peaks;
    const colSec = this.data.seconds / peaks.length;
    c.fillStyle = '#3fb27f';
    peaks.forEach(([lo, hi], i) => {
      const x0 = this.x(i * colSec);
      const w = Math.max(1, colSec * this.pxPerSec);
      c.fillRect(x0, mid - hi * amp, w, Math.max(1, (hi - lo) * amp));
    });
    // 추정 음높이 (60~1000Hz 로그 눈금)
    c.strokeStyle = 'rgba(200,200,210,0.6)';
    c.beginPath();
    let pen = false;
    const lo = Math.log(60), hi = Math.log(1000);
    this.data.f0.forEach((f, i) => {
      if (f <= 0) { pen = false; return; }
      const x = this.x(i * this.data.f0_step + (this.data.f0_offset || 0));
      const y = H - 8 - (Math.log(f) - lo) / (hi - lo) * (H - LE.LABEL_Y - 16);
      if (pen) c.lineTo(x, y); else c.moveTo(x, y);
      pen = true;
    });
    c.stroke();
    // 음소 경계와 이름
    c.font = '13px "Malgun Gothic", sans-serif';
    this.phones.forEach((p, i) => {
      const x0 = this.x(p.start), x1 = this.x(p.end);
      c.fillStyle = i === this.selected ? '#4c8de0' : (p.ph === 'SP' || p.ph === 'AP' ? '#2a2d36' : '#3a3d48');
      c.fillRect(x0, 0, x1 - x0, LE.LABEL_Y);
      c.fillStyle = '#e8e8ec';
      if (x1 - x0 > 8) c.fillText(p.ph, x0 + 3, 16, x1 - x0 - 4);
      if (i > 0) { c.fillStyle = '#e0a447'; c.fillRect(x0 - 1, 0, 2, H); }
    });
    if (this.playhead >= 0) { c.fillStyle = '#e0474c'; c.fillRect(this.x(this.playhead), 0, 2, H); }
  }
}

if (typeof module !== 'undefined') module.exports = { LabelEditor };
