import { Component, StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Root } from "./app/AppShell";
import "./styles/index.css";

class AppErrorBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="panel my-6">
        <h2>页面遇到意外错误</h2>
        <p className="my-4">
          请刷新页面恢复；若反复出现，请清除本机缓存后重试。
        </p>
        <button className="accent" onClick={() => location.reload()}>
          刷新页面
        </button>
      </main>
    );
  }
}

if (new URLSearchParams(window.location.search).get("studio-render") === "1") {
  void import("./features/keyboard3d/studioRenderHost").then(
    ({ mountStudio }) => mountStudio(),
  );
} else {
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <AppErrorBoundary>
        <Root />
      </AppErrorBoundary>
    </StrictMode>,
  );
}
