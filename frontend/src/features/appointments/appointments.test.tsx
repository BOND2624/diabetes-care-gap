import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMockApi } from "../../api/mock/mockApi";
import type { Appointment, ScheduledCall, Slot } from "../../api/types";
import { renderApp } from "../../test/render";

function slot(
  id: string,
  date: string,
  startTime: string,
  service: string,
  status: Slot["status"],
  booking?: { patientToken: string; bookedBy: "voice_agent" | "staff"; careGapCode: string },
): Slot {
  return {
    id,
    date,
    startTime,
    endTime: `${startTime.slice(0, 2)}:30`,
    service,
    status,
    patientToken: booking?.patientToken ?? null,
    bookedBy: booking?.bookedBy ?? null,
    careGapCode: booking?.careGapCode ?? null,
  };
}

/** A week far ahead (Mon 7 – Fri 11 January 2030) in the one hospital. */
const WEEK: Slot[] = [
  slot("a", "2030-01-07", "09:00", "primary_care", "available"),
  slot("b", "2030-01-07", "10:00", "primary_care", "booked", { patientToken: "MRN-031", bookedBy: "staff", careGapCode: "A1c" }),
  slot("c", "2030-01-08", "14:00", "primary_care", "reserved"),
  slot("d", "2030-01-08", "09:00", "primary_care", "booked", { patientToken: "MRN-012", bookedBy: "voice_agent", careGapCode: "Eye" }),
];

async function openCalendarAt(day: string, slots: Slot[] = WEEK) {
  const user = userEvent.setup();
  const api = createMockApi();
  const asked: Parameters<typeof api.listSlots>[0][] = [];
  api.listSlots = (filters) => {
    asked.push(filters);
    return Promise.resolve(slots.filter((row) => row.date >= filters.fromDate && row.date <= filters.toDate));
  };
  renderApp({ route: "/appointments", role: "staff", api });
  await user.click(await screen.findByRole("tab", { name: "Slot calendar" }));
  const calendar = await screen.findByRole("region", { name: "Slot calendar" });
  await user.click(within(calendar).getByRole("button", { name: "Week" }));
  fireEvent.change(within(calendar).getByLabelText("Date"), { target: { value: day } });
  return { user, calendar, asked };
}

