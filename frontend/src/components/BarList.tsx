import type { CountItem } from "../api/types";

interface BarListProps {
  title: string;
  items: CountItem[];
}

/** A labelled list of counts with proportional bars. The numbers are text, the bar is decoration. */
export function BarList({ title, items }: BarListProps) {
  const largest = Math.max(1, ...items.map((item) => item.count));
  return (
    <section className="card" aria-label={title}>
      <h2>{title}</h2>
      {items.length === 0 ? (
        <p className="muted">No data for the selected filters.</p>
      ) : (
        <ul className="bar-list">
          {items.map((item) => (
            <li key={item.label}>
              <span className="bar-label">{item.label}</span>
              <span className="bar-track" aria-hidden="true">
                <span className="bar-fill" style={{ width: `${(item.count / largest) * 100}%` }} />
              </span>
              <span className="bar-count">{item.count}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
