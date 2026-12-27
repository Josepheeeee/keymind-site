import type { AudioClip, Item } from "../catalog/types";

// 同版归属由服务端核验。V3 不读兼容字段 recording，也不接受站外音源。
export function playableClips(item: Item): AudioClip[] {
  if (item.simulated !== false || !Array.isArray(item.audioClips)) return [];
  return item.audioClips.filter((clip) => {
    if (!clip?.url || !URL.canParse(clip.url, location.href)) return false;
    const url = new URL(clip.url, location.href);
    return (
      url.origin === location.origin &&
      !url.search &&
      !url.hash &&
      !url.username &&
      !url.password &&
      /^\/api\/v1\/media\/v3\/(clips|audio)\/[a-f0-9]{64}\.(wav|mp3|ogg|m4a|flac)$/.test(
        url.pathname,
      ) &&
      url.pathname.endsWith("/" + clip.id)
    );
  });
}

// 宿主可能同时挂载同一版本的列表、对话与对比。播放状态只取当前音源。
let current: HTMLAudioElement | null = null;
type Motion = {
  versionId: string;
  demo: boolean;
  offsetMs: number;
  scope?: PlaybackScope;
};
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

export function stopCurrentAudio() {
  const player = current;
  current = null;
  player?.pause();
  publish();
}

// 单键可相互叠加。整段开始时同时撤销解码中的请求和仍在发声的短切片。
const interruptions = new Set<() => void>();
export function onContinuousPlay(cancel: () => void) {
  interruptions.add(cancel);
  return () => {
    interruptions.delete(cancel);
  };
}

export function takeAudio(player: HTMLAudioElement) {
  interruptions.forEach((cancel) => cancel());
  if (current === player) return;
  current?.pause();
  publish();
  current = player;
}

export function notifyAudio(
  player: HTMLAudioElement,
  id?: string,
  demo = false,
  scope?: PlaybackScope,
) {
  if (current === player)
    publish(
      id
        ? {
            versionId: id,
            demo,
            offsetMs: Math.round(player.currentTime * 1000),
            ...(scope && { scope }),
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

const priority = { card: 0, compare: 1, reply: 2, dialog: 3, listen: 4 };
export type PlaybackScope = keyof typeof priority;
type PlaybackHandle = {
  versionId: string;
  scope: PlaybackScope;
  isPlaying: () => boolean;
  play: () => void;
  scrollIntoView?: () => void;
};
const handles = new Set<PlaybackHandle>();

export function registerPlayback(handle: PlaybackHandle) {
  handles.add(handle);
  return () => {
    handles.delete(handle);
  };
}

export function togglePlayback(versionId: string, scope: PlaybackScope) {
  for (const handle of handles) {
    if (handle.versionId === versionId && handle.scope === scope) {
      if (handle.isPlaying()) stopCurrentAudio();
      else handle.play();
      return;
    }
  }
}

export function playKeyboard(versionId: string): boolean {
  let target: PlaybackHandle | undefined;
  // Set 按注册顺序遍历，同一作用域保留最后注册的实例。
  for (const handle of handles) {
    if (handle.versionId !== versionId) continue;
    if (!target || priority[handle.scope] >= priority[target.scope])
      target = handle;
  }
  if (!target) return false;
  if (target.scope !== "listen") target.scrollIntoView?.();
  if (!target.isPlaying()) target.play();
  return true;
}
