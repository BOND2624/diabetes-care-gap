import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { runMockCall } from "../../api/mock/mockCall";
import { createMockApi } from "../../api/mock/mockApi";
import type { Patient, Slot } from "../../api/types";
import { menuLinks } from "../../test/helpers";
import { renderApp } from "../../test/render";

const PATIENT: Patient = {
  id: "MRN-001",
  firstName: "Alex",
  lastName: "Lee",
  fullName: "Alex Lee",
  hospital: "Northside Medical Center",
  phoneNumber: "+15550000001",
  dateOfBirth: "1951-02-11",
  zipCode: "10452",
  preferredLanguage: "en",
  contactPreference: "voice",
  inDiabetesProgram: true,
  callingWindowStart: null,
  callingWindowEnd: null,
};
const SLOTS: Slot[] = [
  { id: "s-a", date: "2030-01-08", startTime: "09:00", endTime: "09:30", service: "primary_care", status: "available" },
  { id: "s-b", date: "2030-01-09", startTime: "14:00", endTime: "14:30", service: "primary_care", status: "available" },
];

describe("The scripted mock agent", () => {
  it("offers the next two dates with how busy each is, then times, and books only after Confirm", () => {
    const lines = ["yes this is me", "1951-02-11 and 10452", "yes"];
    const offered = runMockCall(PATIENT, "HbA1c test", SLOTS, lines);
    expect(offered.turns[0]).toMatchObject({ speaker: "agent" });
    expect(offered.verified).toBe(true);
    expect(offered.turns.at(-1)?.text).toBe(
      "The next days with free times are Tuesday 8 January (just one time left) or Wednesday 9 January (just one time left). Which day works for you?",
    );
    expect(offered.turns.at(-1)?.text).not.toMatch(/morning|afternoon/);
    expect(offered.choices.map((choice) => choice.label)).toEqual(["8 Jan: 1 slot", "9 Jan: 1 slot"]);

    const times = runMockCall(PATIENT, "HbA1c test", SLOTS, [...lines, "9 January"]);
    expect(times.choices.map((choice) => choice.label)).toEqual(["2:00 PM"]);
    const confirm = runMockCall(PATIENT, "HbA1c test", SLOTS, [...lines, "9 January", "2:00 PM"]);
    expect(confirm.turns.at(-1)?.text).toBe("You selected 9 January at 2:00 PM. Shall I confirm this booking?");
    expect(confirm.choices.map((choice) => choice.label)).toEqual(["Confirm Booking", "Choose Another Slot"]);
    expect(confirm.bookedSlot).toBeNull();

    const booked = runMockCall(PATIENT, "HbA1c test", SLOTS, [...lines, "9 January", "2:00 PM", "Yes, confirm the booking"]);
    expect(booked).toMatchObject({ ended: true, outcomeStatus: "appointment_scheduled" });
    expect(booked.bookedSlot?.id).toBe("s-b");

    const again = runMockCall(PATIENT, "HbA1c test", SLOTS, [...lines, "9 January", "2:00 PM", "Choose another slot"]);
    expect(again.choices.map((choice) => choice.kind)).toEqual(["date", "date"]);
  });

  it("ends with a callback when the patient asks for one", () => {
    const result = runMockCall(PATIENT, "HbA1c test", SLOTS, ["yes", "call me later"]);
    expect(result).toMatchObject({ ended: true, outcomeStatus: "callback_requested" });
  });
});

