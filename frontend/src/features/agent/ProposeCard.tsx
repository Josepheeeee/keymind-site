import { useAgent, useTask, useView } from "../../app/store";
import { money } from "../catalog/formatters";
export function ProposeCard({ clarify }: { clarify?: string }) {
  const {
    agent: { proposal },
    resolve,
  } = useAgent();
  const { task } = useTask();
  const { display } = useView();
  if (clarify) {
    const options =
      clarify === "budget"
        ? ["300 元以内", "500 元以内", "预算不限"]
        : clarify === "endpoint"
          ? ["只改上限", "只改下限"]
          : (task.compare
              ? task.picks
              : (task.history
                  .findLast((entry) => entry.result)
                  ?.result?.items.map((item) => item.versionId) ?? task.picks)
            ).map((version) => "选定 " + version);
    return (
      <div className="actions">
        {options.map((option) => (
          <button key={option} onClick={() => display({ input: option })}>
            {option}
          </button>
        ))}
      </div>
    );
  }
  if (!proposal) return null;
  const { confirm } = proposal;
  return (
    <div className="warning">
      {confirm.old} 换成 {confirm.new}，相差{" "}
      {money(confirm.difference.priceFen)}，将失去静音轴保障。
      <div className="actions">
        <button onClick={() => resolve(true)}>同意换款</button>
        <button onClick={() => resolve(false)}>保留原表</button>
      </div>
    </div>
  );
}
