class PCM extends AudioWorkletProcessor {
  buffer = new Int16Array(1600);
  index = 0;
  speaking = false;
  process(inputs) {
    const samples = inputs[0]?.[0];
    if (samples)
      for (const sample of samples) {
        this.buffer[this.index++] = Math.max(
          -32768,
          Math.min(32767, Math.round(sample * 32767)),
        );
        if (this.index === 1600) {
          const rms = Math.sqrt(
            this.buffer.reduce((sum, sample) => sum + sample * sample, 0) /
              this.buffer.length,
          );
          const loud = rms > 160;
          this.port.postMessage({
            pcm: this.buffer,
            level: Math.min(1, rms / 4000),
            onset: loud && !this.speaking,
          });
          this.speaking = loud;
          this.index = 0;
        }
      }
    return true;
  }
}
registerProcessor("pcm", PCM);
