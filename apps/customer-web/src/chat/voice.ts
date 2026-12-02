// Browser call through the voice service (Pipecat + SmallWebRTC). The voice service only moves audio: it sends
// each final transcript to core-backend and speaks the reply. Everything said on the call is written into the
// chat thread through these handlers; cards reach the thread through core-backend's card stream.
import { PipecatClient } from "@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "@pipecat-ai/small-webrtc-transport";
import { Session } from "../api";

export type CallState = "connecting" | "listening" | "user" | "thinking" | "tool" | "speaking" | "ended" | "error";

export interface CallHandlers {
  onState: (s: CallState, detail?: { tool?: string }) => void;
  onUser: (text: string, final: boolean) => void;     // live caption of the caller, settled when final
  onAgent: (text: string, startsReply: boolean) => void; // a line the agent says (written form)
  onAgentDone: () => void;                             // the agent finished (or was cut off)
  onVerified: () => void;                              // identity matched by voice
}

export interface CallControls {
  hangup: () => Promise<void>;
  setMuted: (muted: boolean) => void;
  send: (type: string, data?: unknown) => void;
}

export async function startCall(session: Session, voice_url: string, voice_token: string, h: CallHandlers): Promise<CallControls> {
  h.onState("connecting");
  const audio = new Audio();
  audio.autoplay = true;
  const client = new PipecatClient({
    transport: new SmallWebRTCTransport(),
    enableMic: true,
    enableCam: false,
    callbacks: {
      onBotReady: () => h.onState("listening"),
      onUserStartedSpeaking: () => h.onState("user"),
      onUserStoppedSpeaking: () => h.onState("thinking"),
      onBotStartedSpeaking: () => h.onState("speaking"),
      onBotStoppedSpeaking: () => {
        h.onAgentDone();
        h.onState("listening");
      },
      onServerMessage: (data: { type?: string; state?: CallState; tool?: string; text?: string; new?: boolean }) => {
        if (data?.type === "agent_state" && data.state) h.onState(data.state, { tool: data.tool });
        if (data?.type === "verified") h.onVerified();
        if (data?.type === "agent_text" && data.text) h.onAgent(data.text, Boolean(data.new));   // figures as figures
      },
      onUserTranscript: (t) => t.text && h.onUser(t.text, Boolean(t.final)),
      onTrackStarted: (track, participant) => {
        if (track.kind === "audio" && !participant?.local) audio.srcObject = new MediaStream([track]);
      },
      onDisconnected: () => h.onState("ended"),
      onError: () => h.onState("error"),
    },
  });
  await client.connect({
    webrtcRequestParams: {
      endpoint: `${voice_url.replace(/\/$/, "")}/api/offer`,
      headers: new Headers({ Authorization: `Bearer ${voice_token}` }),
      requestData: { conversation_id: session.conversation_id },
    },
  });
  return {
    hangup: async () => {
      await client.disconnect();
      audio.srcObject = null;
    },
    setMuted: (muted) => client.enableMic(!muted),
    send: (type, data) => {
      try {
        client.sendClientMessage(type, data ?? {});
      } catch {
        /* not connected yet: nothing to tell */
      }
    },
  };
}
