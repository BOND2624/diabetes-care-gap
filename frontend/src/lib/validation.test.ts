import { isValidEmail, isValidTime, isWindowOrdered, parseWholeNumber } from "./validation";

describe("isValidEmail", () => {
  it.each(["a@b.co", "first.last@example.test", " spaced@example.test "])("accepts %s", (value) => {
    expect(isValidEmail(value)).toBe(true);
  });

  it.each(["", "plain", "no@domain", "@example.test", "two words@example.test"])("rejects %j", (value) => {
    expect(isValidEmail(value)).toBe(false);
  });
});

describe("parseWholeNumber", () => {
  it("parses a number inside the range", () => {
    expect(parseWholeNumber("5", 1, 10)).toBe(5);
    expect(parseWholeNumber("1", 1, 10)).toBe(1);
    expect(parseWholeNumber("10", 1, 10)).toBe(10);
  });

  it.each(["0", "11", "-1", "1.5", "abc", "", " ", "1e2"])("rejects %j", (text) => {
    expect(parseWholeNumber(text, 1, 10)).toBeNull();
  });
});

describe("isValidTime", () => {
  it.each(["00:00", "09:30", "23:59"])("accepts %s", (value) => {
    expect(isValidTime(value)).toBe(true);
  });

  it.each(["", "9:30", "24:00", "12:60", "12:5", "noon"])("rejects %j", (value) => {
    expect(isValidTime(value)).toBe(false);
  });
});

describe("isWindowOrdered", () => {
  it("accepts a start before the end", () => {
    expect(isWindowOrdered("09:00", "17:00")).toBe(true);
  });

  it("rejects equal or reversed times", () => {
    expect(isWindowOrdered("09:00", "09:00")).toBe(false);
    expect(isWindowOrdered("17:00", "09:00")).toBe(false);
  });
});
