import type { ReactNode } from "react";

interface PageHeaderProps {
  title: string;
  description?: string;
  actions?: ReactNode;
  /** Visual only: shown before the title, e.g. a record avatar. */
  leading?: ReactNode;
  /** Visual only: chips shown under the description, e.g. MRN and hospital. */
  meta?: ReactNode;
}

export function PageHeader({ title, description, actions, leading, meta }: PageHeaderProps) {
  const text = (
    <div>
      <h1>{title}</h1>
      {description && <p className="muted">{description}</p>}
      {meta && <div className="record-meta">{meta}</div>}
    </div>
  );
  return (
    <div className="page-header">
      {leading ? (
        <div className="record-header">
          {leading}
          {text}
        </div>
      ) : (
        text
      )}
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}
