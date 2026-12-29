import type { RelaxationOption } from "./types";

export function RelaxationBanner({
  options,
  onApply,
  disabled,
}: {
  options: RelaxationOption[];
  onApply: (option: RelaxationOption) => void;
  disabled?: boolean;
}) {
  if (!options.length) return null;
  return (
    <div className="relaxation-options" role="group" aria-label="放宽一个条件">
      {options.map((option, index) => (
        <button
          type="button"
          key={option.dimension + index}
          disabled={disabled}
          onClick={() => onApply(option)}
        >
          {option.label} · {option.matchCount} 款
          <small>{option.deltaSummary}</small>
        </button>
      ))}
    </div>
  );
}
