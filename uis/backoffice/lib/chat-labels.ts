import type { ChatStatus } from "@/lib/chat-socket";
import type { ChatMessage, ChatSession } from "@/types/chat";

// API codes are never shown as they are (.agents/rules/no-raw-api-values-in-ui.md).

export const CONNECTION_LABELS: Record<ChatStatus, string> = {
  connecting: "Connecting…",
  live: "Connected",
  reconnecting: "Connection lost. Reconnecting…",
  signed_out: "Your session ended",
  not_found: "Conversation not found",
};

export const SESSION_LABELS: Record<ChatSession["status"], string> = {
  active: "Active",
  interrupted: "Interrupted",
  closed: "Closed",
};

export const MESSAGE_LABELS: Record<ChatMessage["status"], string | null> = {
  streaming: null,
  completed: null,
  interrupted: "Interrupted",
  failed: "Not finished",
};
