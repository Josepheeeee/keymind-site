import { useEffect } from "react";
import { useView } from "../app/store";

export function ToastBanner() {
  const {
    view: { toast },
    warn,
    retry,
  } = useView();
  const brief = toast?.kind === "cart";
  const retryable = toast?.kind === "retry";

  useEffect(() => {
    if (!brief) return;
    const timer = setTimeout(() => warn(""), 2000);
    return () => clearTimeout(timer);
  }, [brief, toast, warn]);

  if (!toast) return null;
  if (brief)
    return (
      <div className="toast cart-notice" role="status">
        {toast.text}
      </div>
    );
  return (
    <div className="toast" role="status">
      {toast.text}
      <button
        onClick={() => {
          warn("");
          if (retryable) retry();
        }}
      >
        {retryable ? "关闭并刷新" : "知道了"}
      </button>
    </div>
  );
}
