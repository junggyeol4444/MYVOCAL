// 마이크 입력을 128샘플 묶음으로 메인 스레드에 넘기는 오디오 워클릿 (recorder.js 가 불러 씀)
class MyvocalRecorderProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch && ch.length) this.port.postMessage(ch.slice(0));
    return true;
  }
}
registerProcessor('myvocal-recorder', MyvocalRecorderProcessor);
