import type { ReactNode } from "react";
import type { AsyncState } from "../hooks/useAsync";
import { errorMessage } from "../lib/errors";
import { EmptyState } from "./EmptyState";
import { ErrorState } from "./ErrorState";
import { LoadingState } from "./LoadingState";

interface AsyncViewProps<T> {
  state: AsyncState<T>;
  onRetry: () => void;
  /** When it returns true, the empty message is shown instead of the children. */
  isEmpty?: (data: T) => boolean;
  emptyTitle?: string;
  emptyMessage?: string;
  loadingLabel?: string;
  children: (data: T) => ReactNode;
}

/** Shows the loading, error and empty states so every screen handles them the same way. */
export function AsyncView<T>({
  state,
  onRetry,
  isEmpty,
  emptyTitle = "Nothing to show",
  emptyMessage = "There is nothing here yet.",
  loadingLabel = "Loading",
  children,
}: AsyncViewProps<T>) {
  if (state.status === "loading") return <LoadingState label={loadingLabel} />;
  if (state.status === "error") {
    return <ErrorState message={errorMessage(state.error)} onRetry={onRetry} />;
  }
  if (isEmpty?.(state.data)) return <EmptyState title={emptyTitle} message={emptyMessage} />;
  return <>{children(state.data)}</>;
}
