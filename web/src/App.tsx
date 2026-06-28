import { useCallback, useEffect, useRef, useState } from "react";
import {
  BarVisualizer,
  LiveKitRoom,
  RoomAudioRenderer,
  VoiceAssistantControlBar,
  useLocalParticipant,
  useTranscriptions,
  useVoiceAssistant,
} from "@livekit/components-react";

const TOKEN_ENDPOINT =
  import.meta.env.VITE_TOKEN_ENDPOINT ?? "http://localhost:8000/token";

// Per-TAB session storage: survives a refresh within the same tab, but a NEW
// tab (or a different user) starts clean. (sessionStorage would leak across tabs.)
const MSG_KEY = "sara.transcript.v1";
const STARTED_KEY = "sara.started.v1";

type Conn = { url: string; token: string; room: string };
type Who = "user" | "sara";
type Msg = { id: string; who: Who; text: string };

const STATE_LABEL: Record<string, string> = {
  disconnected: "Disconnected",
  connecting: "Connecting…",
  initializing: "Waking Sara up…",
  listening: "Listening",
  thinking: "Thinking…",
  speaking: "Speaking",
};

function loadMessages(): Msg[] {
  try {
    return JSON.parse(sessionStorage.getItem(MSG_KEY) || "[]");
  } catch {
    return [];
  }
}

export default function App() {
  const [conn, setConn] = useState<Conn | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [messages, setMessages] = useState<Msg[]>(loadMessages);
  const [started, setStarted] = useState(
    () => sessionStorage.getItem(STARTED_KEY) === "1" || loadMessages().length > 0,
  );

  // Persist transcript so it survives refresh / disconnect.
  useEffect(() => {
    sessionStorage.setItem(MSG_KEY, JSON.stringify(messages));
  }, [messages]);

  const connect = useCallback(async () => {
    setConnecting(true);
    setError(null);
    try {
      const res = await fetch(TOKEN_ENDPOINT, { method: "POST" });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail ?? `Token endpoint returned ${res.status}`);
      }
      setConn(await res.json());
      setStarted(true);
      sessionStorage.setItem(STARTED_KEY, "1");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setConnecting(false);
    }
  }, []);

  // Merge live transcription updates into the persisted history (by stream id).
  const ingest = useCallback((incoming: Msg[]) => {
    setMessages((prev) => {
      const map = new Map(prev.map((m) => [m.id, m]));
      let changed = false;
      for (const m of incoming) {
        const ex = map.get(m.id);
        if (!ex || ex.text !== m.text) {
          map.set(m.id, m);
          changed = true;
        }
      }
      return changed ? [...map.values()] : prev;
    });
  }, []);

  const clearAll = useCallback(() => {
    setConn(null);
    setMessages([]);
    setStarted(false);
    sessionStorage.removeItem(MSG_KEY);
    sessionStorage.removeItem(STARTED_KEY);
  }, []);

  const view = conn ? "live" : started ? "paused" : "lobby";

  return (
    <div className="page">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">＋</span>
          <div>
            <h1>City Care Hospital</h1>
            <p className="subtitle">Talk to Sara, our virtual receptionist</p>
          </div>
        </div>
      </header>

      <div className={`card ${view === "live" ? "card-live" : ""}`}>
        {view === "lobby" && (
          <Lobby connecting={connecting} error={error} onConnect={connect} />
        )}

        {view === "paused" && (
          <PausedCard
            connecting={connecting}
            error={error}
            messages={messages}
            onReconnect={connect}
            onClear={clearAll}
          />
        )}

        {view === "live" && conn && (
          <LiveKitRoom
            serverUrl={conn.url}
            token={conn.token}
            connect
            audio
            video={false}
            onDisconnected={() => setConn(null)}
            className="room"
          >
            <LivePanel messages={messages} onTranscription={ingest} />
            <RoomAudioRenderer />
          </LiveKitRoom>
        )}
      </div>

      <footer className="foot">Powered by local Ollama · LiveKit · stateless prompt routing</footer>
    </div>
  );
}

function Lobby({
  connecting,
  error,
  onConnect,
}: {
  connecting: boolean;
  error: string | null;
  onConnect: () => void;
}) {
  return (
    <div className="lobby">
      <div className="orb">🎙️</div>
      <h2 className="lobby-title">Hi, I'm Sara</h2>
      <p className="lobby-sub">Ask me about bookings, departments, reports, billing and more.</p>
      <button className="cta" onClick={onConnect} disabled={connecting}>
        {connecting ? "Connecting…" : "Start conversation"}
      </button>
      {error && <p className="error">⚠️ {error}</p>}
      <p className="hint">Requires the token server and the LiveKit agent worker to be running.</p>
    </div>
  );
}

function PausedCard({
  connecting,
  error,
  messages,
  onReconnect,
  onClear,
}: {
  connecting: boolean;
  error: string | null;
  messages: Msg[];
  onReconnect: () => void;
  onClear: () => void;
}) {
  return (
    <>
      <StatusPill state="disconnected" labelOverride="Paused" />
      <Transcript messages={messages} />
      <div className="actions">
        <button className="cta" onClick={onReconnect} disabled={connecting}>
          {connecting ? "Connecting…" : "🎙️ Continue talking"}
        </button>
        <button className="ghost" onClick={onClear}>
          Clear conversation
        </button>
      </div>
      {error && <p className="error">⚠️ {error}</p>}
    </>
  );
}

function LivePanel({
  messages,
  onTranscription,
}: {
  messages: Msg[];
  onTranscription: (m: Msg[]) => void;
}) {
  const { state, audioTrack } = useVoiceAssistant();
  const transcriptions = useTranscriptions();
  const { localParticipant } = useLocalParticipant();

  useEffect(() => {
    const msgs: Msg[] = [...transcriptions]
      .sort((a, b) => a.streamInfo.timestamp - b.streamInfo.timestamp)
      .map((m) => ({
        id: m.streamInfo.id,
        who: m.participantInfo.identity === localParticipant.identity ? "user" : "sara",
        text: m.text,
      }));
    onTranscription(msgs);
  }, [transcriptions, localParticipant.identity, onTranscription]);

  return (
    <>
      <StatusPill state={state} />
      <div className="visualizer">
        <BarVisualizer state={state} trackRef={audioTrack} barCount={9} options={{ minHeight: 6 }} />
      </div>
      <Transcript messages={messages} />
      <div className="controlbar">
        <VoiceAssistantControlBar controls={{ leave: true }} />
      </div>
    </>
  );
}

function StatusPill({ state, labelOverride }: { state: string; labelOverride?: string }) {
  return (
    <div className={`pill pill-${state}`}>
      <span className="dot" />
      {labelOverride ?? STATE_LABEL[state] ?? state}
    </div>
  );
}

function Transcript({ messages }: { messages: Msg[] }) {
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  if (messages.length === 0) {
    return <p className="transcript-empty">Your conversation will appear here…</p>;
  }
  return (
    <div className="transcript">
      {messages.map((m) => (
        <div key={m.id} className={`bubble ${m.who === "user" ? "user" : "sara-msg"}`}>
          <span className="who">{m.who === "user" ? "You" : "Sara"}</span>
          <span className="text">{m.text}</span>
        </div>
      ))}
      <div ref={endRef} />
    </div>
  );
}
