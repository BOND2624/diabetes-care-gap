import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent, { type UserEvent } from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp } from "../../test/render";
import {
  CALL_SAMPLE_RATE,
  callSocketUrl,
  floatToPcm16Base64,
  level,
  pcm16Base64ToFloat,
  resample,
} from "./audio";

describe("browser call audio", () => {
  it("resamples the microphone to 24 kHz", () => {
    const input = new Float32Array(480).map((_, i) => Math.sin(i / 10));
    const output = resample(input, 48000);
    expect(output.length).toBe(240);
    expect(output[10]).toBeCloseTo(input[20], 5);
    expect(resample(input, CALL_SAMPLE_RATE)).toBe(input);
  });

  it("round-trips 16-bit PCM through base64", () => {
    const samples = new Float32Array([0, 0.5, -0.5, 0.999, -1]);
    const back = pcm16Base64ToFloat(floatToPcm16Base64(samples));
    back.forEach((value, i) => expect(value).toBeCloseTo(samples[i], 3));
  });

  it("clips loud input instead of wrapping around", () => {
    const back = pcm16Base64ToFloat(floatToPcm16Base64(new Float32Array([2, -2])));
    expect(back[0]).toBeGreaterThan(0.99);
    expect(back[1]).toBe(-1);
  });

  it("measures how loud a chunk is, for the meter", () => {
    expect(level(new Float32Array(10))).toBe(0);
    expect(level(new Float32Array(10).fill(0.5))).toBe(1);
  });

  it("finds the call socket next to the API", () => {
    expect(callSocketUrl("/api/v1", { protocol: "http:", host: "localhost:5181" })).toBe(
      "ws://localhost:5181/api/v1/browser-call/ws",
    );
    expect(callSocketUrl("/api/v1/", { protocol: "https:", host: "app.example.test" })).toBe(
      "wss://app.example.test/api/v1/browser-call/ws",
    );
    expect(callSocketUrl("https://api.example.test/api/v1", { protocol: "http:", host: "x" })).toBe(
      "wss://api.example.test/api/v1/browser-call/ws",
    );
  });
});

// ---- stand-ins for the microphone, the audio system and the call socket (jsdom has none)
class FakeSocket {
  static instances: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public url: string) {
    FakeSocket.instances.push(this);
  }
  send(data: string) {
    this.sent.push(JSON.parse(data) as Record<string, unknown>);
  }
  close() {
    this.readyState = 3;
    this.onclose?.();
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  receive(message: object) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
}

const sourcesStarted: number[] = [];
class FakeNode {
  connect<T>(target: T) {
    return target;
  }
  disconnect() {}
}
class FakeWorkletNode extends FakeNode {
  port = { onmessage: null as ((event: { data: Float32Array }) => void) | null, close: vi.fn() };
}
class FakeAudioContext {
  sampleRate = 48000;
  currentTime = 0;
  destination = new FakeNode();
  audioWorklet = { addModule: vi.fn(async () => undefined) };
  createMediaStreamSource() {
    return new FakeNode();
  }
  createGain() {
    return Object.assign(new FakeNode(), { gain: { value: 1 } });
  }
  createBuffer(_channels: number, length: number, rate: number) {
    return { duration: length / rate, copyToChannel: vi.fn() };
  }
  createBufferSource() {
    return Object.assign(new FakeNode(), {
      buffer: null,
      onended: null,
      start: (at: number) => sourcesStarted.push(at),
      stop: vi.fn(),
    });
  }
  close = vi.fn(async () => undefined);
}

let worklet: FakeWorkletNode | null = null;
let micAllowed = true;

beforeEach(() => {
  FakeSocket.instances = [];
  sourcesStarted.length = 0;
  micAllowed = true;
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.stubGlobal("AudioContext", FakeAudioContext);
  vi.stubGlobal(
    "AudioWorkletNode",
    class extends FakeWorkletNode {
      constructor() {
        super();
        // eslint-disable-next-line @typescript-eslint/no-this-alias
        worklet = this;
      }
    },
  );
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia: vi.fn(async () => {
        if (!micAllowed) throw new Error("denied");
        return { getTracks: () => [{ stop: vi.fn() }] };
      }),
    },
  });
  URL.createObjectURL = vi.fn(() => "blob:worklet");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Chooses the mock's running campaign and its first patient who can be called; returns the member id. */
async function choosePatient(user: UserEvent): Promise<string> {
  const form = await screen.findByRole("form", { name: "Patient to call" });
  await within(form).findByRole("option", { name: "Overdue HbA1c Test Outreach" });
  await user.selectOptions(within(form).getByLabelText("Campaign"), "c-1");
  const select = within(form).getByLabelText("Patient") as HTMLSelectElement;
  await waitFor(() => expect(select).not.toBeDisabled());
  const callable = await waitFor(() => {
    const found = Array.from(select.options).find((option) => option.value && !option.disabled);
    expect(found).toBeDefined();
    return found!;
  });
  await user.selectOptions(select, callable.value);
  return callable.value;
}

async function startCall(user: UserEvent): Promise<string> {
  const memberId = await choosePatient(user);
  await user.click(screen.getByRole("button", { name: "Start call" }));
  return memberId;
}

