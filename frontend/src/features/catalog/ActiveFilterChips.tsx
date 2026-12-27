import { useTask, useVoice } from "../../app/store";
import { activeFields, clearField, describe, fields } from "./formatters";
export function ActiveFilterChips() {
  const { criteria, manual, list, features, task } = useTask();
  const { voice, voiceActive } = useVoice();
  // TEMP_TEST_ONLY 历史条件不在其他品类展示。
  const active = activeFields(criteria).filter(
    ([key]) =>
      key !== "hasAudio" ||
      (features.catalogMode === "v3" && task.category === "keyboard"),
  );
  const removed = voice.locked.filter(
    (field) => !active.some(([key]) => key === field),
  );
  if (!active.length && !removed.length) return null;
  return (
    <div className="chips" role="group" aria-label="已选筛选条件">
      {active.map(([field, value]) => (
        <button
          type="button"
          aria-label={"移除" + describe(field, value)}
          data-field={field}
          key={field + JSON.stringify(value)}
          className={
            (voice.pulse.includes(field) ? "pulse " : "") +
            (voiceActive && list?.total === 0 ? "warning" : "")
          }
          onClick={() => manual(clearField(field))}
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
