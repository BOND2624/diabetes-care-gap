import { toSettings, validateSettings, valuesFromSettings, type SettingsFormValues } from "./settingsValidation";

const VALID: SettingsFormValues = {
  dailyCallLimit: "200",
  callingWindowStart: "09:00",
  callingWindowEnd: "17:00",
  maxAttempts: "3",
  retrySpacingHours: "24",
  agentCallsPerHour: "10",
};

describe("validateSettings", () => {
  it("accepts valid settings", () => {
    expect(validateSettings(VALID)).toEqual({});
  });

  it.each([
    ["dailyCallLimit", "0"],
    ["dailyCallLimit", "10001"],
    ["maxAttempts", "11"],
    ["maxAttempts", "x"],
    ["retrySpacingHours", "169"],
    ["retrySpacingHours", ""],
    ["agentCallsPerHour", "0"],
    ["agentCallsPerHour", "501"],
  ] as const)("rejects %s = %j", (field, value) => {
    expect(validateSettings({ ...VALID, [field]: value })[field]).toBeDefined();
  });

  it("rejects a window that ends before it starts", () => {
    expect(validateSettings({ ...VALID, callingWindowEnd: "08:00" }).callingWindowEnd).toBe(
      "The end time must be after the start time.",
    );
  });

  it("rejects missing times", () => {
    const errors = validateSettings({ ...VALID, callingWindowStart: "", callingWindowEnd: "" });

    expect(errors.callingWindowStart).toBeDefined();
    expect(errors.callingWindowEnd).toBeDefined();
  });
});

describe("settings conversion", () => {
  it("round-trips between numbers and form text", () => {
    const settings = toSettings(VALID);

    expect(settings).toEqual({
      dailyCallLimit: 200,
      callingWindowStart: "09:00",
      callingWindowEnd: "17:00",
      maxAttempts: 3,
      retrySpacingHours: 24,
      agentCallsPerHour: 10,
    });
    expect(valuesFromSettings(settings)).toEqual(VALID);
  });
});
