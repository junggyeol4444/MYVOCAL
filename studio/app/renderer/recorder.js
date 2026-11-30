// 마이크 녹음 -> 16비트 모노 WAV (외부 변환기 없이 브라우저 기능만 사용)
'use strict';

class VoiceRecorder {
  constructor(onLevel) {
    this.onLevel = onLevel || (() => {});
    this.chunks = [];
    this.ctx = null;
    this.stream = null;
    this.node = null;
    this.source = null;
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
    });
    this.ctx = new AudioContext();
    this.source = this.ctx.createMediaStreamSource(this.stream);
    // 오디오 워클릿(recorder-worklet.js)이 128샘플씩 넘겨 줌. 화면 표시는 약 4096샘플마다
    await this.ctx.audioWorklet.addModule('recorder-worklet.js');
    this.node = new AudioWorkletNode(this.ctx, 'myvocal-recorder', { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
    this.chunks = [];
    let peak = 0, pending = 0;
    this.node.port.onmessage = (e) => {
      const data = e.data;
      this.chunks.push(data);
      for (let i = 0; i < data.length; i++) peak = Math.max(peak, Math.abs(data[i]));
      pending += data.length;
      if (pending >= 4096) {
        this.onLevel(peak, this.seconds());
        peak = 0;
        pending = 0;
      }
    };
    this.source.connect(this.node);
    this.node.connect(this.ctx.destination);   // 출력은 무음 (그래프에 연결돼 있어야 처리됨)
  }

  seconds() {
    if (!this.ctx) return 0;
    return this.chunks.reduce((n, c) => n + c.length, 0) / this.ctx.sampleRate;
  }

  async stop() {
    const rate = this.ctx.sampleRate;
    this.node.port.onmessage = null;
    this.node.disconnect();
    this.source.disconnect();
    this.stream.getTracks().forEach((t) => t.stop());
    await this.ctx.close();
    const wav = VoiceRecorder.encodeWav(this.chunks, rate);
    this.chunks = [];
    return wav;
  }

  static encodeWav(chunks, rate) {
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const buf = new ArrayBuffer(44 + total * 2);
    const v = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    str(0, 'RIFF'); v.setUint32(4, 36 + total * 2, true); str(8, 'WAVE');
    str(12, 'fmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    str(36, 'data'); v.setUint32(40, total * 2, true);
    let o = 44;
    for (const c of chunks) {
      for (let i = 0; i < c.length; i++) {
        const s = Math.max(-1, Math.min(1, c[i]));
        v.setInt16(o, s < 0 ? s * 0x8000 : s * 0x7fff, true);
        o += 2;
      }
    }
    return new Uint8Array(buf);
  }
}

function bytesToBase64(bytes) {
  let s = '';
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) s += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
  return btoa(s);
}

if (typeof module !== 'undefined') module.exports = { VoiceRecorder, bytesToBase64 };
