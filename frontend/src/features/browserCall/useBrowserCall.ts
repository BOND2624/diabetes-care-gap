import { useCallback, useEffect, useRef, useState } from "react";
import { getAuthToken } from "../../api/http";
import {
  CALL_SAMPLE_RATE,
  CAPTURE_WORKLET,
  CHUNK_SAMPLES,
  callSocketUrl,
  floatToPcm16Base64,
  level,
  pcm16Base64ToFloat,
  resample,
} from "./audio";

export type CallPhase = "idle" | "connecting" | "live" | "ending" | "ended" | "error";

/** Who the agent calls: a patient in a running campaign (the same list as the Chat). */
export interface CallTarget {
  campaign_member_id: string;
}

export interface Caption {
  speaker: "agent" | "patient" | "system";
  text: string;
}

export interface CallSummary {
  /** The conversation the call was saved as (Conversations page). */
  conversation_id: string;
  verified: boolean;
  outcome: string;
  /** The outcome as saved on the conversation, e.g. appointment_scheduled. */
  outcome_status: string | null;
  next_action: string;
  appointment: string | null;
  callback: string | null;
  escalations: string[];
  barriers: string[];
  safety_interventions: string[];
  summary: string | null;
}

type ServerMessage =
  | { type: "started"; conversation_id: string; max_call_seconds: number }
  | { type: "error"; message: string }
  | { type: "audio"; audio: string }
  | { type: "clear" }
  | { type: "transcript"; speaker: Caption["speaker"]; text: string }
  | { type: "hang_up" }
  | { type: "transfer" }
  | { type: "ended"; transferred: boolean; summary: CallSummary };

interface Line {
  socket: WebSocket | null;
  context: AudioContext | null;
  stream: MediaStream | null;
  capture: AudioWorkletNode | null;
  pending: Float32Array[];
  pendingSamples: number;
  playhead: number;
  playing: Set<AudioBufferSourceNode>;
  muted: boolean;
  live: boolean;
  /** The server said how the call ended (an error or the summary). */
  settled: boolean;
}

const MIC_DENIED =
  "The microphone could not be opened. Allow microphone access for this page in the browser, then try again.";
const AUDIO_FAILED =
  "The browser could not start call audio. Use a current Chrome, Edge or Firefox, on https or localhost.";

