import { ApiError } from "../api/http";
import { errorMessage } from "./errors";

describe("errorMessage", () => {
  it("uses the message of an API error", () => {
    expect(errorMessage(new ApiError(409, "A user with this email already exists."))).toBe(
      "A user with this email already exists.",
    );
  });

  it("replaces a 403 with a plain permission message", () => {
    expect(errorMessage(new ApiError(403, "Forbidden"))).toBe("You do not have permission to do this.");
  });

  it("keeps a specific 403 message, such as a disabled account", () => {
    expect(errorMessage(new ApiError(403, "This account is disabled. Contact an administrator."))).toBe(
      "This account is disabled. Contact an administrator.",
    );
  });

  it("replaces a 403 that only carries a generic status text", () => {
    expect(errorMessage(new ApiError(403, "The request failed (status 403)."))).toBe(
      "You do not have permission to do this.",
    );
  });

  it("does not expose the text of unexpected errors", () => {
    expect(errorMessage(new Error("TypeError: x is undefined at line 12"))).toBe(
      "Something went wrong. Please try again.",
    );
    expect(errorMessage("a string")).toBe("Something went wrong. Please try again.");
  });
});
