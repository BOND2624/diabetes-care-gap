# Telephony: plugging in a phone line

`contract.py` (from the voice-agent project) is the one interface every line implements:

| Piece | Role |
|---|---|
| `MediaChannel` | the live two-way pipe of one conversation (text or audio) |
| `TelephonyProvider` | places an outbound call and reports `on_call_connected` / `on_call_ended` |
| `CallEventHandler` | what the provider calls back into |

`chat.py` is the line in use today: the Chat screen, as text, behind the same `MediaChannel`.

## Where a phone line connects
Every live conversation goes through `app/conversation/live/service.py` (`start`, `say`, `end`)
and one engine (`app/conversation/live/engines.py`). Each exchange is written by the shared
`CallRecorder`, the same one the batch calls use. A phone line changes only the channel:

1. **Realtime engine (speech-to-speech).** Copy the voice-agent project's
   `app/telephony/{twilio,edesy,browser,audio.py}` here. Each already implements `MediaChannel`
   with 8 kHz (phone) or 24 kHz (browser) audio. In `RealtimeEngine`, pass that channel instead of
   `ChatMediaChannel`; `protocol.session_update` already switches to audio mode from
   `channel.modality`. The provider's `on_call_connected` calls `service.start(..., channel="voice")`.
2. **Scripted engine.** A speech-to-text / text-to-speech front end (Foundry voice agent, see
   `app/ai/foundry_voice_agent.py`) turns each patient utterance into `service.say(...)` and speaks
   the returned replies.

For a phone line there is no waiting HTTP request, so give the engine its own database session
per exchange (`sessionmaker(bind=get_engine())`, commit after `CallRecorder.sync`). The chat binds
the request's session instead.

Settings for the lines (`TWILIO_*`, `EDESY_*`, `PUBLIC_BASE_URL`) are already in `.env.example`.
`TELEPHONY_PROVIDER` stays `none` until one is wired in.
