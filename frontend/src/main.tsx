import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Root } from "./app/AppShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { startRum } from "./services/rum";
import "./styles/index.css";

if (new URLSearchParams(window.location.search).get("studio-render") === "1") {
  void import("./features/keyboard3d/studioRenderHost").then(
    ({ mountStudio }) => mountStudio(),
  );
} else {
  startRum();
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <ErrorBoundary
        fallback={(retry) => (
          <main className="panel my-6">
            <h2 role="alert">页面遇到意外错误</h2>
            <p className="my-4">本机记录已保留，可以重新打开工作台。</p>
            <button className="accent" onClick={retry}>
              重试
            </button>{" "}
            <button onClick={() => location.reload()}>刷新页面</button>
          </main>
        )}
      >
        <Root />
      </ErrorBoundary>
    </StrictMode>,
  );
}
