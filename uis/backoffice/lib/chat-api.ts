import { apiBaseUrl, apiFetch } from "@/lib/api-client";
import type { ChatSession } from "@/types/chat";

export const createChatSession = () => apiFetch<ChatSession>("/chat/sessions", { method: "POST" });

export const closeChatSession = (sessionId: string) =>
  apiFetch<void>(`/chat/sessions/${encodeURIComponent(sessionId)}/close`, { method: "POST" });

export const chatSocketUrl = (sessionId: string) =>
  `${apiBaseUrl().replace(/^http/, "ws")}/ws/chat/${encodeURIComponent(sessionId)}`;

// So that coming back to the page from the menu continues the conversation.
const LAST_SESSION_KEY = "nexova_support_chat";

export function lastChatSession(): string | null {
  try {
    return localStorage.getItem(LAST_SESSION_KEY);
  } catch {
    return null;
  }
}

export function rememberChatSession(sessionId: string): void {
  try {
    localStorage.setItem(LAST_SESSION_KEY, sessionId);
  } catch {
    // without storage, the id in the URL is enough to reload
  }
}
