import { useTask, useView, useVoice } from "../../app/store";
import { ProductCard } from "./ProductCard";
import { FilterRail } from "./FilterRail";
import { ActiveFilterChips } from "./ActiveFilterChips";
import { RelaxationBanner } from "./RelaxationBanner";
import { relaxationChanges } from "./relaxation";
import { cats, type Criteria } from "./types";
import { CompareMatrix } from "../compare/CompareMatrix";
export function CatalogGrid() {
  const {
    task,
    list,
    pair,
    criteria,
    manual,
    update,
    previewing,
    browseReady,
    relaxationOptions,
    defaults,
    features,
    switchCategory,
  } = useTask();
  const { category } = task;
  const { view, display } = useView();
  const { voiceActive, voice } = useVoice();
  const compare = task.compare;
  const v3 = features.catalogMode === "v3";
  const searchLabel = v3
    ? "搜索型号、轴体、手感或特色（如 麻将音、彩屏、静音）"
    : "搜索品牌、型号或编号";
  function pageTo(page: number) {
    update({ page });
    scrollTo(0, 0);
  }
  if (
    list?.categoryStatus === "coming_soon" ||
    (v3 && category !== "keyboard")
  ) {
    return (
      <main>
        <div className="catalog-head">
          <h1>{cats[category]}</h1>
        </div>
        <section className="coming-soon empty panel" aria-live="polite">
          <h2>真实数据整理中，敬请期待</h2>
          <p>
            目前仅开放真实键盘台账。为保证商品信息一致，{cats[category]}
            页暂不展示旧版模拟商品。
          </p>
          <button
            type="button"
            className="primary"
            onClick={() => switchCategory("keyboard")}
          >
            查看真实键盘台账
          </button>
        </section>
      </main>
    );
  }
  return (
    <main>
      {!compare && (
        <div className="catalog-head">
          <div className="heading">
            <h1>{cats[category]}</h1>
            {list && (
              <span className="count" aria-live="polite" key={list.total}>
                {list.total.toLocaleString("en-US")}{" "}
                <small>
                  /{" "}
                  {(list.catalogSize ?? list.checked)?.toLocaleString("en-US")}
                </small>
              </span>
            )}
          </div>
          <div className="catalog-tools">
            <label className={v3 ? "search-box v3-search" : "search-box"}>
              <svg viewBox="0 0 24 24" aria-hidden>
                <circle cx="10" cy="10" r="7.5" />
                <path d="m16 16 6 6" />
              </svg>
              <input
                type="search"
                placeholder={searchLabel}
                aria-label={searchLabel}
                maxLength={100}
                value={task.query ?? ""}
                disabled={voiceActive}
                onChange={(e) => update({ query: e.target.value, page: 1 })}
              />
            </label>
            <select
              aria-label="排序"
              className="sort-select"
              value={
                criteria.equalPriorityGroups?.length
                  ? "both"
                  : criteria.preference || ""
              }
              onChange={(event) => {
                const item = event.target.value;
                manual({
                  preference:
                    item === "both"
                      ? null
                      : (item as Criteria["preference"]) || null,
                  equalPriorityGroups:
                    item === "both" ? [["quiet", "price"]] : [],
                });
              }}
            >
              <option value="">目录顺序</option>
              <option value="price">低价优先</option>
              <option value="price_desc">高价优先</option>
              {category !== "keycap" && (
                <>
                  <option value="quiet">安静优先</option>
                  <option value="both">安静与低价并列</option>
                </>
              )}
            </select>
            <FilterRail key={category} />
          </div>
        </div>
      )}
      {v3 && !compare && !voiceActive && (
        <div className="catalog-filters">
          <ActiveFilterChips />
        </div>
      )}
      {!compare && previewing && list && (
        <div
          className="scan-bar"
          aria-hidden
          key={JSON.stringify(list.criteria)}
        />
      )}

      {view.side != null && (
        <p>
          正在替换{view.side ? "右" : "左"}款{" "}
          <button
            onClick={() => {
              display({ side: undefined });
              update({ compare: true });
            }}
          >
            取消换款
          </button>
        </p>
      )}
      {view.invalid ? (
        <p className="warning" role="alert">
          请填写有效的预算区间或数量。
        </p>
      ) : compare ? (
        pair &&
        pair.items.map((item) => item.versionId).join() ===
          task.picks.join() ? (
          <CompareMatrix
            variant="full"
            result={pair}
            change={(side) => {
              display({ side });
              update({ compare: false });
            }}
          />
        ) : (
          <p>读取版本中…</p>
        )
      ) : !list ? (
        <p>读取目录中…</p>
      ) : !list.total ? (
        <div className="empty panel">
          <p>没有符合全部条件的商品，请放宽筛选条件。</p>
          {list.total === 0 &&
            (voiceActive ? voice.previewFinal : browseReady || previewing) && (
              <RelaxationBanner
                options={relaxationOptions.filter((option) =>
                  relaxationChanges(option, list.criteria, criteria),
                )}
                disabled={voice.phase === "finishing"}
                onApply={(option) => {
                  const changes = relaxationChanges(
                    option,
                    list.criteria,
                    criteria,
                  );
                  if (!changes) return;
                  if (previewing && !voiceActive) display({ input: "" });
                  manual(changes);
                }}
              />
            )}
          <button onClick={defaults}>恢复默认</button>
        </div>
      ) : (
        <>
          <div className="products grid">
            {list.items.map((item, i) => (
              <ProductCard
                key={item.versionId}
                item={item}
                position={(previewing ? 0 : task.page - 1) * 12 + i + 1}
              />
            ))}
          </div>
          {!voiceActive && !previewing && (
            <div className="flex items-center justify-center gap-4 my-6 font-mono">
              <button
                disabled={task.page === 1}
                onClick={() => pageTo(task.page - 1)}
              >
                上一页
              </button>
              {task.page} / {Math.ceil(list.total / 12)}
              <button
                disabled={task.page * 12 >= list.total}
                onClick={() => pageTo(task.page + 1)}
              >
                下一页
              </button>
            </div>
          )}
        </>
      )}
    </main>
  );
}
