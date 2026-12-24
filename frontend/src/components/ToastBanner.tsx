import { useEffect } from "react";
import { useView } from "../app/store";
export function ToastBanner() {
  const {
    view: { toast },
    warn,
    retry,
  } = useView();
  const brief = /已加入购物车|已在购物车中/.test(toast);
  useEffect(() => {
    if (!brief) return;
    const timer = setTimeout(() => warn(""), 2000);
    return () => clearTimeout(timer);
  }, [toast]);
  if (brief)
    return (
      <div className="toast cart-notice" role="status">
        {toast}
      </div>
    );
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
