import { AppContext, useTask, useView, useVoice } from "./store";
import { cats, type Category } from "../features/catalog/types";
import { CatalogGrid } from "../features/catalog/CatalogGrid";
import { CompareDock } from "../features/compare/CompareDock";
import { ShoppingCart } from "../features/compare/ShoppingCart";
import { DetailDrawer } from "../features/compare/DetailDrawer";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { FeedbackModal } from "../components/FeedbackModal";
import { ToastBanner } from "../components/ToastBanner";

function Header() {
  const {
    task,
    temporary,
    update,
    switchCategory,
    switchMode,
    removeHistory,
    features,
  } = useTask();
  const { display } = useView();
  const { listening } = useVoice();
  function toggleCompare() {
    display({ side: undefined, agent: false });
    update({ compare: !task.compare });
    scrollTo(0, 0);
  }
  return (
    <header className="topbar">
      <div className="logo">
        <svg viewBox="0 0 50 46" aria-hidden="true">
          <g fill="#566344" stroke="#36472d" strokeLinejoin="round">
            <path d="M11 24L36 22L46 37L40 43L3 39Z" />
            <path d="M3 39L11 24L28 29L39 43Z" fill="#79805a" />
            <path d="M5 20L13 5L37 3L46 16L37 25Z" />
            <path d="M13 5L37 3L33 11L9 13Z" fill="#a3a984" />
            <path d="M5 20L9 13L33 11L37 25Z" fill="#77825b" />
          </g>
        </svg>
        KeyMind
        <small title={features.catalogRevision}>
          {features.simulatedCatalog === false
            ? "正式库"
            : features.simulatedCatalog
              ? "模拟库"
              : "待核"}
        </small>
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
        <details>
          <summary aria-label="本机记录">
            <svg viewBox="0 0 24 24" aria-hidden>
              <circle cx="12" cy="12" r="9" />
              <path d="M12 6v6l4 2" />
            </svg>
            <span>{temporary ? "临时" : "记录"}</span>
          </summary>
          <div className="panel grid gap-3">
            {!temporary && (
              <>
                <small>本机记录默认保留 90 天</small>
                <label>
                  <input
                    type="checkbox"
                    checked={task.keep}
                    onChange={(e) => update({ keep: e.target.checked })}
                  />{" "}
                  长期保留
                </label>
                <button
                  onClick={(e) => {
                    e.currentTarget.closest("details")!.open = false;
                    removeHistory();
                  }}
                >
                  删除记录
                </button>
              </>
            )}
            <button
              onClick={(e) => {
                e.currentTarget.closest("details")!.open = false;
                switchMode();
              }}
            >
              {temporary ? "退出临时模式" : "临时模式"}
            </button>
          </div>
        </details>
        <button
          className="head-compare"
          disabled={task.picks.length !== 2 || listening}
          onClick={toggleCompare}
          aria-label={task.compare ? "返回总览" : "进入对比 →"}
        >
          <svg viewBox="0 0 24 24" aria-hidden>
            <rect x="2" y="5" width="13" height="14" rx="2" />
            <rect x="9" y="2" width="13" height="14" rx="2" />
          </svg>
          {task.compare ? "返回总览" : "对比 " + task.picks.length + "/2"}
        </button>
        <button
          aria-label={"购物车 " + (task.cart?.length ?? 0)}
          onClick={() => display({ cartOpen: true })}
        >
          <svg viewBox="0 0 24 24" aria-hidden>
            <path d="M4 7h16l1 14H3L4 7Zm4 1V6a4 4 0 0 1 8 0v2" />
          </svg>
          <span>购物车</span>
          {task.cart?.length || 0}
        </button>
      </div>
    </header>
  );
}

function AppShell() {
  const { task, temporary, features, pair, changePicks } = useTask();
  const { view } = useView();
  return (
    <>
      <Header />
      {features.voice && (
        <p className="temp-banner">
          {features.voiceMode === "cloud" ? "语音将发送至百炼云端" : "本地识别"}{" "}
          · {features.voiceModel}
          {features.voiceLog && !temporary && " · 本机记录已开启"}
        </p>
      )}
      {temporary && (
        <p className="temp-banner">临时模式 · 退出后丢弃本轮任务和购物车</p>
      )}
      {(task.picks.length > 0 || task.chosen) && (
        <section className="pick-strip" aria-label="手选栏">
          {task.picks.map((id, i) => (
            <button
              key={id}
              aria-label={"取消对比 " + id}
              onClick={() => changePicks(task.picks.filter((v) => v !== id))}
            >
              {id} {pair?.items[i]?.name} ×
            </button>
          ))}
          {task.picks.length === 2 ? (
            <button
              onClick={() =>
                changePicks([...task.picks].reverse(), task.compare)
              }
            >
              ⇄ 换位
            </button>
          ) : (
            task.picks.length === 1 && <small>再选 1 款</small>
          )}
          {task.chosen && (
            <small className="dock-chosen">✓ 已选定 {task.chosen}</small>
          )}
        </section>
      )}
      <CatalogGrid />
      <CompareDock />
      <ShoppingCart />
      <DetailDrawer />
      <ConfirmDialog />
      {view.feedback && <FeedbackModal />}
      {!view.detail && !view.cartOpen && <ToastBanner />}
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
