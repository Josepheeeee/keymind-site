// 每个通道只通知自己的订阅者。快照只在值变化时替换，读取时不创建新对象。
export function channel<T>(initial: T) {
  let value = initial;
  const listeners = new Set<() => void>();
  const getSnapshot = () => value;
  function set(next: T) {
    if (Object.is(next, value)) return;
    value = next;
    for (const listener of listeners) listener();
  }
  function subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }
  return { getSnapshot, subscribe, set, reset: () => set(initial) };
}

export function createTransientStore() {
  const meter = channel({ level: 0, onset: false });
  const subtitle = channel({ final: "", partial: "" });
  return {
    meter,
    subtitle,
    cursor: channel(0),
    reply: channel(""),
    drag: channel(false),
    level(level: number, onset: boolean) {
      const last = meter.getSnapshot();
      if (level !== last.level || onset !== last.onset)
        meter.set({ level, onset });
    },
    transcribe(segments: Map<number, string>, pending?: number) {
      const final = Array.from(segments)
        .filter(([segment]) => segment !== pending)
        .map(([, text]) => text)
        .join("，");
      const partial = pending == null ? "" : segments.get(pending) || "";
      const last = subtitle.getSnapshot();
      if (final !== last.final || partial !== last.partial)
        subtitle.set({ final, partial });
    },
    resetVoice() {
      meter.reset();
      subtitle.reset();
    },
  };
}

export const transientStore = createTransientStore();
