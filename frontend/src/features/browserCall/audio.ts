/**
 * Audio for browser calls. The realtime model takes and returns 16-bit PCM, mono, at 24 kHz. The
 * microphone runs at the device's rate (usually 48 kHz), so it is resampled here.
 */

export const CALL_SAMPLE_RATE = 24000;
/** How much microphone audio goes in one message to the server (about 100 ms). */
export const CHUNK_SAMPLES = CALL_SAMPLE_RATE / 10;

/** Linear resampling from `fromRate` to `toRate` (enough for speech). */
export function resample(input: Float32Array, fromRate: number, toRate: number = CALL_SAMPLE_RATE): Float32Array {
  if (fromRate === toRate) return input;
  const ratio = fromRate / toRate;
  const length = Math.floor(input.length / ratio);
  const output = new Float32Array(length);
  for (let i = 0; i < length; i += 1) {
    const position = i * ratio;
    const index = Math.floor(position);
    const next = Math.min(index + 1, input.length - 1);
    const fraction = position - index;
    output[i] = input[index] * (1 - fraction) + input[next] * fraction;
  }
  return output;
}

function toBase64(bytes: Uint8Array): string {
  let binary = "";
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) {
    binary += String.fromCharCode(...bytes.subarray(i, i + step));
  }
  return btoa(binary);
}

/** Float samples (-1..1) to base64 little-endian 16-bit PCM. */
export function floatToPcm16Base64(samples: Float32Array): string {
  const view = new DataView(new ArrayBuffer(samples.length * 2));
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return toBase64(new Uint8Array(view.buffer));
}

/** Base64 little-endian 16-bit PCM to float samples (-1..1). */
export function pcm16Base64ToFloat(data: string): Float32Array<ArrayBuffer> {
  const binary = atob(data);
  const view = new DataView(new ArrayBuffer(binary.length));
  for (let i = 0; i < binary.length; i += 1) view.setUint8(i, binary.charCodeAt(i));
  const samples = new Float32Array(Math.floor(binary.length / 2));
  for (let i = 0; i < samples.length; i += 1) samples[i] = view.getInt16(i * 2, true) / 0x8000;
  return samples;
}

/** Loudness of a chunk, 0..1, for the microphone meter. */
export function level(samples: Float32Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (const s of samples) sum += s * s;
  return Math.min(1, Math.sqrt(sum / samples.length) * 4);
}

/** The call socket, next to the API (same host in development, through the Vite proxy). */
export function callSocketUrl(apiBase: string, location: { protocol: string; host: string }): string {
  const path = "/browser-call/ws";
  if (/^https?:\/\//.test(apiBase)) return apiBase.replace(/^http/, "ws").replace(/\/$/, "") + path;
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}${apiBase.replace(/\/$/, "")}${path}`;
}

/** The AudioWorklet that hands microphone frames to the page (loaded from a Blob, no extra file). */
export const CAPTURE_WORKLET = `
class CallCapture extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel) this.port.postMessage(channel.slice(0));
    return true;
  }
}
registerProcessor("call-capture", CallCapture);
`;
