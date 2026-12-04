// Captures mic audio, resamples to 16 kHz mono and posts 20 ms Int16 chunks.
class PCMCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.pos = 0;
    this.out = [];
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    // linear-resample into this.out
    while (this.pos < ch.length) {
      const i = Math.floor(this.pos), f = this.pos - i;
      const a = ch[i], b = ch[Math.min(i + 1, ch.length - 1)];
      this.out.push(a + (b - a) * f);
      this.pos += this.ratio;
    }
    this.pos -= ch.length;
    while (this.out.length >= 320) {
      const chunk = this.out.splice(0, 320);
      const i16 = new Int16Array(320);
      for (let k = 0; k < 320; k++) {
        const s = Math.max(-1, Math.min(1, chunk[k]));
        i16[k] = s < 0 ? s * 0x8000 : s * 0x7fff;
      }
      this.port.postMessage(i16.buffer, [i16.buffer]);
    }
    return true;
  }
}
registerProcessor("pcm-capture", PCMCapture);
