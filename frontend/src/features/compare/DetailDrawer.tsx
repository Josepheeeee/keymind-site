import { useTask, useView } from "../../app/store";
import { PickButton } from "../catalog/ProductCard";
import { CompareMatrix } from "./CompareMatrix";
import { Overlay } from "../../components/ConfirmDialog";
export function DetailDrawer() {
  const { temporary } = useTask();
  const {
    view: { detail },
    display,
  } = useView();
  if (!detail) return null;
  const close = () => display({ detail: undefined });
  return (
    <Overlay title="版本详情" drawer close={close}>
      <div className="bar">
        <h3>版本详情</h3>
        <button onClick={close}>关闭详情 ×</button>
      </div>
      <CompareMatrix result={{ items: [detail] }} variant="single" />
      <div className="actions mt-4">
        <PickButton item={detail} />
        <button
          disabled={temporary}
          onClick={() =>
            display({
              feedback: {
                versionId: detail.versionId,
                kind: detail.recording ? "correction" : "missing",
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
