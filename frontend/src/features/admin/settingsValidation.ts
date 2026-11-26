import type { AppSettings } from "../../api/types";
import { isValidTime, isWindowOrdered, parseWholeNumber } from "../../lib/validation";

export interface SettingsFormValues {
  dailyCallLimit: string;
  callingWindowStart: string;
  callingWindowEnd: string;
  maxAttempts: string;
  retrySpacingHours: string;
  agentCallsPerHour: string;
}

export type SettingsFormErrors = Partial<Record<keyof SettingsFormValues, string>>;

export const SETTINGS_LIMITS = {
  dailyCallLimit: { min: 1, max: 10000 },
  maxAttempts: { min: 1, max: 10 },
  retrySpacingHours: { min: 1, max: 168 },
  agentCallsPerHour: { min: 1, max: 500 },
} as const;

export function valuesFromSettings(settings: AppSettings): SettingsFormValues {
  return {
    dailyCallLimit: String(settings.dailyCallLimit),
    callingWindowStart: settings.callingWindowStart,
    callingWindowEnd: settings.callingWindowEnd,
    maxAttempts: String(settings.maxAttempts),
    retrySpacingHours: String(settings.retrySpacingHours),
    agentCallsPerHour: String(settings.agentCallsPerHour),
  };
}

export function validateSettings(values: SettingsFormValues): SettingsFormErrors {
  const errors: SettingsFormErrors = {};
  const { dailyCallLimit, maxAttempts, retrySpacingHours, agentCallsPerHour } = SETTINGS_LIMITS;

  if (parseWholeNumber(values.dailyCallLimit, dailyCallLimit.min, dailyCallLimit.max) === null) {
    errors.dailyCallLimit = `Enter a whole number from ${dailyCallLimit.min} to ${dailyCallLimit.max}.`;
  }
  if (parseWholeNumber(values.maxAttempts, maxAttempts.min, maxAttempts.max) === null) {
    errors.maxAttempts = `Enter a whole number from ${maxAttempts.min} to ${maxAttempts.max}.`;
  }
  if (parseWholeNumber(values.retrySpacingHours, retrySpacingHours.min, retrySpacingHours.max) === null) {
    errors.retrySpacingHours = `Enter a whole number from ${retrySpacingHours.min} to ${retrySpacingHours.max}.`;
  }
  if (parseWholeNumber(values.agentCallsPerHour, agentCallsPerHour.min, agentCallsPerHour.max) === null) {
    errors.agentCallsPerHour = `Enter a whole number from ${agentCallsPerHour.min} to ${agentCallsPerHour.max}.`;
  }

  if (!isValidTime(values.callingWindowStart)) errors.callingWindowStart = "Enter a start time.";
  if (!isValidTime(values.callingWindowEnd)) errors.callingWindowEnd = "Enter an end time.";
  if (
    !errors.callingWindowStart &&
    !errors.callingWindowEnd &&
    !isWindowOrdered(values.callingWindowStart, values.callingWindowEnd)
  ) {
    errors.callingWindowEnd = "The end time must be after the start time.";
  }

  return errors;
}

/** Call only after validateSettings returned no errors. */
export function toSettings(values: SettingsFormValues): AppSettings {
  return {
    dailyCallLimit: Number(values.dailyCallLimit),
    callingWindowStart: values.callingWindowStart,
    callingWindowEnd: values.callingWindowEnd,
    maxAttempts: Number(values.maxAttempts),
    retrySpacingHours: Number(values.retrySpacingHours),
    agentCallsPerHour: Number(values.agentCallsPerHour),
  };
}
