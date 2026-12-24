import { useView } from "../app/store";
export function ToastBanner() {
  const {
    view: { toast },
    warn,
    retry,
  } = useView();
  return toast ? (
    <div className="toast" role="status">
      {toast}
      <button
        onClick={() => {
          warn("");
          if (toast.includes("重试")) retry();
        }}
      >
        {toast.includes("重试") ? "关闭并刷新" : "知道了"}
      </button>
    </div>
  ) : null;
}
