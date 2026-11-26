import { MIN_PASSWORD_LENGTH, validatePasswordChange } from "./passwordValidation";

const VALID = { currentPassword: "OldPassword1", newPassword: "BrandNewPass1", confirmPassword: "BrandNewPass1" };

describe("validatePasswordChange", () => {
  it("accepts a valid change", () => {
    expect(validatePasswordChange(VALID)).toEqual({});
  });

  it("requires all three fields", () => {
    const errors = validatePasswordChange({ currentPassword: "", newPassword: "", confirmPassword: "" });

    expect(Object.keys(errors).sort()).toEqual(["confirmPassword", "currentPassword", "newPassword"]);
  });

  it("rejects a new password that is too short", () => {
    const errors = validatePasswordChange({ ...VALID, newPassword: "short", confirmPassword: "short" });

    expect(errors.newPassword).toContain(String(MIN_PASSWORD_LENGTH));
  });

  it("accepts a password of exactly the minimum length", () => {
    const password = "a".repeat(MIN_PASSWORD_LENGTH);

    expect(validatePasswordChange({ ...VALID, newPassword: password, confirmPassword: password })).toEqual({});
  });

  it("rejects a new password equal to the current one", () => {
    const errors = validatePasswordChange({ ...VALID, newPassword: VALID.currentPassword, confirmPassword: VALID.currentPassword });

    expect(errors.newPassword).toBe("The new password must be different from the current one.");
  });

  it("rejects a confirmation that does not match", () => {
    const errors = validatePasswordChange({ ...VALID, confirmPassword: "Different12345" });

    expect(errors.confirmPassword).toBe("The passwords do not match.");
  });
});
