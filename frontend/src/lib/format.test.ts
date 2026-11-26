import {
  formatDate,
  formatDateTime,
  formatPercent,
  humanize,
  roleLabel,
  toLocalInputValue,
} from "./format";

describe("humanize", () => {
  it("turns snake_case status values into a sentence", () => {
    expect(humanize("appointment_scheduled")).toBe("Appointment scheduled");
    expect(humanize("sent_back")).toBe("Sent back");
  });

  it("capitalises a single word", () => {
    expect(humanize("draft")).toBe("Draft");
  });
});

describe("roleLabel", () => {
  it("gives each role a readable name", () => {
    expect(roleLabel("admin")).toBe("Admin");
    expect(roleLabel("staff_coordinator")).toBe("Staff Coordinator");
    expect(roleLabel("staff")).toBe("Staff (worklist)");
  });
});

describe("formatDateTime", () => {
  it("formats an ISO time in the requested time zone", () => {
    expect(formatDateTime("2026-11-02T15:00:00.000Z", "UTC")).toBe("Nov 2, 2026, 3:00 PM");
  });

  it("returns the original text when the value is not a date", () => {
    expect(formatDateTime("not a date")).toBe("not a date");
  });
});

describe("formatDate", () => {
  it("does not shift a plain date by the viewer's time zone", () => {
    expect(formatDate("2026-11-01")).toBe("Nov 1, 2026");
  });

  it("returns the original text when the value is not a date", () => {
    expect(formatDate("soon")).toBe("soon");
  });
});

describe("formatPercent", () => {
  it("shows a fraction as a percentage with one decimal", () => {
    expect(formatPercent(0.998)).toBe("99.8%");
    expect(formatPercent(1)).toBe("100.0%");
  });
});

describe("toLocalInputValue", () => {
  it("round-trips through a datetime-local input value", () => {
    const value = toLocalInputValue("2026-11-05T10:30:00");
    expect(value).toBe("2026-11-05T10:30");
  });

  it("returns an empty string for an invalid date", () => {
    expect(toLocalInputValue("nope")).toBe("");
  });
});
