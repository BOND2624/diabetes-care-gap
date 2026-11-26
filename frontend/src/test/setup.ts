import "@testing-library/jest-dom/vitest";
import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";
import { setAuthToken, setUnauthorizedHandler } from "../api/http";

// The default 1 second is too tight for multi-step flows on a busy machine or with coverage on.
configure({ asyncUtilTimeout: 4000 });

afterEach(() => {
  cleanup();
  // The token and handler are module-level, so reset them to keep tests independent.
  setAuthToken(null);
  setUnauthorizedHandler(null);
});
