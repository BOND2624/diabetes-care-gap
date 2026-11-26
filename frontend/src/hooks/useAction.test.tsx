import { act, renderHook } from "@testing-library/react";
import { ApiError } from "../api/http";
import { useAction } from "./useAction";

describe("useAction", () => {
  it("returns the result and clears pending when the action works", async () => {
    const { result } = renderHook(() => useAction());

    let value: string | undefined;
    await act(async () => {
      value = await result.current.run(() => Promise.resolve("saved"));
    });

    expect(value).toBe("saved");
    expect(result.current.pending).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it("is pending while the action runs", async () => {
    const { result } = renderHook(() => useAction());
    let finish!: () => void;
    const slow = new Promise<void>((resolve) => {
      finish = resolve;
    });

    let running!: Promise<void | undefined>;
    act(() => {
      running = result.current.run(() => slow);
    });
    expect(result.current.pending).toBe(true);

    await act(async () => {
      finish();
      await running;
    });
    expect(result.current.pending).toBe(false);
  });

  it("returns undefined and keeps a readable error when the action fails", async () => {
    const { result } = renderHook(() => useAction());

    let value: unknown = "unset";
    await act(async () => {
      value = await result.current.run(() => Promise.reject(new ApiError(409, "Already exists.")));
    });

    expect(value).toBeUndefined();
    expect(result.current.error).toBe("Already exists.");
    expect(result.current.pending).toBe(false);
  });

  it("clears the old error when the next run starts", async () => {
    const { result } = renderHook(() => useAction());
    await act(async () => {
      await result.current.run(() => Promise.reject(new ApiError(500, "Failed.")));
    });
    expect(result.current.error).toBe("Failed.");

    await act(async () => {
      await result.current.run(() => Promise.resolve(1));
    });

    expect(result.current.error).toBeNull();
  });

  it("clearError removes the error", async () => {
    const { result } = renderHook(() => useAction());
    await act(async () => {
      await result.current.run(() => Promise.reject(new ApiError(500, "Failed.")));
    });

    act(() => result.current.clearError());

    expect(result.current.error).toBeNull();
  });
});
