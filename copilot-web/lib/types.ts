export type WsServerMsg =
  | { type: "trace"; kind: string; [k: string]: unknown }
  | { type: "reply"; text: string }
  | { type: "error"; message: string };

export type WsClientMsg = { type: "prompt"; text: string };

export interface Peer {
  url: string;
  name: string;
  description: string;
  skills: Array<{
    id: string;
    name: string;
    description: string;
    tags: string[];
    examples: string[];
  }>;
}

// A "turn" is one user message + the sequence of steps the agent took to answer.
export type Step =
  | { kind: "user"; text: string }
  | { kind: "discovery"; peers: Array<{ url: string; name: string }> }
  | { kind: "router_start" }
  | {
      kind: "router_decision";
      decision: "faq" | "chitchat" | "peer";
      reason: string;
      peerName?: string | null;
      peerUrl?: string | null;
    }
  | { kind: "peer_call_start"; peerName: string; peerUrl: string }
  | { kind: "peer_call_done"; peerName: string; peerUrl: string; preview?: string }
  | { kind: "peer_call_failed"; peerName: string; peerUrl: string; error: string }
  | { kind: "reply"; text: string }
  | { kind: "error"; message: string };

export interface Turn {
  id: string;
  steps: Step[];
}
