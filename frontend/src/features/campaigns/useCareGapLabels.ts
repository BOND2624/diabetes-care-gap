import { useCallback } from "react";
import { useApi } from "../../api/ApiContext";
import { useAsync } from "../../hooks/useAsync";

/** Care-gap code -> label from the backend, with the code itself as the fallback. */
export function useCareGapLabels(): (code: string) => string {
  const api = useApi();
  const load = useCallback(() => api.getCampaignOptions(), [api]);
  const { state } = useAsync(load);
  const labels =
    state.status === "success"
      ? Object.fromEntries(state.data.careGapTypes.map((type) => [type.code, type.label]))
      : {};
  return (code: string) => labels[code] ?? code;
}
