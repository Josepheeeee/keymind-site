import {
  type RefObject,
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type {
  Keyboard3DCanvasProps,
  Keyboard3DHandle,
} from "../keyboard3d/Keyboard3DCanvas";
import {
  Keyboard3DCanvas,
  KeyboardPlaceholder,
  mediaImage,
} from "../catalog/ProductArt";
import type { Item } from "../catalog/types";
import { playbackFor, subscribeAudio } from "./playback";
import { PlayButton } from "./SoundPlayer";
import { keyIdForCode } from "../keyboard3d/keyCodes";
import { useKeystrokes } from "./keystrokeAudio";

type View = "interactive" | "studio" | "photo";

function usePhysicalKeystrokes(
  enabled: boolean,
  gallery: RefObject<HTMLElement | null>,
  press: (id: string) => void,
) {
  const onPhysicalKey = useEffectEvent((event: KeyboardEvent) => {
    if (
      event.repeat ||
      event.isComposing ||
      event.ctrlKey ||
      event.altKey ||
      event.metaKey ||
      event.defaultPrevented
    )
      return;
    const el = document.activeElement;
    if (
      el instanceof HTMLElement &&
      (el.matches("input,textarea,select") || el.isContentEditable)
    )
      return;
    // 画布点按后焦点可能回到 body，按画廊所属弹窗判断是否在最上层。
    const openDialogs = document.querySelectorAll("dialog[open]");
    const topDialog = openDialogs[openDialogs.length - 1];
    if (topDialog && gallery.current?.closest("dialog[open]") !== topDialog)
      return;
    const id = keyIdForCode(event.code);
    if (!id) return;
    if (event.code !== "Escape" && event.code !== "Tab") event.preventDefault();
    press(id);
  });
  useEffect(() => {
    if (!enabled) return;
    const down = (event: KeyboardEvent) => onPhysicalKey(event);
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  }, [enabled]);
}

// 随交互页签一起卸载，切回时即使模型已缓存也先等新画布的首帧。
function InteractiveCanvas(props: Omit<Keyboard3DCanvasProps, "onReady">) {
  const [ready3d, setReady3d] = useState(false);
  return (
    <>
      <Keyboard3DCanvas {...props} onReady={() => setReady3d(true)} />
      {!ready3d && (
        <small className="v3-model-loading" role="status">
          正在加载键盘模型…
        </small>
      )}
    </>
  );
}

type GalleryProps = {
  item: Item;
  compact?: boolean;
};

export function DetailGallery(props: GalleryProps) {
  return <VersionGallery key={props.item.versionId} {...props} />;
}

function VersionGallery({ item, compact = false }: GalleryProps) {
  const scope = compact ? "listen" : "dialog";
  const canvas = useRef<Keyboard3DHandle>(null);
  const gallery = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>("interactive");
  const [failed3d, setFailed3d] = useState(false);
  const [failedPhoto, setFailedPhoto] = useState(false);
  const [failedStudio, setFailedStudio] = useState(false);
  const studio = !failedStudio && mediaImage(item.studioRenderUrl);
  // 早期版本卡只提供 photo。当前卡的 photo 也可能就是影棚图，失败后不能重复请求。
  const photo =
    !failedPhoto &&
    (mediaImage(item.realPhotoUrl) ||
      (item.photo !== item.studioRenderUrl && mediaImage(item.photo)));
  const photoLabel =
    item.photoLevel === "color_match" ? "同配色官图" : "同型号参考图";
  const motion = useSyncExternalStore(subscribeAudio, () =>
    playbackFor(item.versionId),
  );
  const interactive = view === "interactive";
  const enabled = interactive && !failed3d;
  const { status, playKey } = useKeystrokes(item, enabled);
  usePhysicalKeystrokes(enabled, gallery, (id) => {
    canvas.current?.pressKey(id);
    playKey(id);
  });
  const image = interactive
    ? studio || photo
    : view === "photo"
      ? photo
      : studio;
  const choices: [View, string][] = [["interactive", "3D 交互模型"]];
  if (studio) choices.push(["studio", "正俯拍静图"]);
  if (photo) choices.push(["photo", "官方实拍原图"]);
  return (
    <div className="v3-gallery" ref={gallery} data-view={view}>
      <div className="v3-stage">
        <div className="v3-still" aria-hidden={enabled}>
          {image ? (
            <img
              key={image}
              src={image}
              alt={
                item.name + " " + (image === studio ? "正俯拍静图" : photoLabel)
              }
              onError={() => {
                if (image === studio) setFailedStudio(true);
                else setFailedPhoto(true);
                setView("interactive");
              }}
            />
          ) : (
            <KeyboardPlaceholder item={item} />
          )}
        </div>
        {enabled && (
          <InteractiveCanvas
            ref={canvas}
            appearance={item.appearance3d}
            mode="interactive"
            active={motion?.scope === scope}
            onKeyPress={playKey}
            offsetMs={motion?.offsetMs}
            label={item.name + " 3D 交互模型"}
            onError={() => {
              setFailed3d(true);
              if (studio) setView("studio");
              else if (photo) setView("photo");
            }}
          />
        )}
        {interactive && <PlayButton item={item} scope={scope} />}
      </div>
      {!compact && (
        <div className="v3-gallery-tabs" role="group" aria-label="键盘视图">
          {choices.map(([key, title]) => (
            <button
              type="button"
              key={key}
              disabled={key === "interactive" && failed3d}
              aria-pressed={view === key}
              onClick={() => setView(key)}
            >
              {title}
            </button>
          ))}
        </div>
      )}
      {enabled && (
        <div className="v3-camera">
          <small role="status" data-audit={status}>
            {status === "missing_recording"
              ? "外观示意 · 拖动旋转，暂无同版实录"
              : status === "loading"
                ? "拖动旋转 · 正在读取同版实录…"
                : status === "failed"
                  ? "拖动旋转 · 单键实录暂不可用"
                  : "拖动旋转 · 点按或敲实体键盘试音" +
                    (status === "ok_both" ? "（已分大小键）" : "")}
            {(status === "missing_big_key" ||
              status === "no_onset_detected") && (
              <span className="v3-review-tag">
                {status === "missing_big_key"
                  ? "大键音待复核"
                  : "单键切片待复核"}
              </span>
            )}
          </small>
          {!compact && (
            <>
              <button
                type="button"
                aria-label="缩小"
                onClick={() => canvas.current?.zoomBy(1 / 1.2)}
              >
                −
              </button>
              <button
                type="button"
                aria-label="放大"
                onClick={() => canvas.current?.zoomBy(1.2)}
              >
                ＋
              </button>
              <button type="button" onClick={() => canvas.current?.resetView()}>
                复位视角
              </button>
            </>
          )}
        </div>
      )}
      {view === "photo" && (
        <small className="v3-photo-label">{photoLabel}</small>
      )}
      {view === "studio" && <small>外观示意 · 正俯拍</small>}
      {failed3d && (
        <div className="v3-camera">
          <small role="status">3D 交互暂不可用</small>
          <button
            type="button"
            onClick={() => {
              setFailed3d(false);
              setView("interactive");
            }}
          >
            重试 3D
          </button>
        </div>
      )}
      {(failedPhoto || failedStudio) && (
        <small role="status">图片暂不可用</small>
      )}
    </div>
  );
}
