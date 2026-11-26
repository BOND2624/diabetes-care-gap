import { render, screen, within } from "@testing-library/react";
import { BarList } from "./BarList";

describe("BarList", () => {
  it("lists each label with its count as text", () => {
    render(
      <BarList
        title="Barriers"
        items={[
          { label: "Cost", count: 41 },
          { label: "Scheduling", count: 77 },
        ]}
      />,
    );

    const region = screen.getByRole("region", { name: "Barriers" });
    const rows = within(region).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Cost");
    expect(rows[0]).toHaveTextContent("41");
  });

  it("sizes the bars against the largest count", () => {
    const { container } = render(
      <BarList title="Funnel" items={[{ label: "A", count: 50 }, { label: "B", count: 100 }]} />,
    );

    const fills = container.querySelectorAll<HTMLElement>(".bar-fill");
    expect(fills[0]?.style.width).toBe("50%");
    expect(fills[1]?.style.width).toBe("100%");
  });

  it("shows a message instead of an empty list", () => {
    render(<BarList title="Escalations" items={[]} />);

    expect(screen.getByText("No data for the selected filters.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("copes with all counts being zero", () => {
    const { container } = render(<BarList title="Zero" items={[{ label: "A", count: 0 }]} />);

    expect(container.querySelector<HTMLElement>(".bar-fill")?.style.width).toBe("0%");
  });
});
