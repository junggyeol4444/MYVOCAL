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
    // ScriptProcessorNode: 오래된 방식이지만 별도 워클릿 파일 없이 동작
    this.node = this.ctx.createScriptProcessor(4096, 1, 1);
    this.chunks = [];
    this.node.onaudioprocess = (e) => {
      const data = new Float32Array(e.inputBuffer.getChannelData(0));
      this.chunks.push(data);
      let peak = 0;
      for (let i = 0; i < data.length; i++) peak = Math.max(peak, Math.abs(data[i]));
      this.onLevel(peak, this.seconds());
    };
    this.source.connect(this.node);
    this.node.connect(this.ctx.destination);
  }

  seconds() {
    if (!this.ctx) return 0;
    return this.chunks.reduce((n, c) => n + c.length, 0) / this.ctx.sampleRate;
  }

  async stop() {
    const rate = this.ctx.sampleRate;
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
