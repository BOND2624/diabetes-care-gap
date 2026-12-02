import type { AppSettings, Campaign, CampaignInput } from "../../api/types";
import { isValidTime, isWindowOrdered, parseWholeNumber } from "../../lib/validation";

export interface CampaignFormValues {
  name: string;
  description: string;
  careGapCodes: string[];
  startDate: string;
  endDate: string;
  callingWindowStart: string;
  callingWindowEnd: string;
  maxAttempts: string;
  dailyCallLimit: string;
  mode: string; // "normal" or "automated"
}

export type CampaignFormErrors = Partial<Record<keyof CampaignFormValues, string>>;

/** Same limits as the Settings screen and the backend (app/access/system_settings.py). */
export const CAMPAIGN_LIMITS = {
  maxAttempts: { min: 1, max: 10 },
  dailyCallLimit: { min: 1, max: 10000 },
} as const;

export const EMPTY_CAMPAIGN: CampaignFormValues = {
  name: "",
  description: "",
  careGapCodes: [],
  startDate: "",
  endDate: "",
  callingWindowStart: "09:00",
  callingWindowEnd: "19:00",
  maxAttempts: "3",
  dailyCallLimit: "100",
  mode: "normal",
};

/** A new campaign starts from the Admin's Settings; the coordinator can change any value. */
export function valuesFromDefaults(defaults: AppSettings): CampaignFormValues {
  return {
    ...EMPTY_CAMPAIGN,
    callingWindowStart: defaults.callingWindowStart,
    callingWindowEnd: defaults.callingWindowEnd,
    maxAttempts: String(defaults.maxAttempts),
    dailyCallLimit: String(defaults.dailyCallLimit),
  };
}

export function valuesFromCampaign(campaign: Campaign): CampaignFormValues {
  return {
    name: campaign.name,
    description: campaign.description ?? "",
    careGapCodes: [...campaign.careGapCodes],
    startDate: campaign.startDate,
    endDate: campaign.endDate,
    callingWindowStart: campaign.callingWindowStart,
    callingWindowEnd: campaign.callingWindowEnd,
    maxAttempts: String(campaign.maxAttempts),
    dailyCallLimit: String(campaign.dailyCallLimit),
    mode: campaign.mode ?? "normal",
  };
}

/** Today's date in the clinic's (browser's) local time, YYYY-MM-DD. */
export function localToday(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export interface CampaignValidationOptions {
  /** Today (YYYY-MM-DD). Without it, the start date is not compared with today. */
  today?: string;
  /** An edited draft's saved start date: it may stay as it is even once it has passed. */
  savedStartDate?: string;
}

export function validateCampaign(values: CampaignFormValues, options: CampaignValidationOptions = {}): CampaignFormErrors {
  const errors: CampaignFormErrors = {};
  const { maxAttempts, dailyCallLimit } = CAMPAIGN_LIMITS;
  const { today, savedStartDate } = options;

  if (!values.name.trim()) errors.name = "Enter a campaign name.";
  else if (values.name.trim().length > 200) errors.name = "Use 200 characters or fewer.";
  if (values.description.trim().length > 1000) errors.description = "Use 1000 characters or fewer.";
  if (values.careGapCodes.length === 0) errors.careGapCodes = "Choose a care gap.";
  else if (values.careGapCodes.length > 1) errors.careGapCodes = "Choose one care gap: one campaign per care gap.";
  if (!values.startDate) errors.startDate = "Enter a start date.";
  else if (today && values.startDate < today && values.startDate !== savedStartDate) {
    errors.startDate = "The start date cannot be in the past.";
  }
  if (!values.endDate) errors.endDate = "Enter an end date.";
  if (values.startDate && values.endDate && values.endDate < values.startDate) {
    errors.endDate = "The end date must be on or after the start date.";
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
  if (parseWholeNumber(values.maxAttempts, maxAttempts.min, maxAttempts.max) === null) {
    errors.maxAttempts = `Enter a whole number from ${maxAttempts.min} to ${maxAttempts.max}.`;
  }
  if (parseWholeNumber(values.dailyCallLimit, dailyCallLimit.min, dailyCallLimit.max) === null) {
    errors.dailyCallLimit = `Enter a whole number from ${dailyCallLimit.min} to ${dailyCallLimit.max}.`;
  }
  return errors;
}

/** Call only after validateCampaign returned no errors. */
export function toCampaignInput(values: CampaignFormValues): CampaignInput {
  return {
    name: values.name.trim(),
    description: values.description.trim(),
    careGapCodes: values.careGapCodes,
    startDate: values.startDate,
    endDate: values.endDate,
    callingWindowStart: values.callingWindowStart,
    callingWindowEnd: values.callingWindowEnd,
    maxAttempts: Number(values.maxAttempts),
    dailyCallLimit: Number(values.dailyCallLimit),
    mode: values.mode === "automated" ? "automated" : "normal",
  };
}
