export function LoadingState({ label = "Loading" }: { label?: string }) {
  return (
    <div className="state state-loading" role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{label}…</span>
      {/* Placeholder lines hint at the content to come; hidden from screen readers. */}
      <span className="loading-skeleton" aria-hidden="true">
        <span className="loading-skeleton-line" />
        <span className="loading-skeleton-line" />
        <span className="loading-skeleton-line" />
        <span className="loading-skeleton-line" />
      </span>
    </div>
  );
}
