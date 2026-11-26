import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Tabs } from "./Tabs";

function Example() {
  const [active, setActive] = useState("a");
  return (
    <Tabs
      label="Sections"
      tabs={[
        { id: "a", label: "Alpha", count: 3 },
        { id: "b", label: "Beta" },
        { id: "c", label: "Gamma" },
      ]}
      activeId={active}
      onChange={setActive}
    >
      <p>Content of {active}</p>
    </Tabs>
  );
}

describe("Tabs", () => {
  it("exposes a tablist with the active tab selected", () => {
    render(<Example />);

    expect(screen.getByRole("tablist", { name: "Sections" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Alpha/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Beta" })).toHaveAttribute("aria-selected", "false");
  });

  it("shows a count next to the label when given", () => {
    render(<Example />);

    expect(screen.getByRole("tab", { name: "Alpha 3" })).toBeInTheDocument();
  });

  it("links the panel to the active tab", () => {
    render(<Example />);

    expect(screen.getByRole("tabpanel")).toHaveAccessibleName("Alpha 3");
    expect(screen.getByRole("tabpanel")).toHaveTextContent("Content of a");
  });

  it("switches the content when a tab is clicked", async () => {
    render(<Example />);

    await userEvent.click(screen.getByRole("tab", { name: "Beta" }));

    expect(screen.getByRole("tabpanel")).toHaveTextContent("Content of b");
    expect(screen.getByRole("tab", { name: "Beta" })).toHaveAttribute("aria-selected", "true");
  });

  it("moves with the arrow keys and wraps around", async () => {
    render(<Example />);
    screen.getByRole("tab", { name: /Alpha/ }).focus();

    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Beta" })).toHaveFocus();
    expect(screen.getByRole("tabpanel")).toHaveTextContent("Content of b");

    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "Gamma" })).toHaveFocus();
  });

  it("lets only the active tab take part in the tab order", () => {
    render(<Example />);

    expect(screen.getByRole("tab", { name: /Alpha/ })).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "Beta" })).toHaveAttribute("tabindex", "-1");
  });
});
