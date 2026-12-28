type NetworkInfo = { saveData?: boolean; effectiveType?: string };
type PreloadOptions = {
  loadCanvas?: () => Promise<unknown>;
  prefetch?: (signal: AbortSignal) => Promise<void>;
};

function skipPreload() {
  const query = new URLSearchParams(window.location.search);
  const { connection } = window.navigator as Navigator & {
    connection?: NetworkInfo;
  };
  return (
    query.get("studio") === "1" ||
    query.get("studio-render") === "1" ||
    connection?.saveData ||
    connection?.effectiveType === "slow-2g" ||
    connection?.effectiveType === "2g"
  );
}

async function prefetchModels(signal: AbortSignal) {
  const { prefetchCommonKeyboardAssets } = await import("./assets");
  if (!signal.aborted) await prefetchCommonKeyboardAssets(signal);
}

// 每个页面只成功预热一次。独立标识让旧 effect 的清理和异步回调不能覆盖新任务。
let current: AbortController | "complete" | undefined;
const quietMs = 1500;

export function scheduleKeyboard3DPreload({
  loadCanvas = () => import("./Keyboard3DCanvas"),
  prefetch = prefetchModels,
}: PreloadOptions = {}) {
  if (current || typeof window === "undefined" || skipPreload())
    return () => {};
  const job = new AbortController();
  current = job;
  let idle: number | undefined;
  async function run() {
    try {
      if (current !== job || skipPreload()) return;
      await loadCanvas();
      if (current !== job || skipPreload()) return;
      await prefetch(job.signal);
      if (current === job) current = "complete";
    } catch {
      // 预热失败不影响目录和按需加载，下一次进入键盘目录可重试。
    } finally {
      if (current === job) current = undefined;
    }
  }

  // 先让目录图片和连续筛选完成，缺少 idle API 的浏览器靠定时器兜底。
  const timer = window.setTimeout(() => {
    if (window.requestIdleCallback)
      idle = window.requestIdleCallback(run, { timeout: quietMs });
    else void run();
  }, quietMs);
  return () => {
    if (current !== job) return;
    current = undefined;
    job.abort();
    window.clearTimeout(timer);
    if (idle !== undefined) window.cancelIdleCallback(idle);
  };
}
