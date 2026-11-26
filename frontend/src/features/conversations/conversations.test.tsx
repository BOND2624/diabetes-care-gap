import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../../test/render";

describe("Conversations", () => {
  it("lists calls and shows a transcript with safety flags and findings", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/conversations", role: "staff" });

    const row = await screen.findByRole("row", { name: /MRN-003/ });
    await user.click(within(row).getAllByRole("link")[0]!);

    const transcript = await screen.findByRole("region", { name: "Transcript" });
    expect(within(transcript).getByText("Safety: Medication request")).toBeInTheDocument();
    const findings = screen.getByRole("region", { name: "Findings" });
    expect(within(findings).getByText("Clinical question escalated")).toBeInTheDocument();
    expect(within(findings).getByText("Headline")).toBeInTheDocument();
    const summary = screen.getByRole("region", { name: "Conversation summary" });
    expect(summary).toHaveTextContent("(estimated: test model, not measured)");
  });
});
