import { Icon } from "./Icon";

export function EmptyState({ title, message }: { title: string; message: string }) {
  return (
    <div className="state">
      <span className="state-icon" aria-hidden="true">
        <Icon name="inbox" size={22} />
      </span>
      <h2 className="state-title">{title}</h2>
      <p>{message}</p>
    </div>
  );
}
