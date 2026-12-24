import { useTask, useVoice } from "../../app/store";
import { activeFields, describe, fields } from "./formatters";
export function ActiveFilterChips() {
  const { criteria, manual, list } = useTask();
  const { voice, listening } = useVoice();
  const active = activeFields(criteria);
  const removed = voice.locked.filter(
    (field) => !active.some(([key]) => key === field),
  );
  return (
    <div className="chips">
      {active.map(([field, value]) => (
        <button
          key={field + JSON.stringify(value)}
          className={
            (voice.pulse.includes(field) ? "pulse " : "") +
            (listening && list?.total === 0 ? "warning" : "")
          }
          onClick={() =>
            manual({
              [field]: Array.isArray(value)
                ? []
                : field === "requiredQty"
                  ? 1
                  : null,
            })
          }
        >
          {voice.locked.includes(field) && (
            <span aria-label="已手动锁定" title="已手动锁定">
              🔒
            </span>
          )}
          {describe(field, value)} ×
        </button>
      ))}
      {removed.map((field) => (
        <small key={field} title="已手动锁定">
          🔒 {fields[field]} · 已重置
        </small>
      ))}
    </div>
  );
}
