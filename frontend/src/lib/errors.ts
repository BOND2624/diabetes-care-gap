import { ApiError } from "../api/http";

/** Servers often answer a refused action with just "Forbidden"; that is not helpful to read. */
function isBareForbidden(error: ApiError): boolean {
  return error.message === "Forbidden" || error.message.startsWith("The request failed");
}

/** Turns any thrown value into a sentence that is safe to show a user. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    // A specific 403 message (for example "This account is disabled") is kept; a bare one is replaced.
    if (error.status === 403 && isBareForbidden(error)) return "You do not have permission to do this.";
    return error.message;
  }
  return "Something went wrong. Please try again.";
}
