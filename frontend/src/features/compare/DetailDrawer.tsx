import { useView } from "../../app/store";
import { PickButton } from "../catalog/ProductCard";
import { CompareMatrix } from "./CompareMatrix";
import { Overlay } from "../../components/ConfirmDialog";
import { playableClips } from "./playback";
export function DetailDrawer() {
  const {
    view: { detail },
    display,
  } = useView();
  if (!detail) return null;
  const close = () => display({ detail: undefined });
  const recorded =
    detail.simulated === false
      ? playableClips(detail).length > 0
      : !!detail.recording;
  return (
    <Overlay title="版本详情" drawer close={close}>
      <div className={detail.coreSpecs ? "bar v3-detail-header" : "bar"}>
        <h3>版本详情</h3>
        {detail.coreSpecs && <PickButton item={detail} />}
        <button onClick={close}>关闭详情 ×</button>
      </div>
      <CompareMatrix result={{ items: [detail] }} variant="single" />
      <div className="actions mt-4">
        {!detail.coreSpecs && <PickButton item={detail} />}
        <button
          onClick={() =>
            display({
              feedback: {
                versionId: detail.versionId,
                kind: recorded ? "correction" : "missing",
              },
            })
          }
        >
          反馈资料
        </button>
      </div>
    </Overlay>
  );
}
