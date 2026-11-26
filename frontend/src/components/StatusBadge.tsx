import { humanize } from "../lib/format";

/** The status is always written out, so colour is never the only signal. */
export function StatusBadge({ value }: { value: string }) {
  return <span className={`badge badge-${value}`}>{humanize(value)}</span>;
}
