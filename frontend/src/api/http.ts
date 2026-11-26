/** Low-level fetch wrapper: base URL, bearer token, and one error type for every failure. */

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

// The token lives only in memory (never localStorage), so a page refresh signs the user out.
let authToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

export function getAuthToken(): string | null {
  return authToken;
}

/** Called when the server rejects a signed-in user's token (expired or disabled). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function toQuery(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value);
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (typeof body === "object" && body !== null) {
      // Our backend always answers { error: "code", message: "text" } (app/core/errors.py).
      const { error, message } = body as { error?: unknown; message?: unknown };
      if (error === "validation_error") return "Some of the submitted values are not valid.";
      if (typeof message === "string" && message) return message;
      // Plain FastAPI sends { detail: "text" }; validation errors send a list, not shown raw.
      if ("detail" in body) {
        const detail = (body as { detail: unknown }).detail;
        if (typeof detail === "string") return detail;
        return "Some of the submitted values are not valid.";
      }
    }
  } catch {
    // Body was empty or not JSON; use the generic message below.
  }
  return `The request failed (status ${response.status}).`;
}

async function send(method: string, path: string, accept: string, body?: unknown): Promise<Response> {
  const baseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "/api/v1";
  const headers: Record<string, string> = { Accept: accept };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (authToken) headers.Authorization = `Bearer ${authToken}`;

  let response: Response;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }

  // A 401 on login just means wrong credentials, so only react when we hold a token.
  if (response.status === 401 && authToken) unauthorizedHandler?.();
  if (!response.ok) throw new ApiError(response.status, await readErrorMessage(response));
  return response;
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, "application/json", body);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** A GET for a file (CSV and the like), with the same sign-in and errors as `request`. */
export async function requestFile(path: string, accept: string): Promise<Blob> {
  const response = await send("GET", path, accept);
  return response.blob();
}
