// The chat's WebSocket. No runtime imports, so that tests/uis can run this file in Node as it is.
import type { ClientEvent, ServerEvent } from "@/types/chat";

export type ChatStatus = "connecting" | "live" | "reconnecting" | "signed_out" | "not_found";

// services/api/app/chat/router.py
const FINAL_CODES: Record<number, ChatStatus> = { 4401: "signed_out", 4404: "not_found" };

interface ChatSocketOptions {
  url: string; // ends in the session id: every attempt goes back to the same conversation
  token: () => string; // called on every attempt: it may have changed
  onEvent: (event: ServerEvent) => void;
  onStatus: (status: ChatStatus) => void;
  firstDelayMs?: number;
  maxDelayMs?: number;
  silenceMs?: number;
}

/**
 * Keeps one conversation connected until `close`. After a drop it tries again in 1 s, 2 s, 4 s… up to 30 s.
 * It is "live" only once the snapshot has restored the conversation, and nothing can be sent before that.
 */
export class ChatSocket {
  private socket: WebSocket | null = null;
  private live = false;
  private closed = false;
  private delay: number;
  private retry?: ReturnType<typeof setTimeout>;
  private silence?: ReturnType<typeof setTimeout>;
  private readonly options: Required<ChatSocketOptions>;

  constructor(options: ChatSocketOptions) {
    this.options = { firstDelayMs: 1000, maxDelayMs: 30_000, silenceMs: 40_000, ...options };
    this.delay = this.options.firstDelayMs;
    globalThis.addEventListener?.("online", this.connect); // a connection from before the outage may be dead
    options.onStatus("connecting");
    this.connect();
  }

  /** False if there is no live connection: the caller keeps the text. */
  send(event: ClientEvent): boolean {
    if (!this.live || this.socket?.readyState !== WebSocket.OPEN) return false;
    this.socket.send(JSON.stringify(event));
    return true;
  }

  close(): void {
    this.closed = true;
    globalThis.removeEventListener?.("online", this.connect);
    this.drop();
  }

  private drop(): void {
    clearTimeout(this.retry);
    clearTimeout(this.silence);
    const socket = this.socket;
    this.socket = null; // from here on, its events are ignored
    this.live = false;
    socket?.close();
  }

  private connect = (): void => {
    this.drop();
    const socket = (this.socket = new WebSocket(this.options.url));
    this.watchSilence();
    // In the first frame and not in the URL, where it would end up in logs.
    socket.onopen = () => {
      if (socket === this.socket) {
        socket.send(JSON.stringify({ event: "authenticate", data: { token: this.options.token() } }));
      }
    };
    socket.onmessage = ({ data }) => {
      if (socket !== this.socket) return;
      this.watchSilence();
      const event = JSON.parse(data) as ServerEvent;
      this.options.onEvent(event);
      if (event.event === "session_snapshot" && !this.live) {
        this.live = true;
        this.delay = this.options.firstDelayMs;
        this.options.onStatus("live");
      }
    };
    socket.onclose = ({ code }) => {
      if (socket === this.socket) this.lost(code);
    };
  };

  /** A lost network often gives no error, only silence. The server sends a keepalive every 15 s. */
  private watchSilence(): void {
    clearTimeout(this.silence);
    this.silence = setTimeout(() => this.lost(), this.options.silenceMs);
  }

  private lost(code = 0): void {
    this.drop();
    if (this.closed) return;
    const final = FINAL_CODES[code];
    if (final) {
      this.close();
      this.options.onStatus(final);
      return;
    }
    this.options.onStatus("reconnecting");
    // Half of the wait is random, so that every browser doesn't come back at once after an API restart.
    this.retry = setTimeout(this.connect, this.delay * (0.5 + Math.random() / 2));
    this.delay = Math.min(this.delay * 2, this.options.maxDelayMs);
  }
}
