import type { KeyboardEvent, ReactNode } from "react";

export interface TabItem {
  id: string;
  label: string;
  count?: number;
}

interface TabsProps {
  label: string;
  tabs: TabItem[];
  activeId: string;
  onChange: (id: string) => void;
  /** Optional controls on the right of the tab bar, on the same line (e.g. Add Patients). */
  actions?: ReactNode;
  /** The content of the active tab. */
  children: ReactNode;
}

export function Tabs({ label, tabs, activeId, onChange, actions, children }: TabsProps) {
  function handleKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (step === 0) return;
    event.preventDefault();
    const next = tabs[(index + step + tabs.length) % tabs.length];
    if (next) {
      onChange(next.id);
      document.getElementById(`tab-${next.id}`)?.focus();
    }
  }

  const tablist = (
    <div role="tablist" aria-label={label} className="tabs">
        {tabs.map((tab, index) => (
          <button
            key={tab.id}
            id={`tab-${tab.id}`}
            type="button"
            role="tab"
            aria-selected={tab.id === activeId}
            aria-controls={`panel-${tab.id}`}
            tabIndex={tab.id === activeId ? 0 : -1}
            className="tab"
            onClick={() => onChange(tab.id)}
            onKeyDown={(event) => handleKeyDown(event, index)}
          >
            {tab.label}
            {/* The space keeps the accessible name "Callbacks 2" instead of "Callbacks2". */}
            {tab.count !== undefined && <>{" "}<span className="tab-count">{tab.count}</span></>}
          </button>
        ))}
    </div>
  );

  return (
    <div>
      {actions ? (
        <div className="tabs-bar">
          {tablist}
          <div className="tabs-actions">{actions}</div>
        </div>
      ) : (
        tablist
      )}
      <div role="tabpanel" id={`panel-${activeId}`} aria-labelledby={`tab-${activeId}`}>
        {children}
      </div>
    </div>
  );
}
