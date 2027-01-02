// docs/real-time-communication/nexova-BRIEFING.md, sections 3 and 4.

export interface ChatSession {
  session_id: string;
  agent_id: string;
  user_id: string;
  client_id: string;
  status: "active" | "interrupted" | "closed";
  created_at: string;
}

export interface ChatMessage {
  message_id: string;
  role: "user" | "assistant";
  content: string;
  status: "streaming" | "completed" | "interrupted" | "failed";
  created_at?: string;
}

export type ServerEvent =
  | { event: "session_snapshot"; data: ChatSession & { messages: ChatMessage[] } }
  | { event: "user_message"; data: { session_id: string; message_id: string; text: string } }
  | { event: "token_chunk"; data: { session_id: string; token: string; sequence: number } }
  | { event: "generation_interrupted"; data: { session_id: string; message_id: string; status: "interrupted" } }
  | { event: "generation_completed"; data: { session_id: string; message_id: string } }
  | { event: "generation_failed"; data: { session_id: string; message_id: string; error: string } }
  | { event: "error"; data: { session_id: string; message: string } }
  | { event: "keepalive"; data: { session_id: string } };

export type ClientEvent =
  | { event: "user_message"; data: { session_id: string; text: string } }
  | { event: "interrupt_requested"; data: { session_id: string; new_input: string } };
