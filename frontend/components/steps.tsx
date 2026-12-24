import { Check } from "./icons";

// Visual status only. Advancing the indicator never triggers a request.
export function Steps({
  steps,
  current,
  label,
}: {
  steps: string[];
  current: number;
  label: string;
}) {
  return (
    <ol className="sequence" aria-label={label}>
      {steps.map((step, i) => (
        <li
          key={step}
          aria-current={current === i ? "step" : undefined}
          className={current > i ? "finished" : undefined}
        >
          <span aria-hidden>
            {current > i ? <Check size={15} weight="bold" /> : i + 1}
          </span>
          {step}
        </li>
      ))}
    </ol>
  );
}
export const modelSteps = ["选材料", "核对范围", "查看结果"];
