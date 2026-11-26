import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Banner } from "./Banner";
import { EmptyState } from "./EmptyState";
import { LoadingState } from "./LoadingState";
import { Pagination } from "./Pagination";
import { StatusBadge } from "./StatusBadge";

describe("Banner", () => {
  it.each(["warning", "error"] as const)("interrupts screen readers for %s", (variant) => {
    render(<Banner variant={variant}>Careful</Banner>);

    expect(screen.getByRole("alert")).toHaveTextContent("Careful");
  });

  it.each(["info", "success"] as const)("is polite for %s", (variant) => {
    render(<Banner variant={variant}>Done</Banner>);

    expect(screen.getByRole("status")).toHaveTextContent("Done");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("StatusBadge", () => {
  it("writes the status out in words", () => {
    render(<StatusBadge value="appointment_scheduled" />);

    expect(screen.getByText("Appointment scheduled")).toBeInTheDocument();
  });

  it("adds a class named after the status for colour", () => {
    render(<StatusBadge value="sent_back" />);

    expect(screen.getByText("Sent back")).toHaveClass("badge-sent_back");
  });
});

describe("LoadingState and EmptyState", () => {
  it("announces loading", () => {
    render(<LoadingState label="Loading users" />);

    expect(screen.getByRole("status")).toHaveTextContent("Loading users");
  });

  it("shows the empty title and message", () => {
    render(<EmptyState title="No users" message="Create the first one." />);

    expect(screen.getByRole("heading", { name: "No users" })).toBeInTheDocument();
    expect(screen.getByText("Create the first one.")).toBeInTheDocument();
  });
});

describe("Pagination", () => {
  it("renders nothing when everything fits on one page", () => {
    const { container } = render(<Pagination page={1} pageSize={25} totalItems={25} onPageChange={vi.fn()} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("shows the page and disables Previous on the first page", () => {
    render(<Pagination page={1} pageSize={25} totalItems={40} onPageChange={vi.fn()} />);

    expect(screen.getByText("Page 1 of 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
  });

  it("disables Next on the last page", () => {
    render(<Pagination page={2} pageSize={25} totalItems={40} onPageChange={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("reports the page the user asks for", async () => {
    const onPageChange = vi.fn();
    render(<Pagination page={2} pageSize={10} totalItems={30} onPageChange={onPageChange} />);

    await userEvent.click(screen.getByRole("button", { name: "Previous" }));
    await userEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(onPageChange).toHaveBeenNthCalledWith(1, 1);
    expect(onPageChange).toHaveBeenNthCalledWith(2, 3);
  });
});
