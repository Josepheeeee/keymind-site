// 宿主可能同时挂载同一版本的列表、对话与对比。播放状态只取当前音源。
let current: HTMLAudioElement | null = null;
type Motion = { versionId: string; demo: boolean; offsetMs: number };
let active: Motion | undefined;
const listeners = new Set<() => void>();

export function subscribeAudio(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function playbackFor(versionId: string) {
  return active?.versionId === versionId ? active : undefined;
}

function publish(next?: Motion) {
  if (next === active) return;
  active = next;
  listeners.forEach((listener) => listener());
}

export function takeAudio(player: HTMLAudioElement) {
  if (current === player) return;
  current?.pause();
  publish();
  current = player;
}

export function notifyAudio(
  player: HTMLAudioElement,
  id?: string,
  demo = false,
) {
  if (current === player)
    publish(
      id
        ? {
            versionId: id,
            demo,
            offsetMs: Math.round(player.currentTime * 1000),
          }
        : undefined,
    );
}

export function releaseAudio(player: HTMLAudioElement) {
  if (current === player) {
    current = null;
    publish();
  }
}

export function playKeyboard(versionId: string): boolean {
  const buttons = Array.from(
    document.querySelectorAll<HTMLButtonElement>("button[data-listen]"),
  )
    .filter(
      (button) =>
        button.dataset.listen === versionId &&
        button.getClientRects().length &&
        !button.disabled,
    )
    .reverse();
  const button =
    buttons.find((b) => b.closest("dialog[open]")) ??
    buttons.find((b) => b.closest(".float-messages, .matrix.compact")) ??
    buttons.find((b) => b.closest(".matrix.full")) ??
    buttons[0];
  if (!button) return false;
  const art = button
    .closest(".guide-product, .pair-item, article")
    ?.querySelector(".km-art");
  const rect = art?.getBoundingClientRect();
  if (rect && (rect.top < 0 || rect.bottom > innerHeight - 90))
    art?.scrollIntoView({ block: "center" });
  if (button.dataset.playing !== "true") button.click();
  return true;
}
