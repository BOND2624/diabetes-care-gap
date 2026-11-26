import { useCallback, useState, type FormEvent } from "react";
import { useApi } from "../../api/ApiContext";
import type { SettingsView } from "../../api/types";
import { AsyncView } from "../../components/AsyncView";
import { Banner } from "../../components/Banner";
import { FormField } from "../../components/FormField";
import { PageHeader } from "../../components/PageHeader";
import { useAction } from "../../hooks/useAction";
import { useAsync } from "../../hooks/useAsync";
import {
  toSettings,
  validateSettings,
  valuesFromSettings,
  type SettingsFormErrors,
  type SettingsFormValues,
} from "./settingsValidation";

export function SettingsPage() {
  const api = useApi();
  const load = useCallback(() => api.getSettings(), [api]);
  const { state, reload } = useAsync(load);

  return (
    <>
      <PageHeader title="Settings" description="Calling window, calls per patient and retry spacing." />
      <AsyncView state={state} onRetry={reload} loadingLabel="Loading settings">
        {(view) => <SettingsContent initial={view} />}
      </AsyncView>
    </>
  );
}

function SettingsContent({ initial }: { initial: SettingsView }) {
  const api = useApi();
  const { pending, error, run } = useAction();
  const [values, setValues] = useState<SettingsFormValues>(() => valuesFromSettings(initial.settings));
  const [errors, setErrors] = useState<SettingsFormErrors>({});
  const [saved, setSaved] = useState(false);

  function update(field: keyof SettingsFormValues, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
    setSaved(false);
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const found = validateSettings(values);
    setErrors(found);
    setSaved(false);
    if (Object.keys(found).length > 0) return;

    const view = await run(() => api.updateSettings(toSettings(values)));
    if (view) {
      setValues(valuesFromSettings(view.settings));
      setSaved(true);
    }
  }

  return (
    <>
      <form className="card" onSubmit={handleSubmit} noValidate aria-label="System settings">
        <h2>Outreach limits</h2>
        {error && <Banner variant="error">{error}</Banner>}
        {saved && <Banner variant="success">Settings saved.</Banner>}
        <div className="form-grid">
          <FormField label="Calling window start" error={errors.callingWindowStart}>
            {(props) => (
              <input {...props} type="time" value={values.callingWindowStart} onChange={(e) => update("callingWindowStart", e.target.value)} />
            )}
          </FormField>
          <FormField label="Calling window end" error={errors.callingWindowEnd}>
            {(props) => (
              <input {...props} type="time" value={values.callingWindowEnd} onChange={(e) => update("callingWindowEnd", e.target.value)} />
            )}
          </FormField>
          <FormField label="Maximum calls per patient" error={errors.maxAttempts}>
            {(props) => (
              <input {...props} type="number" value={values.maxAttempts} onChange={(e) => update("maxAttempts", e.target.value)} />
            )}
          </FormField>
          <FormField label="Retry spacing (hours)" error={errors.retrySpacingHours}>
            {(props) => (
              <input {...props} type="number" value={values.retrySpacingHours} onChange={(e) => update("retrySpacingHours", e.target.value)} />
            )}
          </FormField>
          <FormField
            label="Voice agent calls per hour"
            hint="The most calls the agent makes in any one hour, callbacks included (Appointments → Agent calls)."
            error={errors.agentCallsPerHour}
          >
            {(props) => (
              <input {...props} type="number" value={values.agentCallsPerHour} onChange={(e) => update("agentCallsPerHour", e.target.value)} />
            )}
          </FormField>
        </div>
        <div className="form-footer">
          <button type="submit" className="btn btn-primary" disabled={pending}>
            {pending ? "Saving…" : "Save settings"}
          </button>
        </div>
      </form>
    </>
  );
}