function apiBase(): string {
  return (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "/api/v1";
}

/**
 * One browser call from the voice agent to a campaign patient, saved like a chat: the microphone goes to the agent as 24 kHz PCM, the agent's
 * voice is played back as it arrives, and its playback stops the moment the patient starts talking
 * (the server sends "clear"). Captions are what the agent heard and said.
 */
export function useBrowserCall() {
  const [phase, setPhase] = useState<CallPhase>("idle");
  const [captions, setCaptions] = useState<Caption[]>([]);
  const [summary, setSummary] = useState<CallSummary | null>(null);
  const [transferred, setTransferred] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  const [agentSpeaking, setAgentSpeaking] = useState(false);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [maxSeconds, setMaxSeconds] = useState(600);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const line = useRef<Line>({
    socket: null,
    context: null,
    stream: null,
    capture: null,
    pending: [],
    pendingSamples: 0,
    playhead: 0,
    playing: new Set(),
    muted: false,
    live: false,
    settled: false,
  });

  const stopMicrophone = useCallback(() => {
    const current = line.current;
    current.live = false;
    current.capture?.port.close();
    current.capture?.disconnect();
    current.stream?.getTracks().forEach((track) => track.stop());
    current.capture = null;
    current.stream = null;
    setMicLevel(0);
  }, []);

  const stopPlayback = useCallback(() => {
    const current = line.current;
    current.playing.forEach((source) => {
      try {
        source.stop();
      } catch {
        // already finished
      }
    });
    current.playing.clear();
    current.playhead = 0;
    setAgentSpeaking(false);
  }, []);

  const play = useCallback((data: string) => {
    const context = line.current.context;
    if (!context) return;
    const samples = pcm16Base64ToFloat(data);
    if (samples.length === 0) return;
    const buffer = context.createBuffer(1, samples.length, CALL_SAMPLE_RATE);
    buffer.copyToChannel(samples, 0);
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    const at = Math.max(context.currentTime, line.current.playhead);
    source.start(at);
    line.current.playhead = at + buffer.duration;
    line.current.playing.add(source);
    setAgentSpeaking(true);
    source.onended = () => {
      line.current.playing.delete(source);
      if (line.current.playing.size === 0) setAgentSpeaking(false);
    };
  }, []);

  const sendAudio = useCallback((frames: Float32Array) => {
    const current = line.current;
    if (!current.live || !current.context || current.muted) return;
    // Gather about 100 ms at the microphone's own rate, then resample it in one go. Resampling each
    // 128-sample worklet frame on its own drops part of a sample per frame (audible drift at 44.1 kHz),
    // and updating the meter per frame would re-render the page hundreds of times a second.
    current.pending.push(frames);
    current.pendingSamples += frames.length;
    const rate = current.context.sampleRate;
    if (current.pendingSamples < (CHUNK_SAMPLES * rate) / CALL_SAMPLE_RATE) return;
    const raw = new Float32Array(current.pendingSamples);
    let offset = 0;
    for (const part of current.pending) {
      raw.set(part, offset);
      offset += part.length;
    }
    current.pending = [];
    current.pendingSamples = 0;
    const chunk = resample(raw, rate);
    setMicLevel(level(chunk));
    if (current.socket?.readyState === WebSocket.OPEN) {
      current.socket.send(JSON.stringify({ type: "audio", audio: floatToPcm16Base64(chunk) }));
    }
  }, []);

  const finish = useCallback(() => {
    stopMicrophone();
    const context = line.current.context;
    if (!context) return;
    // Let the agent's last words finish playing before the audio is closed. Close this call's own
    // audio: by then "Call again" may already have opened a new one.
    const remaining = Math.max(0, line.current.playhead - context.currentTime);
    window.setTimeout(() => {
      void context.close().catch(() => undefined);
      if (line.current.context === context) line.current.context = null;
    }, remaining * 1000 + 300);
  }, [stopMicrophone]);

  const onMessage = useCallback(
    (message: ServerMessage) => {
      switch (message.type) {
        case "started":
          line.current.live = true;
          setConversationId(message.conversation_id);
          setMaxSeconds(message.max_call_seconds);
          setStartedAt(Date.now());
          setPhase("live");
          break;
        case "error":
          line.current.settled = true;
          setError(message.message);
          setPhase("error");
          finish();
          break;
        case "audio":
          play(message.audio);
          break;
        case "clear":
          stopPlayback();
          break;
        case "transcript":
          setCaptions((previous) => [...previous, { speaker: message.speaker, text: message.text }]);
          break;
        case "hang_up":
        case "transfer":
          setTransferred(message.type === "transfer");
          setPhase("ending");
          stopMicrophone();
          break;
        case "ended":
          line.current.settled = true;
          setSummary(message.summary);
          setTransferred(message.transferred);
          setPhase("ended");
          finish();
          break;
      }
    },
    [finish, play, stopMicrophone, stopPlayback],
  );

  const start = useCallback(
    async (target: CallTarget) => {
      setError(null);
      setConversationId(null);
      setCaptions([]);
      setSummary(null);
      setTransferred(false);
      setStartedAt(null);
      setPhase("connecting");
      let stream: MediaStream;
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
      } catch {
        setError(MIC_DENIED);
        setPhase("error");
        return;
      }
      let context: AudioContext;
      let capture: AudioWorkletNode;
      let opened: AudioContext | undefined; // to close it if setting up the audio fails
      try {
        context = opened = new AudioContext();
        const workletUrl = URL.createObjectURL(new Blob([CAPTURE_WORKLET], { type: "application/javascript" }));
        try {
          await context.audioWorklet.addModule(workletUrl);
        } finally {
          URL.revokeObjectURL(workletUrl);
        }
        capture = new AudioWorkletNode(context, "call-capture");
        context.createMediaStreamSource(stream).connect(capture);
        // A silent connection keeps the capture running in every browser, without hearing yourself.
        const silent = context.createGain();
        silent.gain.value = 0;
        capture.connect(silent).connect(context.destination);
      } catch {
        // Audio could not start (an old browser, or no AudioWorklet outside https/localhost): don't
        // leave the microphone on or the page stuck on "connecting".
        stream.getTracks().forEach((track) => track.stop());
        void opened?.close().catch(() => undefined);
        setError(AUDIO_FAILED);
        setPhase("error");
        return;
      }
      capture.port.onmessage = (event: MessageEvent<Float32Array>) => sendAudio(event.data);

      const socket = new WebSocket(callSocketUrl(apiBase(), window.location));
      Object.assign(line.current, {
        socket,
        context,
        stream,
        capture,
        pending: [],
        pendingSamples: 0,
        playhead: 0,
        muted: false,
        live: false,
        settled: false,
      });
      setMuted(false);
      socket.onopen = () => socket.send(JSON.stringify({ type: "start", token: getAuthToken(), ...target }));
      socket.onmessage = (event: MessageEvent<string>) => onMessage(JSON.parse(event.data) as ServerMessage);
      socket.onerror = () => {
        setError("The call could not reach the server. Check that the backend is running.");
      };
      socket.onclose = () => {
        line.current.socket = null;
        if (!line.current.settled) {
          setError((previous) => previous ?? "The call was disconnected before it finished.");
        }
        setPhase((current) => (current === "connecting" || current === "live" ? "error" : current));
        finish();
      };
    },
    [finish, onMessage, sendAudio],
  );

  const hangUp = useCallback(() => {
    const socket = line.current.socket;
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "hang_up" }));
    setPhase("ending");
    stopMicrophone();
  }, [stopMicrophone]);

  const toggleMute = useCallback(() => {
    const current = line.current;
    current.muted = !current.muted;
    if (current.muted) {
      // Audio gathered before muting is never sent.
      current.pending = [];
      current.pendingSamples = 0;
      setMicLevel(0);
    }
    setMuted(current.muted);
  }, []);

  useEffect(
    () => () => {
      line.current.socket?.close();
      stopMicrophone();
      void line.current.context?.close();
    },
    [stopMicrophone],
  );

  return {
    phase,
    captions,
    summary,
    transferred,
    error,
    muted,
    micLevel,
    agentSpeaking,
    startedAt,
    maxSeconds,
    conversationId,
    start,
    hangUp,
    toggleMute,
  };
}
