// 피아노롤 아래 곡선 레인: 음높이 편차·에너지·숨소리·유성음·긴장·표현력·성별·속도 그리기
// 왼쪽 버튼 끌기: 그리기, 오른쪽 버튼 끌기: 지우기(기본값으로). 엔진 curves.py 와 같은 이름·범위.
'use strict';
/* global PR */

const CURVE_DEFS = {
  pitch: { label: '음높이 편차 (반음)', min: -2, max: 2, def: 0 },
  energy: { label: '에너지', min: -100, max: 100, def: 0 },
  breathiness: { label: '숨소리', min: -100, max: 100, def: 0 },
  voicing: { label: '유성음', min: -100, max: 100, def: 0 },
  tension: { label: '긴장', min: -100, max: 100, def: 0 },
  expr: { label: '표현력 (음높이 예측)', min: 0, max: 100, def: 100 },
  gender: { label: '성별 gender (+: 포먼트 낮게, 100 = 12반음)', min: -100, max: 100, def: 0 },
  velocity: { label: '속도 velocity (100 = 원래, +100마다 2배)', min: 0, max: 200, def: 100 },
};
const PITCH_RANGES = [1, 2, 6, 12];   // 음높이 편차 레인 표시 범위 (±반음)
const CURVE_STEP = 1 / 16;   // 그린 곡선을 저장하는 간격 (박)

class CurveLane {
  constructor(canvas, roll, onEdit) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.roll = roll;
    this.onEdit = onEdit || (() => {});
    this.name = 'pitch';
    this.pitchRange = 2;
    this.height = 140;
    this.stroke = null;
    canvas.addEventListener('mousedown', (e) => this.down(e));
    canvas.addEventListener('contextmenu', (e) => e.preventDefault());
    window.addEventListener('mousemove', (e) => this.move(e));
    window.addEventListener('mouseup', () => this.up());
  }

  get def() {
    const d = CURVE_DEFS[this.name];
    return this.name === 'pitch' ? { ...d, min: -this.pitchRange, max: this.pitchRange } : d;
  }

  setPitchRange(r) {
    if (PITCH_RANGES.includes(r)) { this.pitchRange = r; this.draw(); }
  }

  resize() {
    if (this.canvas.width !== this.roll.canvas.width) this.canvas.width = this.roll.canvas.width;
    this.canvas.height = this.height;
    this.draw();
  }

  yOf(v) { const d = this.def; return 8 + (1 - (v - d.min) / (d.max - d.min)) * (this.height - 16); }
  vOf(y) { const d = this.def; return Math.min(d.max, Math.max(d.min, d.min + (1 - (y - 8) / (this.height - 16)) * (d.max - d.min))); }
  pos(e) { const r = this.canvas.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; }
  beatOf(x) { return Math.max(0, (x - PR.KEYS) / PR.BEAT); }

  down(e) {
    if (e.button !== 0 && e.button !== 2) return;
    const p = this.pos(e);
    if (p.x < PR.KEYS) return;
    this.stroke = { erase: e.button === 2, last: { b: this.beatOf(p.x), v: this.vOf(p.y) } };
    this.apply(this.stroke.last, this.stroke.last);
  }

  move(e) {
    if (!this.stroke) return;
    const p = this.pos(e);
    const cur = { b: this.beatOf(p.x), v: this.vOf(p.y) };
    this.apply(this.stroke.last, cur);
    this.stroke.last = cur;
  }

  up() {
    if (!this.stroke) return;
    this.stroke = null;
    this.roll.changed();   // 실행취소에 기록
    this.onEdit();
  }

  // a~b 구간을 CURVE_STEP 간격 점으로 다시 씀 (지우기면 점을 뺌)
  apply(a, b) {
    const [p, q] = a.b <= b.b ? [a, b] : [b, a];
    const lo = Math.round(p.b / CURVE_STEP) * CURVE_STEP;
    const hi = Math.round(q.b / CURVE_STEP) * CURVE_STEP;
    const pts = (this.roll.curves[this.name] || []).filter(([x]) => x < lo - 1e-9 || x > hi + 1e-9);
    if (!this.stroke.erase) {
      for (let x = lo; x <= hi + 1e-9; x += CURVE_STEP) {
        const t = q.b === p.b ? 0 : (x - p.b) / (q.b - p.b);
        const v = p.v + Math.min(1, Math.max(0, t)) * (q.v - p.v);
        pts.push([+x.toFixed(6), +v.toFixed(3)]);
      }
    }
    pts.sort((m, n) => m[0] - n[0]);
    if (pts.length) this.roll.curves[this.name] = pts; else delete this.roll.curves[this.name];
    this.draw();
    if (this.name === 'pitch') this.roll.draw();
  }

  clear() {
    delete this.roll.curves[this.name];
    this.roll.changed();
    this.draw();
    this.onEdit();
  }

  draw() {
    const c = this.ctx, W = this.canvas.width, H = this.canvas.height, d = this.def;
    c.clearRect(0, 0, W, H);
    c.fillStyle = '#121318';
    c.fillRect(0, 0, W, H);
    for (let b = 0; b * PR.BEAT + PR.KEYS < W; b++) {
      c.fillStyle = b % 4 === 0 ? '#3a3d48' : '#22242b';
      c.fillRect(PR.KEYS + b * PR.BEAT, 0, 1, H);
    }
    c.fillStyle = 'rgba(224,71,76,0.25)';
    for (const n of this.roll.notes) c.fillRect(PR.KEYS + n.start * PR.BEAT, H - 6, Math.max(2, n.length * PR.BEAT - 2), 4);
    c.fillStyle = '#4a4d58';
    c.fillRect(PR.KEYS, this.yOf(d.def), W, 1);
    c.fillStyle = '#9a9caa';
    c.font = '10px sans-serif';
    c.fillText(String(d.max), 4, 14);
    c.fillText(String(d.def), 4, this.yOf(d.def) + 4);
    c.fillText(String(d.min), 4, H - 8);
    const pts = this.roll.curves[this.name] || [];
    c.strokeStyle = '#4c8de0';
    c.lineWidth = 2;
    c.beginPath();
    pts.forEach(([b, v], i) => {
      const x = PR.KEYS + b * PR.BEAT, y = this.yOf(Math.max(d.min, Math.min(d.max, v)));
      if (i === 0 || b - pts[i - 1][0] > 0.25) c.moveTo(x, y); else c.lineTo(x, y);
    });
    c.stroke();
    c.lineWidth = 1;
  }
}

if (typeof module !== 'undefined') module.exports = { CurveLane, CURVE_DEFS, PITCH_RANGES };
