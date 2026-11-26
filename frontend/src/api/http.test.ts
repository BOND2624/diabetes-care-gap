import { ApiError, request, setAuthToken, setUnauthorizedHandler, toQuery } from "./http";

const fetchMock = vi.fn();

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function lastRequestHeaders(): Record<string, string> {
  const init = fetchMock.mock.calls.at(-1)?.[1] as RequestInit;
  return init.headers as Record<string, string>;
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("request", () => {
  it("sends a JSON body to the /api/v1 base path", async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ok: true }));

    const result = await request<{ ok: boolean }>("POST", "/users", { name: "Sam" });

    expect(result).toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/users",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ name: "Sam" }) }),
    );
    expect(lastRequestHeaders()["Content-Type"]).toBe("application/json");
  });

  it("sends no body and no content type for a plain GET", async () => {
    fetchMock.mockResolvedValue(jsonResponse([]));

    await request("GET", "/users");

    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.body).toBeUndefined();
    expect(lastRequestHeaders()["Content-Type"]).toBeUndefined();
  });

  it("adds the bearer token only when one is set", async () => {
    // A Response body can be read once, so make a new one for every call.
    fetchMock.mockImplementation(() => Promise.resolve(jsonResponse({})));

    await request("GET", "/users");
    expect(lastRequestHeaders().Authorization).toBeUndefined();

    setAuthToken("abc123");
    await request("GET", "/users");
    expect(lastRequestHeaders().Authorization).toBe("Bearer abc123");
  });

  it("returns undefined for 204 No Content", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));

    await expect(request("POST", "/auth/change-password", {})).resolves.toBeUndefined();
  });

  it("throws an ApiError with the server's detail message", async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: "A user with this email already exists." }, 409));

    await expect(request("POST", "/users", {})).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      message: "A user with this email already exists.",
    });
  });

  it("does not show raw validation details from a 422", async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: [{ loc: ["body", "email"], msg: "bad" }] }, 422));

    await expect(request("POST", "/users", {})).rejects.toMatchObject({
      status: 422,
      message: "Some of the submitted values are not valid.",
    });
  });

  it("uses a generic message when the error body is not JSON", async () => {
    fetchMock.mockResolvedValue(new Response("<html>Bad gateway</html>", { status: 502 }));

    await expect(request("GET", "/users")).rejects.toMatchObject({
      status: 502,
      message: "The request failed (status 502).",
    });
  });

  it("turns a network failure into an ApiError with status 0", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));

    const error = await request("GET", "/users").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0, message: "Cannot reach the server. Check your connection and try again." });
  });

  it("calls the unauthorized handler when a signed-in request gets a 401", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    setAuthToken("expired-token");
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Token expired" }, 401));

    await expect(request("GET", "/users")).rejects.toMatchObject({ status: 401 });

    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("does not call the handler for a 401 when signed out (wrong password on login)", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Invalid email or password." }, 401));

    await expect(request("POST", "/auth/login", {})).rejects.toMatchObject({ status: 401 });

    expect(handler).not.toHaveBeenCalled();
  });
});

describe("toQuery", () => {
  it("builds a query string and skips empty values", () => {
    expect(toQuery({ userEmail: "a@b.co", action: "", dateFrom: undefined, dateTo: "2026-11-01" })).toBe(
      "?userEmail=a%40b.co&dateTo=2026-11-01",
    );
  });

  it("returns an empty string when nothing is set", () => {
    expect(toQuery({ a: "", b: undefined })).toBe("");
  });
});
