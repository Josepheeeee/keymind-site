import { Suspense, useRef, useState, useSyncExternalStore } from "react";
import type { Keyboard3DHandle } from "../keyboard3d/Keyboard3DCanvas";
import {
  Keyboard3DCanvas,
  KeyboardPlaceholder,
  mediaImage,
} from "../catalog/ProductArt";
import type { Item } from "../catalog/types";
import { playbackFor, subscribeAudio } from "./playback";

type View = "interactive" | "studio" | "photo";

export function DetailGallery({ item }: { item: Item }) {
  const canvas = useRef<Keyboard3DHandle>(null);
  const [view, setView] = useState<View>("interactive");
  const [failed3d, setFailed3d] = useState(false);
  const [failedPhoto, setFailedPhoto] = useState(false);
  const [failedStudio, setFailedStudio] = useState(false);
  const studio = !failedStudio && mediaImage(item.studioRenderUrl);
  const photo = !failedPhoto && mediaImage(item.realPhotoUrl);
  const photoLabel =
    item.photoLevel === "color_match" ? "同配色官图" : "同型号参考图";
  const motion = useSyncExternalStore(subscribeAudio, () =>
    playbackFor(item.versionId),
  );
  const interactive = view === "interactive";
  const image =
    view === "photo" ? photo : view === "studio" ? studio : undefined;
  const choices: [View, string][] = [["interactive", "3D 交互模型"]];
  if (studio) choices.push(["studio", "正俯拍静图"]);
  if (photo) choices.push(["photo", "官方实拍原图"]);
  return (
    <div className="v3-gallery" data-view={view}>
      <div className="v3-stage">
        {image ? (
          <img
            src={image}
            alt={
              item.name + " " + (view === "photo" ? photoLabel : "正俯拍静图")
            }
            onError={() => {
              if (view === "photo") setFailedPhoto(true);
              else setFailedStudio(true);
              setView("interactive");
            }}
          />
        ) : failed3d ? (
          <KeyboardPlaceholder item={item} />
        ) : (
          <Suspense fallback={<span role="status">正在加载键盘模型…</span>}>
            <Keyboard3DCanvas
              ref={canvas}
              appearance={item.appearance3d}
              mode="interactive"
              active={!!motion}
              offsetMs={motion?.offsetMs}
              label={item.name + " 3D 交互模型"}
              onError={() => {
                setFailed3d(true);
                if (studio) setView("studio");
                else if (photo) setView("photo");
              }}
            />
          </Suspense>
        )}
      </div>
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
      {interactive && !failed3d && (
        <div className="v3-camera">
          <small>外观示意 · 拖动旋转，点按试敲</small>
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
        </div>
      )}
      {view === "photo" && (
        <small className="v3-photo-label">{photoLabel}</small>
      )}
      {view === "studio" && <small>外观示意 · 正俯拍</small>}
      {failed3d && <small role="status">3D 交互暂不可用</small>}
      {(failedPhoto || failedStudio) && (
        <small role="status">图片暂不可用</small>
      )}
    </div>
  );
}