describe("Chat", () => {
  it("is in the menu after Appointments, for whoever runs campaigns", async () => {
    renderApp({ route: "/dashboard", role: "campaign_coordinator" });
    await screen.findByRole("heading", { name: "Dashboard", level: 1 });
    const links = menuLinks();
    expect(links.indexOf("Chat")).toBe(links.indexOf("Appointments") + 1);
    expect(links).not.toContain("Patient call");
  });

  it("gives staff no campaign patient list, only the thread of a Worklist item they open", async () => {
    renderApp({ route: "/chat", role: "staff" });
    expect(await screen.findByText("Use Start Chat on a Worklist item to talk with its patient.")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Choose a campaign" })).not.toBeInTheDocument();
  });

  it("opens the patient's thread straight from a Worklist item (Open Chat)", async () => {
    renderApp({ route: "/chat?campaign=c-1&member=c-1-m3&item=w-1", role: "staff" });
    const thread = await screen.findByRole("region", { name: "Conversation" });
    expect(await within(thread).findByRole("button", { name: /Start (a new |another )?conversation/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to the Worklist item/ })).toHaveAttribute("href", "/worklist?item=w-1");
    expect(screen.queryByRole("region", { name: "Patients" })).not.toBeInTheDocument();
  });

  it("from a Worklist item it is one chat: the earlier conversation stays open above the new one", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/chat?campaign=c-1&member=c-1-m3&item=w-1&start=1", role: "staff_coordinator" });
    const live = await screen.findByRole("list", { name: "Live conversation" });
    await vi.waitFor(() => expect(within(live).getAllByText("Agent").length).toBeGreaterThan(0));
    const firstLine = within(live).getAllByText("Agent")[0]!.nextSibling!.textContent!;
    await user.click(screen.getByRole("button", { name: "Hang up" }));
    await user.click(await screen.findByRole("button", { name: "Start another conversation" }));

    // The first conversation's lines are in the same window, with a divider, not folded away.
    await vi.waitFor(() => {
      const window = screen.getByRole("list", { name: "Live conversation" });
      expect(within(window).getAllByRole("separator").length).toBeGreaterThan(0);
      expect(within(window).getAllByText(firstLine).length).toBeGreaterThan(0);
      expect(within(window).getAllByText("Agent").length).toBeGreaterThan(1);
    });
    expect(screen.queryByLabelText("Earlier conversations")).not.toBeInTheDocument();
  });

  it("opens the linked thread for a campaign coordinator too, with the campaign chosen", async () => {
    renderApp({ route: "/chat?campaign=c-1&member=c-1-m3", role: "campaign_coordinator" });
    const thread = await screen.findByRole("region", { name: "Conversation" });
    expect(await within(thread).findByRole("button", { name: /Start (a new |another )?conversation/ })).toBeInTheDocument();
    expect(screen.getByLabelText("Campaign")).toHaveValue("c-1");
  });

  it("replaces the old Patient call address", async () => {
    renderApp({ route: "/patient-call", role: "campaign_coordinator" });
    expect(await screen.findByRole("heading", { name: "Chat", level: 1 })).toBeInTheDocument();
  });

  async function openThread(api = createMockApi()) {
    const user = userEvent.setup();
    renderApp({ route: "/chat", role: "campaign_coordinator", api });
    const form = await screen.findByRole("form", { name: "Choose a campaign" });
    await within(form).findByRole("option", { name: "Overdue HbA1c Test Outreach" });
    await user.selectOptions(within(form).getByLabelText("Campaign"), "c-1");
    const patients = await screen.findByRole("region", { name: "Patients" });
    const [first] = await within(patients).findAllByRole("button");
    await user.click(first!);
    return { user, api };
  }

  it("lists the campaign's patients and opens one thread per patient", async () => {
    await openThread();
    const thread = await screen.findByRole("region", { name: "Conversation" });
    expect(await within(thread).findByRole("button", { name: /Start (a new |another )?conversation/ })).toBeInTheDocument();
    expect(within(thread).getByText(/For the identity check, give the date of birth/)).toBeInTheDocument();
    const system = screen.getByRole("complementary", { name: "What the system recorded" });
    expect(within(system).getByText("In the system now")).toBeInTheDocument();
  });

  it("starts a conversation, answers each message and shows the outcome everywhere", async () => {
    const { user, api } = await openThread();
    const thread = await screen.findByRole("region", { name: "Conversation" });
    await user.click(await within(thread).findByRole("button", { name: /Start (a new |another )?conversation/ }));
    expect(await within(thread).findByText(/virtual assistant/)).toBeInTheDocument();

    await user.type(within(thread).getByLabelText("What the patient says"), "yes this is me");
    await user.click(within(thread).getByRole("button", { name: /Send/ }));
    const transcript = within(thread).getByRole("list", { name: "Live conversation" });
    expect(await within(transcript).findByText("yes this is me")).toBeInTheDocument();

    await user.type(within(thread).getByLabelText("What the patient says"), "call me later");
    await user.click(within(thread).getByRole("button", { name: /Send/ }));
    // Ended: the transcript stays, read-only, with the result and where to go next.
    const done = await within(thread).findByRole("status", { name: "Conversation completed" });
    expect(done).toHaveTextContent("Callback scheduled");
    expect(done).toHaveTextContent(/Assigned toSam Staff \(Staff/);
    expect(within(done).getByRole("link", { name: "Open Worklist Item" })).toHaveAttribute(
      "href",
      expect.stringMatching(/^\/worklist\?item=/),
    );
    expect(within(done).getByRole("link", { name: "Return to Campaign" })).toHaveAttribute("href", "/campaigns/c-1");
    // The patient list stays on the left: no "Select Another Patient" button.
    expect(within(done).queryByRole("button", { name: "Select Another Patient" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Patients" })).toBeInTheDocument();
    const completed = within(thread).getByRole("list", { name: "Completed conversation" });
    expect(within(completed).getByText("call me later")).toBeInTheDocument();
    expect(within(thread).getByLabelText("What the patient says")).toBeDisabled();
    expect(within(thread).queryByRole("button", { name: /Send/ })).not.toBeInTheDocument();
    // Saved like a call, and in Conversations.
    const conversations = await api.listConversations({ page: 1 } as never);
    expect(conversations.items[0]?.channel).toBe("chat");
  });

  it("opens only that patient's thread from a Worklist item, even for a campaign coordinator", async () => {
    renderApp({ route: "/chat?campaign=c-1&member=c-1-m3&item=w-1", role: "campaign_coordinator" });
    const thread = await screen.findByRole("region", { name: "Conversation" });
    expect(await within(thread).findByRole("button", { name: /Start (a new |another )?conversation/ })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Patients" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to the Worklist item/ })).toBeInTheDocument();
  });

  it("hangs up on request and keeps the ended conversation visible", async () => {
    const { user } = await openThread();
    const thread = await screen.findByRole("region", { name: "Conversation" });
    await user.click(await within(thread).findByRole("button", { name: /Start (a new |another )?conversation/ }));
    await user.click(await within(thread).findByRole("button", { name: "Hang up" }));
    expect(await within(thread).findByRole("status", { name: "Conversation completed" })).toBeInTheDocument();
    expect(within(thread).getByRole("button", { name: "Start another conversation" })).toBeInTheDocument();
  });
});
