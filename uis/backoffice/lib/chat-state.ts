import type { ChatMessage, ChatSession, ServerEvent } from "@/types/chat";

export interface ChatState {
  session: ChatSession | null; // null until the first snapshot
  messages: ChatMessage[];
  error: string | null;
}

export const EMPTY_CHAT: ChatState = { session: null, messages: [], error: null };

const PENDING = "pending"; // the id of the answer being written arrives with the event that ends it

export const isAnswering = (state: ChatState) => state.messages.at(-1)?.status === "streaming";

/** Applies one server event. The server is the only source: nothing is shown before it confirms it. */
export function reduceChat(state: ChatState, { event, data }: ServerEvent): ChatState {
  switch (event) {
    case "session_snapshot": {
      const { messages, ...session } = data;
      return { session, messages, error: null }; // replaces everything: this is what a reconnection restores
    }
    case "user_message":
      return {
        ...state,
        error: null,
        session: state.session && { ...state.session, status: "active" },
        messages: [
          ...state.messages,
          { message_id: data.message_id, role: "user", content: data.text, status: "completed" },
          { message_id: PENDING, role: "assistant", content: "", status: "streaming" },
        ],
      };
    case "token_chunk":
      return updateAnswer(state, (answer) => ({ ...answer, content: answer.content + data.token }));
    case "generation_interrupted":
      return {
        ...updateAnswer(state, (answer) => ({ ...answer, message_id: data.message_id, status: "interrupted" })),
        session: state.session && { ...state.session, status: "interrupted" },
      };
    case "generation_completed":
      return updateAnswer(state, (answer) => ({ ...answer, message_id: data.message_id, status: "completed" }));
    case "generation_failed":
      return {
        ...updateAnswer(state, (answer) => ({ ...answer, message_id: data.message_id, status: "failed" })),
        error: data.error,
      };
    case "error":
      return { ...state, error: data.message };
    default:
      return state;
  }
}

/** Only an answer that is still being written can change. */
function updateAnswer(state: ChatState, change: (answer: ChatMessage) => ChatMessage): ChatState {
  const last = state.messages.at(-1);
  if (last?.status !== "streaming") return state;
  return { ...state, messages: [...state.messages.slice(0, -1), change(last)] };
}
