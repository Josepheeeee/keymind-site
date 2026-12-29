type Metric = {
  name: "LCP" | "INP" | "CLS" | "longtask";
  startTime: number;
  value: number;
};

type Sample = Pick<PerformanceEntry, "entryType" | "startTime" | "duration"> & {
  interactionId?: number;
  hadRecentInput?: boolean;
  value?: number;
};

// 仅保留数字，不持有 PerformanceEntry（可能引用 DOM、表单或图片 URL）。
export function createRum(capacity = 128) {
  const ring: Metric[] = [];
  const interactions = new Map<number, number>();
  const recentIds = new Set<number>();
  let index = 0,
    count = 0,
    longTasks = 0;
  let lcp: number | null = null,
    inp: number | null = null;
  let cls = 0,
    windowScore = 0,
    first = 0,
    last = 0;

  function record(entry: Sample, interactionCount = 0) {
    const { entryType, startTime, duration, interactionId } = entry;
    let metric: Metric;
    switch (entryType) {
      case "largest-contentful-paint":
        lcp = startTime;
        metric = { name: "LCP", startTime, value: lcp };
        break;
      case "layout-shift":
        if (entry.hadRecentInput || !entry.value) return;
        // 一组连续位移最多五秒，两次间隔达到一秒即开启新组。
        if (
          !windowScore ||
          startTime - last >= 1000 ||
          startTime - first >= 5000
        ) {
          first = startTime;
          windowScore = 0;
        }
        last = startTime;
        windowScore += entry.value;
        cls = Math.max(cls, windowScore);
        metric = { name: "CLS", startTime, value: cls };
        break;
      case "event": {
        if (
          !interactionId ||
          duration <= (interactions.get(interactionId) ?? 0)
        )
          return;
        // 同次交互取最慢事件。用最慢的十次交互估算 P98，避免长期浏览时无界增长。
        if (!recentIds.has(interactionId)) {
          count++;
          recentIds.add(interactionId);
          if (recentIds.size > 128)
            recentIds.delete(recentIds.values().next().value!);
        }
        interactions.set(interactionId, duration);
        const slowest = [...interactions].sort((a, b) => b[1] - a[1]);
        if (slowest.length > 10) interactions.delete(slowest.pop()![0]);
        const skip = Math.floor((interactionCount || count) / 50);
        inp = slowest[Math.min(skip, slowest.length - 1)][1];
        metric = { name: "INP", startTime, value: inp };
        break;
      }
      case "longtask":
        if (duration <= 50) return;
        longTasks++;
        metric = { name: "longtask", startTime, value: duration };
        break;
      default:
        return;
    }
    ring[index] = metric;
    index = (index + 1) % capacity;
  }

  function getSnapshot() {
    const entries = [...ring.slice(index), ...ring.slice(0, index)];
    return {
      lcp,
      inp,
      cls,
      longTasks,
      entries: entries.map((entry) => ({ ...entry })),
    };
  }
  return { record, getSnapshot };
}

declare global {
  interface Window {
    __KEYMIND_RUM__?: Pick<ReturnType<typeof createRum>, "getSnapshot">;
  }
}

export function startRum() {
  if (typeof window === "undefined" || window.__KEYMIND_RUM__) return;
  const { record, getSnapshot } = createRum();
  window.__KEYMIND_RUM__ = { getSnapshot };
  if (typeof PerformanceObserver === "undefined") return;
  for (const type of [
    "largest-contentful-paint",
    "event",
    "layout-shift",
    "longtask",
  ]) {
    if (!PerformanceObserver.supportedEntryTypes?.includes(type)) continue;
    try {
      const observer = new PerformanceObserver((list) => {
        const { interactionCount } = performance as Performance & {
          interactionCount?: number;
        };
        for (const entry of list.getEntries()) record(entry, interactionCount);
      });
      observer.observe({
        type,
        buffered: true,
        ...(type === "event" && { durationThreshold: 16 }),
      });
    } catch {
      // 部分浏览器只实现了部分参数，单项指标不可用不应影响页面。
    }
  }
}
