import { activeFields, clearField, valid } from "./formatters.ts";
import type { Criteria, RelaxationOption } from "./types";

export function isRelaxationOption(value: unknown): value is RelaxationOption {
  if (!value || typeof value !== "object") return false;
  const entry = value as Partial<RelaxationOption>;
  return (
    typeof entry.dimension === "string" &&
    !!entry.dimension &&
    typeof entry.label === "string" &&
    !!entry.label &&
    typeof entry.deltaSummary === "string" &&
    typeof entry.matchCount === "number" &&
    Number.isSafeInteger(entry.matchCount) &&
    entry.matchCount >= 0 &&
    (entry.relaxedCriteria === undefined ||
      (!!entry.relaxedCriteria &&
        typeof entry.relaxedCriteria === "object" &&
        !Array.isArray(entry.relaxedCriteria) &&
        valid(entry.relaxedCriteria)))
  );
}

// relaxedCriteria 是完整条件。手动筛选按差量合并，需显式清空已移除的字段。
export function relaxationChanges(
  option: RelaxationOption,
  source: Criteria | undefined,
  current: Criteria,
): Criteria | undefined {
  if (!isRelaxationOption(option)) return;
  source ??= current;
  let target = option.relaxedCriteria;
  if (target === undefined) {
    if (!activeFields(source).some(([key]) => key === option.dimension)) return;
    target = { ...source, ...clearField(option.dimension) };
  }
  const fields = new Map(activeFields(target));
  const patch: Criteria = {};
  for (const [key] of activeFields(current))
    if (!fields.has(key)) Object.assign(patch, clearField(key));
  for (const [key, value] of fields)
    if (
      JSON.stringify(current[key as keyof Criteria]) !== JSON.stringify(value)
    )
      Object.assign(patch, { [key]: value });
  return Object.keys(patch).length || source !== current ? patch : undefined;
}
