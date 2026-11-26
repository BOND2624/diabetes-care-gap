// ASSUMPTION: the password rule is not in the plan. Confirm it with Neha so the screen and
// the API agree; the API stays the final check.
export const MIN_PASSWORD_LENGTH = 10;

export interface PasswordChangeValues {
  currentPassword: string;
  newPassword: string;
  confirmPassword: string;
}

export type PasswordChangeErrors = Partial<Record<keyof PasswordChangeValues, string>>;

export function validatePasswordChange(values: PasswordChangeValues): PasswordChangeErrors {
  const errors: PasswordChangeErrors = {};

  if (!values.currentPassword) errors.currentPassword = "Enter your current password.";

  if (!values.newPassword) {
    errors.newPassword = "Enter a new password.";
  } else if (values.newPassword.length < MIN_PASSWORD_LENGTH) {
    errors.newPassword = `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
  } else if (values.newPassword === values.currentPassword) {
    errors.newPassword = "The new password must be different from the current one.";
  }

  if (!values.confirmPassword) {
    errors.confirmPassword = "Confirm the new password.";
  } else if (values.confirmPassword !== values.newPassword) {
    errors.confirmPassword = "The passwords do not match.";
  }

  return errors;
}
