"use client";

import { useEffect, useRef, useState } from "react";
import type { Peer, Step, Turn, WsClientMsg, WsServerMsg } from "@/lib/types";

const AGENT_WS = process.env.NEXT_PUBLIC_AGENT_WS || "ws://localhost:9000/ws";

const PRESETS = [
  "hi",
  "what is your return policy?",
  "what time is it?",
  "what categories do we have?",
  "list my spreadsheets",
];

export default function Page() {
  const [peers, setPeers] = useState<Peer[]>([]);
  const [discoverErr, setDiscoverErr] = useState<string>("");
  const [connected, setConnected] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const scroller = useRef<HTMLDivElement | null>(null);
  // Current open turn we're appending steps to.
  const currentTurnId = useRef<string | null>(null);

  // ── discovery ───────────────────────────────────────────────────────────
  async function loadPeers(): Promise<void> {
    try {
      const r = await fetch("/api/agent/peers", { cache: "no-store" });
      const j = await r.json();
      setPeers(j.peers || []);
      setDiscoverErr("");
    } catch (e: unknown) {
      setDiscoverErr((e as Error).message);
    }
  }

  async function rescan(): Promise<void> {
    appendStep({ kind: "discovery", peers: [] }); // placeholder while loading
    try {
      const r = await fetch("/api/agent/rescan", { method: "POST" });
      const j = await r.json();
      const found = j.peers || [];
      setPeers(found);
      appendStep({
        kind: "discovery",
        peers: found.map((p: Peer) => ({ url: p.url, name: p.name })),
      });
    } catch (e: unknown) {
      appendStep({ kind: "error", message: `rescan failed: ${(e as Error).message}` });
    }
  }

  // ── turn / step bookkeeping ─────────────────────────────────────────────
  function startTurn(text: string): string {
    const id = "turn-" + Math.random().toString(36).slice(2, 9);
    currentTurnId.current = id;
    setTurns((t) => [...t, { id, steps: [{ kind: "user", text }] }]);
    return id;
  }

  function appendStep(step: Step): void {
    const id = currentTurnId.current;
    if (!id) {
      // No active turn — drop it into a synthetic "system" turn.
      setTurns((t) => [...t, { id: "sys-" + Math.random().toString(36).slice(2, 7), steps: [step] }]);
      return;
    }
    setTurns((t) =>
      t.map((turn) => (turn.id === id ? { ...turn, steps: [...turn.steps, step] } : turn)),
    );
  }

  // ── WS ──────────────────────────────────────────────────────────────────
  useEffect(() => {
    void loadPeers();
    const ws = new WebSocket(AGENT_WS);
    wsRef.current = ws;
    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onerror = () => setConnected(false);
    ws.onmessage = (ev) => {
      let msg: WsServerMsg;
      try {
        msg = JSON.parse(ev.data) as WsServerMsg;
      } catch {
        return;
      }
      if (msg.type === "reply") {
        appendStep({ kind: "reply", text: msg.text });
        setPending(false);
        currentTurnId.current = null;
        return;
      }
      if (msg.type === "error") {
        appendStep({ kind: "error", message: msg.message });
        setPending(false);
        currentTurnId.current = null;
        return;
      }
      if (msg.type === "trace") {
        const raw = msg as Record<string, unknown>;
        const k = String(raw.kind);
        if (k === "registry_status") {
          appendStep({
            kind: "discovery",
            peers: (raw.peers as Array<{ url: string; name: string }>) || [],
          });
        } else if (k === "router_start") {
          appendStep({ kind: "router_start" });
        } else if (k === "router_decision") {
          appendStep({
            kind: "router_decision",
            decision: raw.decision as "faq" | "chitchat" | "peer",
            reason: String(raw.reason || ""),
            peerName: (raw.peer_name as string) || null,
            peerUrl: (raw.peer_url as string) || null,
          });
        } else if (k === "peer_call_start") {
          appendStep({
            kind: "peer_call_start",
            peerName: String(raw.peer_name || ""),
            peerUrl: String(raw.peer_url || ""),
          });
        } else if (k === "peer_call_done") {
          appendStep({
            kind: "peer_call_done",
            peerName: String(raw.peer_name || ""),
            peerUrl: String(raw.peer_url || ""),
            preview: String(raw.preview || ""),
          });
        } else if (k === "peer_call_failed") {
          appendStep({
            kind: "peer_call_failed",
            peerName: String(raw.peer_name || ""),
            peerUrl: String(raw.peer_url || ""),
            error: String(raw.error || ""),
          });
        }
      }
    };
    return () => ws.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;
  }, [turns]);

  function send(text?: string): void {
    const t = (text ?? input).trim();
    if (!t || pending || !connected || !wsRef.current) return;
    startTurn(t);
    setInput("");
    setPending(true);
    const out: WsClientMsg = { type: "prompt", text: t };
    wsRef.current.send(JSON.stringify(out));
  }

  return (
    <main style={S.shell}>
      {/* Sidebar */}
      <aside style={S.sidebar}>
        <div style={S.sideHead}>
          <strong style={{ fontSize: 12, letterSpacing: 0.6, color: "#a0aec0" }}>
            DISCOVERED PEERS
          </strong>
          <button onClick={rescan} style={S.smallBtn}>
            Rescan
          </button>
        </div>
        {discoverErr && <div style={S.err}>{discoverErr}</div>}
        {peers.length === 0 && !discoverErr && (
          <div style={{ color: "#6e7681", fontSize: 12 }}>(no peers found)</div>
        )}
        {peers.map((p) => (
          <div key={p.url} style={S.peerCard}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
              <span style={S.dot} />
              <strong style={{ fontSize: 13 }}>{p.name}</strong>
            </div>
            <div style={S.peerUrl}>{p.url}</div>
            <div style={{ fontSize: 12, color: "#9ca3af", margin: "6px 0 8px" }}>
              {p.description}
            </div>
            <div>
              {p.skills.map((s) => (
                <span key={s.id} title={s.description} style={S.chip}>
                  {s.id}
                </span>
              ))}
            </div>
          </div>
        ))}

        <div style={{ marginTop: 18 }}>
          <strong style={{ fontSize: 12, letterSpacing: 0.6, color: "#a0aec0" }}>
            TRY
          </strong>
          <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 6 }}>
            {PRESETS.map((p) => (
              <button
                key={p}
                onClick={() => send(p)}
                disabled={pending || !connected}
                style={S.presetBtn}
              >
                {p}
              </button>
            ))}
          </div>
        </div>
      </aside>

      {/* Main */}
      <section style={S.main}>
        <header style={S.topbar}>
          <div>
            <strong>Business Copilot</strong>
            <span style={{ fontSize: 12, color: "#9ca3af", marginLeft: 8 }}>
              · A2A discovery + delegation
            </span>
          </div>
          <span style={connected ? S.badgeOn : S.badgeOff}>
            {connected ? "WS connected" : "disconnected"}
          </span>
        </header>

        <div ref={scroller} style={S.chat}>
          {turns.length === 0 && (
            <div style={{ color: "#9ca3af", fontSize: 14, marginTop: 80, textAlign: "center" }}>
              Ask the copilot something — try the presets in the sidebar.
            </div>
          )}
          {turns.map((turn) => (
            <TurnView key={turn.id} turn={turn} />
          ))}
          {pending && <div style={{ color: "#9ca3af", fontSize: 13 }}>thinking…</div>}
        </div>

        <div style={S.composer}>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder={connected ? "ask the copilot…" : "(connecting…)"}
            disabled={!connected || pending}
            style={S.input}
          />
          <button
            onClick={() => send()}
            disabled={!connected || pending || !input.trim()}
            style={{ ...S.sendBtn, opacity: !connected || pending || !input.trim() ? 0.5 : 1 }}
          >
            Send
          </button>
        </div>
      </section>
    </main>
  );
}