describe("Browser call page", () => {
  it("is in the menu for campaign coordinators, under Chat", async () => {
    renderApp({ route: "/dashboard", role: "campaign_coordinator" });
    const link = await screen.findByRole("link", { name: "Browser call" });
    expect(link).toHaveAttribute("href", "/chat/call");
  });

  it("is not open to Staff", async () => {
    renderApp({ route: "/chat/call", role: "staff" });
    expect(await screen.findByRole("heading", { name: "Not authorized" })).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Patient to call" })).not.toBeInTheDocument();
  });

  it("calls only a chosen patient of a running campaign", async () => {
    renderApp({ route: "/chat/call", role: "campaign_coordinator" });
    const form = await screen.findByRole("form", { name: "Patient to call" });
    expect(within(form).getByRole("button", { name: "Start call" })).toBeDisabled();
    expect(within(form).getByLabelText("Patient")).toBeDisabled(); // until a campaign is chosen
  });

  it("shows the chosen patient's date of birth for reference", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/chat/call", role: "campaign_coordinator" });
    await choosePatient(user);
    const panel = await screen.findByLabelText("Patient details");
    expect(within(panel).getByText("Date of birth")).toBeInTheDocument();
    expect(within(panel).getByText(/^[A-Z][a-z]{2} \d{1,2}, 19\d{2}$/)).toBeInTheDocument(); // "Jan 12, 1961"
  });

  it("runs a whole call: sign-in, microphone audio out, the agent's voice and captions in, the result", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/chat/call", role: "campaign_coordinator" });
    const memberId = await startCall(user);

    const socket = FakeSocket.instances[0]!;
    expect(socket.url).toMatch(/\/api\/v1\/browser-call\/ws$/);
    act(() => socket.open());
    expect(socket.sent[0]).toMatchObject({ type: "start", campaign_member_id: memberId });
    expect(typeof socket.sent[0]!.token).toBe("string");

    act(() => socket.receive({ type: "started", conversation_id: "conv-1", max_call_seconds: 600 }));
    expect(await screen.findByText("On the call")).toBeInTheDocument();

    // 100 ms of microphone audio (4,800 samples at 48 kHz) becomes one 24 kHz message.
    act(() => worklet!.port.onmessage!({ data: new Float32Array(4800).fill(0.1) }));
    const audio = socket.sent.filter((m) => m.type === "audio");
    expect(audio).toHaveLength(1);
    expect(pcm16Base64ToFloat(audio[0]!.audio as string)).toHaveLength(2400);

    act(() => {
      socket.receive({ type: "transcript", speaker: "agent", text: "Am I speaking with Alex?" });
      socket.receive({ type: "audio", audio: floatToPcm16Base64(new Float32Array(2400)) });
      socket.receive({ type: "transcript", speaker: "patient", text: "yes speaking" });
    });
    const captions = screen.getByRole("region", { name: "Live captions" });
    expect(within(captions).getByText("Am I speaking with Alex?")).toBeInTheDocument();
    expect(within(captions).getByText("yes speaking")).toBeInTheDocument();
    expect(within(captions).getByText("You (as the agent heard it)")).toBeInTheDocument();
    expect(sourcesStarted).toHaveLength(1); // the agent's voice was played

    await user.click(screen.getByRole("button", { name: "Hang up" }));
    expect(socket.sent.at(-1)).toEqual({ type: "hang_up" });

    act(() =>
      socket.receive({
        type: "ended",
        transferred: false,
        summary: {
          conversation_id: "conv-1",
          verified: true,
          outcome: "appointment_scheduled",
          outcome_status: "appointment_scheduled",
          next_action: "send_appointment_reminder",
          appointment: "Thursday, January 10th at 10 in the morning",
          callback: null,
          escalations: [],
          barriers: [],
          safety_interventions: [],
          summary: "Care gap: eye exam.",
        },
      }),
    );
    const result = await screen.findByRole("region", { name: "Call result" });
    expect(within(result).getByText("Verified")).toBeInTheDocument();
    expect(within(result).getByText("Thursday, January 10th at 10 in the morning")).toBeInTheDocument();
    expect(within(result).getByRole("link", { name: "Open the saved conversation" })).toHaveAttribute(
      "href",
      "/conversations/conv-1",
    );
    expect(screen.getByRole("button", { name: "Call again" })).toBeInTheDocument();
  });

  it("muting stops sending the microphone", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/chat/call", role: "campaign_coordinator" });
    await startCall(user);
    const socket = FakeSocket.instances[0]!;
    act(() => {
      socket.open();
      socket.receive({ type: "started", conversation_id: "conv-1", max_call_seconds: 600 });
    });
    await user.click(await screen.findByRole("button", { name: "Mute" }));
    act(() => worklet!.port.onmessage!({ data: new Float32Array(9600).fill(0.1) }));
    expect(socket.sent.filter((m) => m.type === "audio")).toHaveLength(0);
  });

  it("shows the server's reason when a call is refused", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/chat/call", role: "campaign_coordinator" });
    await startCall(user);
    const socket = FakeSocket.instances[0]!;
    act(() => {
      socket.open();
      socket.receive({ type: "error", message: "The realtime voice model is not set up." });
    });
    expect(await screen.findByText("The realtime voice model is not set up.")).toBeInTheDocument();
  });

  it("explains a blocked microphone", async () => {
    micAllowed = false;
    const user = userEvent.setup();
    renderApp({ route: "/chat/call", role: "campaign_coordinator" });
    await startCall(user);
    expect(await screen.findByText(/microphone could not be opened/)).toBeInTheDocument();
    expect(FakeSocket.instances).toHaveLength(0);
  });
});
