import { act, renderHook, waitFor } from "@testing-library/react";
import { useAsync } from "./useAsync";

/** A promise the test resolves by hand, to control the order answers arrive in. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("useAsync", () => {
  it("starts loading and then holds the data", async () => {
    const load = vi.fn().mockResolvedValue("hello");

    const { result } = renderHook(() => useAsync(load));

    expect(result.current.state.status).toBe("loading");
    await waitFor(() => expect(result.current.state).toEqual({ status: "success", data: "hello" }));
  });

  it("holds the error when loading fails", async () => {
    const failure = new Error("boom");
    const load = vi.fn().mockRejectedValue(failure);

    const { result } = renderHook(() => useAsync(load));

    await waitFor(() => expect(result.current.state).toEqual({ status: "error", error: failure }));
  });

  it("reload shows the loading state again and then the new data", async () => {
    const load = vi.fn().mockResolvedValueOnce("first").mockResolvedValueOnce("second");
    const { result } = renderHook(() => useAsync(load));
    await waitFor(() => expect(result.current.state.status).toBe("success"));

    act(() => result.current.reload());

    expect(result.current.state.status).toBe("loading");
    await waitFor(() => expect(result.current.state).toEqual({ status: "success", data: "second" }));
  });

  it("refresh keeps the current data on screen while loading the new data", async () => {
    const second = deferred<string>();
    const load = vi.fn().mockResolvedValueOnce("first").mockReturnValueOnce(second.promise);
    const { result } = renderHook(() => useAsync(load));
    await waitFor(() => expect(result.current.state.status).toBe("success"));

    act(() => result.current.refresh());

    expect(result.current.state).toEqual({ status: "success", data: "first" });
    await act(async () => second.resolve("second"));
    expect(result.current.state).toEqual({ status: "success", data: "second" });
  });

  it("recovers from an error when reload succeeds", async () => {
    const load = vi.fn().mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce("back");
    const { result } = renderHook(() => useAsync(load));
    await waitFor(() => expect(result.current.state.status).toBe("error"));

    act(() => result.current.reload());

    await waitFor(() => expect(result.current.state).toEqual({ status: "success", data: "back" }));
  });

  it("runs again when the loader changes and ignores a slow answer from the old one", async () => {
    const slow = deferred<string>();
    const loadOld = () => slow.promise;
    const loadNew = () => Promise.resolve("new");

    const { result, rerender } = renderHook(({ load }) => useAsync(load), { initialProps: { load: loadOld } });
    rerender({ load: loadNew });
    await waitFor(() => expect(result.current.state).toEqual({ status: "success", data: "new" }));

    await act(async () => slow.resolve("old"));

    expect(result.current.state).toEqual({ status: "success", data: "new" });
  });
});
