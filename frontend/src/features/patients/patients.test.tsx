import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMockApi } from "../../api/mock/mockApi";
import type { Appointment } from "../../api/types";
import { renderApp } from "../../test/render";

describe("Patients", () => {
  it("searches by id and opens the record with call history", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/patients", role: "staff_coordinator" });

    await user.type(await screen.findByLabelText("MRN"), "MRN-001");
    await user.click(screen.getByRole("button", { name: "Search" }));
    await user.click(await screen.findByRole("link", { name: "MRN-001" }));

    const history = await screen.findByRole("region", { name: "Call history" });
    expect(within(history).getByText("Transportation")).toBeInTheDocument();
    expect(within(history).getByText("Appointment booked · identity verified")).toBeInTheDocument();
    expect(within(history).getByRole("link", { name: "Read the conversation" })).toHaveAttribute("href", "/conversations/cv-1");
  });

  it("searches by MRN only, not by name", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/patients", role: "staff_coordinator" });
    const box = await screen.findByLabelText("MRN");
    expect(box).toHaveAttribute("placeholder", "e.g. MRN-001");

    await user.type(box, "Alex");
    await user.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText(/No patient has this MRN/)).toBeInTheDocument();
  });

  it("masks contact details and blocks care-gap edits for staff", async () => {
    renderApp({ route: "/patients/MRN-002", role: "staff" });
    const details = await screen.findByRole("region", { name: "Patient details" });
    expect(details).toHaveTextContent("****-**-**");
    expect(details).toHaveTextContent("***-***-0002");
    expect(screen.queryByLabelText(/Status for/)).not.toBeInTheDocument();
  });

  it("shows the patient's calling window", async () => {
    renderApp({ route: "/patients/MRN-002", role: "staff" });
    const details = await screen.findByRole("region", { name: "Patient details" });
    expect(details).toHaveTextContent("Calling window12:00 – 16:00");
  });

  it("says when a patient has no calling-window preference", async () => {
    renderApp({ route: "/patients/MRN-004", role: "staff" });
    const details = await screen.findByRole("region", { name: "Patient details" });
    expect(details).toHaveTextContent("Calling windowNo preference (campaign hours)");
  });

  it("shows the phone number read-only, even to the Admin (it comes from the source data)", async () => {
    renderApp({ route: "/patients/MRN-002", role: "admin" });
    const details = await screen.findByRole("region", { name: "Patient details" });
    expect(within(details).getByText("+15550000002")).toBeInTheDocument();
    expect(within(details).queryByRole("button")).not.toBeInTheDocument();
    expect(within(details).queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("keeps current campaigns and appointments apart from completed ones", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    api.listPatientCampaigns = async () => [
      { campaignId: "c-1", campaignName: "Overdue HbA1c Test Outreach", campaignStatus: "running", eligibilityStatus: "eligible", workflowStatus: "open" },
      { campaignId: "c-old", campaignName: "Retinal Examination Outreach", campaignStatus: "completed", eligibilityStatus: "eligible", workflowStatus: "closed" },
    ];
    const current: Appointment = {
      id: "ap-1",
      memberId: "c-1-m1",
      careGapId: "g-1",
      patientToken: "MRN-001",
      patientName: "Alex Lee",
      campaignId: "c-1",
      campaignName: "Overdue HbA1c Test Outreach",
      careGapCode: "A1c",
      start: "2026-12-03T15:30:00.000Z",
      visitMode: "in_person",
      status: "booked",
      confirmationId: "CONF-MOCK01",
      bookedInConversationId: null,
      reminderSentAt: null,
      reminderChannel: null,
    };
    api.listAppointments = async () => [
      current,
      { ...current, id: "ap-old", campaignId: "c-old", campaignName: "Retinal Examination Outreach", status: "completed", confirmationId: "CONF-OLD01" },
    ];
    renderApp({ route: "/patients/MRN-001", role: "admin", api });

    // No separate "Past records" section: each card keeps its own past dropdown.
    expect(screen.queryByRole("region", { name: "Past records" })).not.toBeInTheDocument();

    const campaignsCard = await screen.findByRole("region", { name: "Campaigns" });
    const pastCampaigns = within(campaignsCard).getByRole("group", { name: "Past campaigns" });
    // Current campaigns on the left, the past dropdown beside them on the right.
    const currentList = campaignsCard.querySelector(".card-split > div > ul")!;
    expect(pastCampaigns.parentElement).toBe(currentList.parentElement!.parentElement);
    expect(within(currentList as HTMLElement).getByRole("link", { name: "Overdue HbA1c Test Outreach" })).toBeInTheDocument();
    expect(within(currentList as HTMLElement).queryByText("Retinal Examination Outreach")).not.toBeInTheDocument();
    expect(pastCampaigns).not.toHaveAttribute("open");
    await user.click(within(pastCampaigns).getByText("Past campaigns (1)"));
    expect(pastCampaigns).toHaveAttribute("open");
    expect(within(pastCampaigns).getByRole("link", { name: "Retinal Examination Outreach" })).toHaveAttribute("href", "/campaigns/c-old");

    const appointmentsCard = screen.getByRole("region", { name: "Appointments" });
    expect(within(appointmentsCard).getByText("CONF-MOCK01")).toBeInTheDocument();
    const pastAppointments = within(appointmentsCard).getByRole("group", { name: "Past appointments" });
    expect(pastAppointments).not.toHaveAttribute("open");
    await user.click(within(pastAppointments).getByText("Past appointments (1)"));
    expect(pastAppointments).toHaveAttribute("open");
    const table = within(pastAppointments).getByRole("table", { name: "Past appointments" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "Test",
      "Date and time",
      "Result",
      "How it was booked",
    ]);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(1); // the current visit is not in the history
    expect(rows[0]).toHaveTextContent("HbA1c");
    expect(rows[0]).not.toHaveTextContent(/Dr\. Chen|Northside Primary Care/); // no clinic name
    expect(rows[0]).toHaveTextContent("Attended");
    expect(rows[0]).toHaveTextContent("By a staff member");
    // The internal confirmation code and the campaign name are left out (the campaign is in its own dropdown).
    expect(pastAppointments).not.toHaveTextContent("CONF-");
    expect(pastAppointments).not.toHaveTextContent("Retinal Examination Outreach");
  });

  it("says so when a patient has no past campaigns or appointments yet", async () => {
    renderApp({ route: "/patients/MRN-002", role: "staff" });
    const pastCampaigns = await screen.findByRole("group", { name: "Past campaigns" });
    expect(pastCampaigns).toHaveTextContent("Past campaigns (0)");
    expect(pastCampaigns).toHaveTextContent("No past campaigns yet.");
    const pastAppointments = screen.getByRole("group", { name: "Past appointments" });
    expect(pastAppointments).toHaveTextContent("Past appointments (0)");
    expect(pastAppointments).toHaveTextContent("No past appointments yet.");
  });

  it("lets a coordinator change a care gap's status", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/patients/MRN-002", role: "staff_coordinator" });
    const select = await screen.findByLabelText("Status for Retinal examination");
    await user.selectOptions(select, "closed");
    expect(await screen.findByLabelText("Status for Retinal examination")).toHaveValue("closed");
  });
});