describe("Appointments", () => {
  it("lets a coordinator record that the patient attended, once the visit time has come", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const real = api.listAppointments;
    // A visit whose time has passed (the mock API's own rule is tested in mockApi.test.ts).
    let status: Appointment["status"] = "booked";
    api.listAppointments = async (filters) =>
      (await real({})).map((row) => ({ ...row, start: "2026-01-05T15:30:00.000Z", status })).filter(
        (row) => !filters.status || row.status === filters.status,
      );
    api.setAppointmentStatus = async (id, next) => {
      status = next;
      const [row] = await api.listAppointments({});
      return { ...row!, id };
    };
    renderApp({ route: "/appointments", role: "staff_coordinator", api });

    const row = await screen.findByRole("row", { name: /CONF-MOCK01/ });
    expect(await within(row).findByText("HbA1c test")).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Attended CONF-MOCK01" }));
    expect(await screen.findByText("CONF-MOCK01 marked completed.")).toBeInTheDocument();
  });

  it("does not offer Attended or No-show before the visit time", async () => {
    const api = createMockApi();
    const real = api.listAppointments;
    api.listAppointments = async (filters) =>
      (await real(filters)).map((row) => ({ ...row, start: "2099-01-05T15:30:00.000Z" }));
    renderApp({ route: "/appointments", role: "staff_coordinator", api });
    const row = await screen.findByRole("row", { name: /CONF-MOCK01/ });
    expect(within(row).queryByRole("button", { name: /Attended/ })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /No-show/ })).not.toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Cancel CONF-MOCK01" })).toBeInTheDocument();
    expect(row).toHaveTextContent("Attended or no-show after the visit time.");
  });

  it("asks before cancelling a visit, and Keep it leaves it booked", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/appointments", role: "staff_coordinator" });
    const row = await screen.findByRole("row", { name: /CONF-MOCK01/ });

    await user.click(within(row).getByRole("button", { name: "Cancel CONF-MOCK01" }));
    const confirm = within(row).getByRole("group", { name: "Confirm cancelling CONF-MOCK01" });
    expect(confirm).toHaveTextContent("The time is freed for others and the care gap reopens.");
    await user.click(within(confirm).getByRole("button", { name: "Keep it" }));
    expect(within(row).getByRole("button", { name: "Cancel CONF-MOCK01" })).toBeInTheDocument();

    await user.click(within(row).getByRole("button", { name: "Cancel CONF-MOCK01" }));
    await user.click(within(row).getByRole("button", { name: "Yes, cancel the visit" }));
    expect(await screen.findByText("CONF-MOCK01 marked cancelled.")).toBeInTheDocument();
  });

  it("lists visits by patient, care gap, date, time, mode, status and confirmation, with no clinic name", async () => {
    renderApp({ route: "/appointments", role: "staff_coordinator" });
    const table = await screen.findByRole("table", { name: "Appointments" });
    const headers = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(headers).toEqual([
      "Patient Name",
      "MRN",
      "Care Gap",
      "Appointment Date",
      "Appointment Time",
      "Visit Mode",
      "Status",
      "Confirmation ID",
      "Actions",
    ]);
    const row = await screen.findByRole("row", { name: /CONF-MOCK01/ });
    expect(row).toHaveTextContent("3 December 2026");
    expect(row).toHaveTextContent("In person");
    expect(row).not.toHaveTextContent(/Northside|Dr\. Chen|Clinic/);
    // Booked by the voice agent during call cv-1.
    expect(within(row).getByRole("link", { name: "Booked by the agent" })).toHaveAttribute("href", "/conversations/cv-1");
  });

  it("filters visits by the chosen care gap", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const asked: (string | undefined)[] = [];
    const real = api.listAppointments;
    api.listAppointments = (filters) => {
      asked.push(filters.careGapCode);
      return real(filters);
    };
    renderApp({ route: "/appointments", role: "staff_coordinator", api });
    await screen.findByRole("row", { name: /CONF-MOCK01/ }); // an HbA1c visit

    const careGap = await screen.findByRole("combobox", { name: "Care Gap" });
    await within(careGap).findByRole("option", { name: "Retinal examination" });
    await user.selectOptions(careGap, "Eye");
    expect(await screen.findByText("No appointments for this care gap with this status.")).toBeInTheDocument();
    expect(asked.at(-1)).toBe("Eye");
    await user.selectOptions(careGap, "A1c");
    expect(await screen.findByRole("row", { name: /CONF-MOCK01/ })).toBeInTheDocument();
  });

  it("shows staff the list without actions", async () => {
    renderApp({ route: "/appointments", role: "staff" });
    const row = await screen.findByRole("row", { name: /CONF-MOCK01/ });
    expect(within(row).queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("Slot calendar", () => {
  it("shows the hospital's week: one block per slot, booked ones with the patient and who booked", async () => {
    // Any day of the week opens that whole week, Monday to Sunday.
    const { calendar, asked } = await openCalendarAt("2030-01-09");
    await within(calendar).findByRole("table", { name: "Slots by time and day" });
    expect(asked.at(-1)).toEqual({ fromDate: "2030-01-07", toDate: "2030-01-13" });
    // No clinic name: one hospital, filtered by care gap instead.
    expect(within(calendar).queryByText("Northside Primary Care")).not.toBeInTheDocument();

    // Mon 09:00 free, Tue 09:00 booked by the agent for MRN-012, Mon 10:00 by staff, Tue 14:00 held.
    expect(calendar.querySelector("dl.stat-tiles")).toHaveTextContent("Free1Being booked1Booked2Passed0");
    const nine = within(calendar).getByRole("row", { name: /^09:00/ });
    const [monday, tuesday] = within(nine).getAllByRole("cell"); // the time is a row header
    expect(monday).toHaveTextContent("Free");
    // The test that was booked, and a small agent icon (not the words "Voice agent").
    await vi.waitFor(() => expect(tuesday).toHaveTextContent("Retinal examinationBooked by the voice agentMRN-012"));
    expect(tuesday!.querySelector(".slot-agent svg")).not.toBeNull();
    expect(within(tuesday!).getByRole("link", { name: "MRN-012" })).toHaveAttribute("href", "/patients/MRN-012");
  });

  it("shows each care gap's own slot side by side at the same time, and the dropdown keeps one", async () => {
    const user = userEvent.setup();
    const both = [
      slot("lab", "2030-01-07", "09:00", "hba1c_lab", "booked", { patientToken: "MRN-031", bookedBy: "staff", careGapCode: "A1c" }),
      { ...slot("eye", "2030-01-07", "09:00", "eye_exam", "available"), serviceLabel: "Retinal examination" },
    ];
    const { calendar, asked } = await openCalendarAt("2030-01-07", both);
    const nine = await within(calendar).findByRole("row", { name: /^09:00/ });
    // Monday 09:00: an HbA1c visit and a free eye-exam slot, at the same time in the one hospital.
    const monday = within(nine).getAllByRole("cell")[0]!;
    await vi.waitFor(() => expect(monday).toHaveTextContent("HbA1c testMRN-031"));
    expect(monday).toHaveTextContent("FreeRetinal examination");

    const careGap = screen.getByRole("combobox", { name: "Care Gap" });
    await within(careGap).findByRole("option", { name: "HbA1c test" });
    await user.selectOptions(careGap, "A1c");
    // The backend then returns that care gap's own slots only.
    await vi.waitFor(() => expect(asked.at(-1)?.careGapCode).toBe("A1c"));
  });

  it("moves between weeks", async () => {
    const { user, calendar, asked } = await openCalendarAt("2030-01-07");
    await within(calendar).findByRole("table", { name: "Slots by time and day" });
    expect(await within(calendar).findByText("Being booked", { selector: "div" })).toBeInTheDocument();
    const staffBooked = within(calendar).getByRole("link", { name: "MRN-031" }).closest(".slot-block");
    await vi.waitFor(() => expect(staffBooked).toHaveTextContent("HbA1c testMRN-031")); // booked by a person: no agent icon
    expect(staffBooked!.querySelector(".slot-agent")).toBeNull();

    await user.click(within(calendar).getByRole("button", { name: "Next week" }));
    expect(await within(calendar).findByText("No slots this week.")).toBeInTheDocument();
    expect(asked.at(-1)).toMatchObject({ fromDate: "2030-01-14", toDate: "2030-01-20" });
  });

  it("greys out free times that have gone as passed, never as free", async () => {
    const { calendar } = await openCalendarAt("2020-03-02", [slot("old", "2020-03-02", "09:00", "primary_care", "available")]);
    const nine = await within(calendar).findByRole("row", { name: /^09:00/ });
    expect(nine).toHaveTextContent("Passed");
    expect(nine).not.toHaveTextContent("Free");
    expect(calendar.querySelector("dl.stat-tiles")).toHaveTextContent("Free0Being booked0Booked0Passed1");
  });

  it("says it is live and can be refreshed at once", async () => {
    const { user, calendar, asked } = await openCalendarAt("2030-01-07");
    expect(await within(calendar).findByText(/Live: updates every 30 seconds · last updated/)).toBeInTheDocument();
    const before = asked.length;
    await user.click(within(calendar).getByRole("button", { name: "Refresh now" }));
    await vi.waitFor(() => expect(asked.length).toBe(before + 1));
  });
});

describe("Agent Call Schedule", () => {
  const CALLS: ScheduledCall[] = [
    {
      memberId: "c-1-m2",
      patientToken: "MRN-002",
      patientName: "Jordan Garcia",
      campaignId: "c-1",
      campaignName: "Q4 Retinal Exam Outreach",
      scheduledAt: "2030-01-07T09:10:00",
      callType: "scheduled_callback",
      status: "scheduled",
      worklistItemId: "w-2",
      conversationId: null,
      reason: "Patient-requested callback",
    },
    {
      memberId: "c-1-m4",
      patientToken: "MRN-004",
      patientName: "Riley Lee",
      campaignId: "c-1",
      campaignName: "Q4 Retinal Exam Outreach",
      scheduledAt: "2030-01-07T09:00:00",
      callType: "initial_outreach",
      status: "completed",
      worklistItemId: null,
      conversationId: "cv-9",
      reason: null,
    },
  ];

  it("shows the agent's day: one call per 10-minute slot, free slots shown, day by day", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const days: string[] = [];
    const at = (time: string) => new Date(`2030-01-07T${time}:00`).toISOString();
    api.getAgentDay = (day) => {
      days.push(day);
      return Promise.resolve({
        day,
        slotMinutes: 10,
        slots: [
          { startsAt: at("09:00"), free: false, calls: [{ ...CALLS[1]!, scheduledAt: at("09:00") }] },
          { startsAt: at("09:10"), free: false, calls: [{ ...CALLS[0]!, scheduledAt: at("09:10") }] },
          { startsAt: at("09:20"), free: true, calls: [] },
        ],
      });
    };
    renderApp({ route: "/appointments", role: "staff", api });
    expect(screen.queryByRole("tab", { name: "Agent calls" })).not.toBeInTheDocument();
    await user.click(await screen.findByRole("tab", { name: "Agent Call Schedule" }));
    const schedule = await screen.findByRole("region", { name: "Agent call schedule" });
    expect(within(schedule).queryByRole("button", { name: "All calls" })).not.toBeInTheDocument();
    expect(schedule).toHaveTextContent("One call per 10-minute slot");
    const table = await within(schedule).findByRole("table", { name: "The agent's 10-minute call slots" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows.map((row) => row.textContent?.replace(/\s/g, " "))).toEqual([
      "9:00 AM – 9:10 AMRiley LeeMRN-004Q4 Retinal Exam OutreachInitial OutreachCompleted View",
      "9:10 AM – 9:20 AMJordan GarciaMRN-002Q4 Retinal Exam OutreachScheduled Callback · Patient-requested callbackScheduled",
      "9:20 AM – 9:30 AMFree",
    ]);
    expect(schedule.querySelector("dl.stat-tiles")).toHaveTextContent("Calls booked2Free slots1");

    await user.click(within(schedule).getByRole("button", { name: "Next day" }));
    await vi.waitFor(() => expect(days).toHaveLength(2));
    expect(days[1]).toBe(
      (() => {
        const next = new Date(`${days[0]}T12:00:00`);
        next.setDate(next.getDate() + 1);
        return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}-${String(next.getDate()).padStart(2, "0")}`;
      })(),
    );
  });

});

describe("Slot calendar jumps to free slots", () => {
  it("says when the next free slot is when the shown week has none, and goes there", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const asked: string[] = [];
    api.listSlots = (filters) => {
      asked.push(filters.fromDate);
      return Promise.resolve([]);
    };
    api.listOpenSlots = () => Promise.resolve([slot("n", "2030-01-08", "09:00", "primary_care", "available")]);
    renderApp({ route: "/appointments", role: "staff", api });
    await user.click(await screen.findByRole("tab", { name: "Slot calendar" }));
    const calendar = await screen.findByRole("region", { name: "Slot calendar" });
    const note = await within(calendar).findByRole("note");
    expect(note).toHaveTextContent("No free slots on this day. The next free slot is");
    expect(note).toHaveTextContent("09:00");
    await user.click(within(note).getByRole("button", { name: "Go to that day" }));
    await vi.waitFor(() => expect(asked.at(-1)).toBe("2030-01-08"));
  });
});

describe("Slot calendar summary for the one hospital", () => {
  it("counts free slots per day and this week's bookings per care gap", async () => {
    const { calendar } = await openCalendarAt("2030-01-07");
    const table = await within(calendar).findByRole("table", { name: "Slots by time and day" });
    const free = within(table).getByRole("row", { name: /^Free slots/ });
    // Mon 7: one free (09:00); Tue 8: none free (one held, one booked).
    expect(within(free).getAllByRole("cell").map((cell) => cell.textContent)).toEqual(["1", "0", "0", "0", "0"]);
    await vi.waitFor(() =>
      expect(within(calendar).getByLabelText("Booked by care gap")).toHaveTextContent(
        "Booked this week by care gap: HbA1c test 1 · Retinal examination 1",
      ),
    );
  });
});

describe("Slot calendar day by day", () => {
  const DAY: Slot[] = [
    { ...slot("l1", "2030-01-08", "08:30", "hba1c_lab", "available"), serviceLabel: "HbA1c test" },
    { ...slot("l2", "2030-01-08", "09:00", "hba1c_lab", "booked", { patientToken: "MRN-031", bookedBy: "staff", careGapCode: "A1c" }), serviceLabel: "HbA1c test" },
    { ...slot("e1", "2030-01-08", "09:00", "eye_exam", "available"), serviceLabel: "Retinal examination" },
  ];

  it("opens on one day, keeps the date picked, and shows a column per care gap", async () => {
    const user = userEvent.setup();
    const api = createMockApi();
    const asked: { fromDate: string; toDate: string }[] = [];
    api.listSlots = (filters) => {
      asked.push(filters);
      return Promise.resolve(DAY.filter((row) => row.date >= filters.fromDate && row.date <= filters.toDate));
    };
    renderApp({ route: "/appointments", role: "staff", api });
    await user.click(await screen.findByRole("tab", { name: "Slot calendar" }));
    const calendar = await screen.findByRole("region", { name: "Slot calendar" });
    expect(within(calendar).getByRole("button", { name: "Day" })).toHaveAttribute("aria-pressed", "true");

    // Picking Tuesday stays on Tuesday (it no longer jumps back to Monday).
    fireEvent.change(within(calendar).getByLabelText("Date"), { target: { value: "2030-01-08" } });
    expect(within(calendar).getByLabelText("Date")).toHaveValue("2030-01-08");
    await vi.waitFor(() => expect(asked.at(-1)).toMatchObject({ fromDate: "2030-01-08", toDate: "2030-01-08" }));
    // The same grid as the week, for that one day: several care gaps share one time.
    const table = await within(calendar).findByRole("table", { name: "Slots by time and day" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["Time", "Tue, Jan 8"]);
    const nine = within(table).getByRole("row", { name: /^09:00/ });
    const cell = within(nine).getAllByRole("cell")[0]!;
    await vi.waitFor(() => expect(cell).toHaveTextContent("HbA1c testMRN-031"));
    expect(cell).toHaveTextContent("FreeRetinal examination"); // the eye clinic, same time
    expect(within(table).getByRole("row", { name: /^08:30/ })).toHaveTextContent("FreeHbA1c test");
    expect(within(table).getByRole("row", { name: /^Free slots/ })).toHaveTextContent("2");
    await user.click(within(calendar).getByRole("button", { name: "Next day" }));
    expect(within(calendar).getByLabelText("Date")).toHaveValue("2030-01-09");
    await vi.waitFor(() => expect(asked.at(-1)).toMatchObject({ fromDate: "2030-01-09", toDate: "2030-01-09" }));
  });
});
