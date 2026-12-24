import { AppContext, useTask, useView } from "./store";
import { cats, type Category } from "../features/catalog/types";
import { FilterRail } from "../features/catalog/FilterRail";
import { CatalogGrid } from "../features/catalog/CatalogGrid";
import { CompareDock } from "../features/compare/CompareDock";
import { DetailDrawer } from "../features/compare/DetailDrawer";
import { AgentDrawer } from "../features/agent/AgentDrawer";
import { VoiceHud } from "../features/voice/VoiceHud";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { FeedbackModal } from "../components/FeedbackModal";
import { ToastBanner } from "../components/ToastBanner";

function Header() {
  const {
    task,
    features,
    temporary,
    update,
    switchCategory,
    switchMode,
    removeHistory,
  } = useTask();

  return (
    <header className="topbar">
      <div className="logo">
        <b>⌘</b>
        <span title={features.catalogRevision}>
          KeyMind{" "}
          <small>
            {features.simulatedCatalog === false
              ? "正式库"
              : features.simulatedCatalog
                ? "模拟"
                : "待核"}
          </small>
        </span>
        <span className="logo-tag">ACOUSTIC LAB</span>
      </div>
      <nav aria-label="商品品类">
        {Object.entries(cats).map(([category, title]) => (
          <button
            key={category}
            aria-pressed={category === task.category}
            onClick={() => switchCategory(category as Category)}
          >
            {title}
          </button>
        ))}
      </nav>
      <div className="topbar-utils">
        <button className="header-util" onClick={switchMode}>
          {temporary ? "退出临时模式" : "临时模式"}
        </button>
        {!temporary && (
          <details>
            <summary>本机记录</summary>
            <div className="panel grid gap-3">
              <small>默认保留 90 天</small>
              <label className="flex items-center">
                <input
                  type="checkbox"
                  checked={task.keep}
                  onChange={() => update({ keep: !task.keep })}
                />
                长期保留
              </label>
              <button
                onClick={(event) => {
                  event.currentTarget.closest("details")!.open = false;
                  removeHistory();
                }}
              >
                删除记录
              </button>
            </div>
          </details>
        )}
      </div>
    </header>
  );
}

function AppShell() {
  const { temporary, features } = useTask();
  const { view } = useView();
  return (
    <>
      <Header />
      {features.voiceMode === "cloud" && (
        <p className="temp-banner text-center">
          语音将发送至百炼云端 · {features.voiceModel}
          {features.voiceLog && !temporary && " · 本机记录已开启"}
        </p>
      )}
      {temporary && (
        <p className="temp-banner text-center">
          临时模式 · 不保存记录，退出后丢弃本轮任务
        </p>
      )}
      <div className="shell">
        <FilterRail />
        <CatalogGrid />
      </div>
      <VoiceHud />
      <AgentDrawer />
      <CompareDock />
      <DetailDrawer />
      <ConfirmDialog />
      {view.feedback && <FeedbackModal />}
      {!view.detail && <ToastBanner />}
    </>
  );
}

export function Root() {
  return (
    <AppContext>
      <AppShell />
    </AppContext>
  );
}
