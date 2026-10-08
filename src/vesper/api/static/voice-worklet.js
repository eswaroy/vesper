"use strict";
// vesper ui's microphone, in the browser's audio thread (2026-10-04): the samples become 80 ms
// blocks of 16 kHz mono 16-bit, handed to the page's own script, which posts them to vesper on
// 127.0.0.1 and nowhere else (voice.js). Nothing here keeps, plays or sends anything itself.

const RATE = 16000;
const BLOCK = 1280; // 80 ms at 16 kHz: core/voice.FRAME_SAMPLES

class VesperCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / RATE; // 1 when the page's AudioContext already runs at 16 kHz
    this.block = new Int16Array(BLOCK);
    this.filled = 0;
    this.sum = 0;
    this.count = 0;
    this.position = 0;
  }

  push(value) {
    const s = Math.max(-1, Math.min(1, value));
    this.block[this.filled++] = s < 0 ? s * 0x8000 : s * 0x7fff;
    if (this.filled === BLOCK) {
      this.port.postMessage(this.block.buffer, [this.block.buffer]);
      this.block = new Int16Array(BLOCK);
      this.filled = 0;
    }
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    if (this.step === 1) {
      for (let i = 0; i < input.length; i += 1) this.push(input[i]);
      return true;
    }
    // Another rate: average the samples that fall into each 16 kHz step (a simple low-pass).
    for (let i = 0; i < input.length; i += 1) {
      this.sum += input[i];
      this.count += 1;
      this.position += 1;
      if (this.position >= this.step) {
        this.position -= this.step;
        this.push(this.sum / this.count);
        this.sum = 0;
        this.count = 0;
      }
    }
    return true;
  }
}

registerProcessor("vesper-capture", VesperCapture);