// ───────────────────────────────────────────────────────────────────────────
// Turn renderer
// ───────────────────────────────────────────────────────────────────────────

function TurnView({ turn }: { turn: Turn }) {
  return (
    <div style={{ marginBottom: 22 }}>
      {turn.steps.map((step, i) => (
        <StepView key={i} step={step} />
      ))}
    </div>
  );
}

function StepView({ step }: { step: Step }) {
  if (step.kind === "user") {
    return (
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: 8 }}>
        <div style={S.userBubble}>{step.text}</div>
      </div>
    );
  }
  if (step.kind === "reply") {
    return (
      <StepCard icon="💬" title="Response" tone="reply">
        <div style={{ whiteSpace: "pre-wrap" }}>{step.text}</div>
      </StepCard>
    );
  }
  if (step.kind === "error") {
    return (
      <StepCard icon="✕" title="Error" tone="err">
        <div style={{ whiteSpace: "pre-wrap" }}>{step.message}</div>
      </StepCard>
    );
  }
  if (step.kind === "discovery") {
    return (
      <StepCard icon="◎" title="Agent card discovery" tone="trace">
        {step.peers.length === 0 ? (
          <span style={{ color: "#9ca3af" }}>fetching…</span>
        ) : (
          <div>
            Fetched <code>/.well-known/agent-card.json</code> from {step.peers.length} peer(s):
            <ul style={S.discoverList}>
              {step.peers.map((p) => (
                <li key={p.url}>
                  <strong>{p.name}</strong> <span style={{ color: "#9ca3af" }}>{p.url}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </StepCard>
    );
  }
  if (step.kind === "router_start") {
    return (
      <StepCard icon="◴" title="Routing" tone="trace">
        <span style={{ color: "#9ca3af" }}>Deciding how to handle this…</span>
      </StepCard>
    );
  }
  if (step.kind === "router_decision") {
    const label = {
      faq: "Handle locally (FAQ match)",
      chitchat: "Handle locally (chitchat)",
      peer: `Delegate to peer: ${step.peerName ?? step.peerUrl}`,
    }[step.decision];
    return (
      <StepCard icon="⇢" title="Router decision" tone={step.decision === "peer" ? "info" : "trace"}>
        <div style={{ fontWeight: 600 }}>{label}</div>
        <div style={{ color: "#9ca3af", marginTop: 4, fontSize: 12 }}>{step.reason}</div>
      </StepCard>
    );
  }
  if (step.kind === "peer_call_start") {
    return (
      <StepCard icon="↗" title="A2A SendMessage" tone="info">
        Calling <strong>{step.peerName}</strong>{" "}
        <span style={{ color: "#9ca3af", fontSize: 12 }}>({step.peerUrl})</span>
      </StepCard>
    );
  }
  if (step.kind === "peer_call_done") {
    return (
      <StepCard icon="↘" title="Peer reply received" tone="ok">
        <strong>{step.peerName}</strong> returned text
        {step.preview ? (
          <div style={S.previewQuote}>{step.preview}</div>
        ) : null}
      </StepCard>
    );
  }
  if (step.kind === "peer_call_failed") {
    return (
      <StepCard icon="✕" title="Peer call failed" tone="err">
        <strong>{step.peerName}</strong>
        <div style={{ marginTop: 4, whiteSpace: "pre-wrap" }}>{step.error}</div>
      </StepCard>
    );
  }
  return null;
}

function StepCard({
  icon,
  title,
  tone,
  children,
}: {
  icon: string;
  title: string;
  tone: "trace" | "info" | "ok" | "err" | "reply";
  children: React.ReactNode;
}) {
  const palette = {
    trace: { border: "#21262d", bg: "#11141a", title: "#9ca3af" },
    info: { border: "#1f6feb", bg: "#0d1726", title: "#79b8ff" },
    ok: { border: "#196c2e", bg: "#0d1b14", title: "#5fd17a" },
    err: { border: "#7a2a32", bg: "#1a1010", title: "#ff8a8a" },
    reply: { border: "#30363d", bg: "#161b22", title: "#d1d5da" },
  }[tone];
  return (
    <div
      style={{
        border: `1px solid ${palette.border}`,
        background: palette.bg,
        borderRadius: 8,
        padding: "10px 12px",
        margin: "6px 0",
        fontSize: 14,
        color: "#e4e6eb",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <span style={{ color: palette.title, fontFamily: "ui-monospace, monospace" }}>{icon}</span>
        <span style={{ fontSize: 11, letterSpacing: 0.6, color: palette.title, fontWeight: 600 }}>
          {title.toUpperCase()}
        </span>
      </div>
      <div style={{ paddingLeft: 22 }}>{children}</div>
    </div>
  );
}

// ───────────────────────────────────────────────────────────────────────────
// Styles
// ───────────────────────────────────────────────────────────────────────────
const S: Record<string, React.CSSProperties> = {
  shell: {
    display: "grid",
    gridTemplateColumns: "340px 1fr",
    minHeight: "100vh",
    fontFamily:
      "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif",
    background: "#0b0d10",
    color: "#e4e6eb",
  },
  sidebar: {
    borderRight: "1px solid #1f242a",
    padding: 16,
    overflowY: "auto",
    maxHeight: "100vh",
    background: "#0e1115",
  },
  sideHead: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 12,
  },
  smallBtn: {
    fontSize: 11,
    padding: "4px 10px",
    background: "#1f6feb",
    color: "white",
    border: 0,
    borderRadius: 4,
    cursor: "pointer",
    fontWeight: 600,
  },
  peerCard: {
    marginBottom: 12,
    padding: 12,
    background: "#161b22",
    borderRadius: 6,
    border: "1px solid #21262d",
  },
  peerUrl: { fontSize: 11, color: "#6e7681", fontFamily: "ui-monospace, monospace" },
  chip: {
    display: "inline-block",
    fontSize: 10,
    padding: "2px 6px",
    margin: "2px 4px 2px 0",
    background: "#21262d",
    border: "1px solid #30363d",
    borderRadius: 3,
    color: "#c9d1d9",
    fontFamily: "ui-monospace, monospace",
  },
  presetBtn: {
    textAlign: "left",
    padding: "6px 10px",
    fontSize: 12,
    background: "#161b22",
    color: "#c9d1d9",
    border: "1px solid #21262d",
    borderRadius: 4,
    cursor: "pointer",
    fontFamily: "inherit",
  },
  dot: { width: 8, height: 8, borderRadius: 8, background: "#5fd17a", display: "inline-block" },
  err: { color: "#f85149", fontSize: 12, marginBottom: 8 },
  main: { display: "flex", flexDirection: "column", height: "100vh" },
  topbar: {
    padding: "10px 16px",
    borderBottom: "1px solid #1f242a",
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
  },
  badgeOn: {
    fontSize: 11,
    padding: "3px 8px",
    borderRadius: 10,
    background: "#196c2e",
    color: "white",
  },
  badgeOff: {
    fontSize: 11,
    padding: "3px 8px",
    borderRadius: 10,
    background: "#5d2730",
    color: "white",
  },
  chat: {
    flex: 1,
    overflowY: "auto",
    padding: "20px max(20px, calc(50% - 380px))",
  },
  userBubble: {
    background: "#1f6feb",
    color: "white",
    padding: "10px 14px",
    borderRadius: "12px 12px 2px 12px",
    maxWidth: "80%",
    fontSize: 14,
  },
  previewQuote: {
    marginTop: 6,
    padding: "6px 10px",
    borderLeft: "3px solid #30363d",
    color: "#9ca3af",
    fontSize: 12,
    background: "#0b0d10",
    fontFamily: "ui-monospace, monospace",
  },
  discoverList: { margin: "6px 0 0", paddingLeft: 18, fontSize: 13 },
  composer: {
    padding: 12,
    borderTop: "1px solid #1f242a",
    display: "flex",
    gap: 8,
    background: "#0e1115",
  },
  input: {
    flex: 1,
    padding: "10px 12px",
    fontSize: 14,
    borderRadius: 6,
    border: "1px solid #30363d",
    background: "#0d1117",
    color: "#e4e6eb",
    fontFamily: "inherit",
  },
  sendBtn: {
    padding: "0 18px",
    fontSize: 14,
    fontWeight: 600,
    background: "#1f6feb",
    color: "white",
    border: 0,
    borderRadius: 6,
    cursor: "pointer",
  },
};
