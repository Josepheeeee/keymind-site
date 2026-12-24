import { useTask, useView, useVoice } from "../../app/store";
import { ProductCard } from "./ProductCard";
import { ActiveFilterChips } from "./ActiveFilterChips";
import { cats, type Criteria } from "./types";
import { CompareMatrix } from "../compare/CompareMatrix";
export function CatalogGrid() {
  const { task, list, pair, criteria, manual, update } = useTask();
  const { category } = task;
  const { view, display } = useView();
  const { listening } = useVoice();
  const compare = task.compare && !listening;
  function pageTo(page: number) {
    update({ page });
    scrollTo(0, 0);
  }
  return (
    <main>
      <div className="catalog-head bar mb-4">
        <div className="flex items-center gap-3 flex-wrap">
          <h1>{compare ? "手选对比" : cats[category] + "总览"}</h1>
          {!compare && !view.invalid && list && (
            <span
              className={
                "db-live-pill font-mono" + (listening ? " is-live" : "")
              }
              aria-live="polite"
            >
              <i className="db-live-dot" aria-hidden />
              {listening ? "实时筛选" : "全库"} · {list.total} 款
            </span>
          )}
        </div>
        {!compare && (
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
            {category !== "keycap" && (
              <>
                <option value="quiet">安静优先</option>
                <option value="both">安静与低价并列</option>
              </>
            )}
          </select>
        )}
      </div>
      {!compare && !list && <div className="scan-bar" aria-hidden />}
      <ActiveFilterChips />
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
        <p className="empty panel">没有符合全部条件的商品，请放宽筛选条件。</p>
      ) : (
        <>
          <div className="products grid">
            {list.items.map((item) => (
              <ProductCard key={item.versionId} item={item} />
            ))}
          </div>
          {!listening && (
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
