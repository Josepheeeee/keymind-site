import { useEffect, useRef, useSyncExternalStore, type ReactNode } from "react";
import { useTask, useView } from "../app/store";
import { ToastBanner } from "./ToastBanner";

let openDrawers = 0;
const drawerListeners = new Set<() => void>();
function notifyDrawers() {
  drawerListeners.forEach((listener) => listener());
}
export function useDrawerOpen() {
  return useSyncExternalStore(
    (listener) => {
      drawerListeners.add(listener);
      return () => drawerListeners.delete(listener);
    },
    () => openDrawers > 0,
  );
}

export function Overlay({
  title,
  close,
  drawer,
  children,
}: {
  title: string;
  close: () => void;
  drawer?: boolean;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    element.showModal();
    if (drawer) {
      openDrawers++;
      notifyDrawers();
    }
    return () => {
      element.close();
      if (drawer) {
        openDrawers = Math.max(0, openDrawers - 1);
        notifyDrawers();
      }
    };
  }, [drawer]);
  return (
    <dialog
      ref={dialog}
      aria-label={title}
      className={drawer ? "drawer" : "modal"}
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <div className="inside">{children}</div>
      {drawer && <ToastBanner />}
    </dialog>
  );
}
export function ConfirmDialog() {
  const {
    view: { dialog },
    display,
  } = useView();
  const { task } = useTask();
  if (!dialog) return null;
  const close = () => display({ dialog: undefined });
  return (
    <Overlay title={dialog.title} close={close}>
      <h3>{dialog.title}</h3>
      {dialog.danger ? (
        <p className="danger my-4">
          {dialog.description ??
            "本机任务、对话、手选记录与购物车将被清除，删除后不可恢复。"}
        </p>
      ) : (
        <div className="bar my-4 font-mono">
          <p>
            当前手选
            <br />
            {task.picks.join(" / ") || "空"}
          </p>
          {dialog.ids && (
            <p>
              即将写入
              <br />
              {dialog.ids.join(" / ")}
            </p>
          )}
        </div>
      )}
      <div className="actions justify-end">
        <button onClick={close}>取消</button>
        <button
          className={dialog.danger ? "danger" : "accent"}
          onClick={() => {
            close();
            dialog.accept();
          }}
        >
          {dialog.danger ? "确认删除" : "确认"}
        </button>
      </div>
    </Overlay>
  );
}
