export function wavSampleRate(bytes: ArrayBuffer): number {
  const fallback = 44100;
  const tag = (offset: number) =>
    String.fromCharCode(...new Uint8Array(bytes, offset, 4));
  if (bytes.byteLength < 12 || tag(0) !== "RIFF" || tag(8) !== "WAVE")
    return fallback;

  const view = new DataView(bytes);
  const end = Math.min(bytes.byteLength, 8 + view.getUint32(4, true));
  let offset = 12;
  while (offset + 8 <= end) {
    const size = view.getUint32(offset + 4, true);
    const data = offset + 8;
    if (data + size > end) break;
    if (tag(offset) === "fmt ") {
      if (size < 16) break;
      const rate = view.getUint32(data + 4, true);
      return rate >= 8000 && rate <= 192000 ? rate : fallback;
    }
    // RIFF 的块长度不含奇数字节块末尾的填充。
    offset = data + size + (size % 2);
  }
  return fallback;
}
