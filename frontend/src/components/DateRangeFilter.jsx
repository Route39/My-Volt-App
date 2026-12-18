import { DateField } from "./kit";

export const inRange = (d, from, to) => {
  const x = (d || "").slice(0, 10);
  if (!from && !to) return true;
  if (!x) return false;
  return (!from || x >= from) && (!to || x <= to);
};

export default function DateRangeFilter({ from, to, onChange, testId = "range" }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <DateField value={from || ""} onChange={(v) => onChange({ from: v, to })} placeholder="From date" testId={`${testId}-from`} />
      <DateField value={to || ""} onChange={(v) => onChange({ from, to: v })} placeholder="To date" testId={`${testId}-to`} />
    </div>
  );
}
