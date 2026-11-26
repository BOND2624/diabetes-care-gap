import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError } from "../api/http";
import type { AsyncState } from "../hooks/useAsync";
import { AsyncView } from "./AsyncView";

function renderView(state: AsyncState<string[]>, onRetry = vi.fn()) {
  render(
    <AsyncView
      state={state}
      onRetry={onRetry}
      isEmpty={(items) => items.length === 0}
      emptyTitle="No items"
      emptyMessage="Nothing to show yet."
      loadingLabel="Loading items"
    >
      {(items) => <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>}
    </AsyncView>,
  );
  return { onRetry };
}

describe("AsyncView", () => {
  it("announces loading with the given label", () => {
    renderView({ status: "loading" });

    expect(screen.getByRole("status")).toHaveTextContent("Loading items");
  });

  it("shows the data when loaded", () => {
    renderView({ status: "success", data: ["one", "two"] });

    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("shows the empty state instead of the children when there is no data", () => {
    renderView({ status: "success", data: [] });

    expect(screen.getByRole("heading", { name: "No items" })).toBeInTheDocument();
    expect(screen.getByText("Nothing to show yet.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("shows a readable error and a Try again button that calls onRetry", async () => {
    const { onRetry } = renderView({ status: "error", error: new ApiError(500, "The server had a problem.") });

    expect(screen.getByRole("alert")).toHaveTextContent("The server had a problem.");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("shows a permission message for a 403", () => {
    renderView({ status: "error", error: new ApiError(403, "Forbidden") });

    expect(screen.getByRole("alert")).toHaveTextContent("You do not have permission to do this.");
  });

  it("never shows the text of an unexpected error", () => {
    renderView({ status: "error", error: new Error("secret stack trace") });

    expect(screen.getByRole("alert")).not.toHaveTextContent("secret stack trace");
  });
});
