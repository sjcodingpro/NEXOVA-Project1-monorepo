// Server-Sent Events over fetch. EventSource can't send the Authorization header that the API needs.
// No imports, so that tests/uis can run this file in Node as it is.

export interface SseEvent {
  id: string;
  event: string;
  data: string;
}

export type StreamStatus = "live" | "reconnecting" | "signed_out";

interface FollowOptions {
  url: string;
  headers: () => Record<string, string>; // called on every attempt: the token may have changed
  onEvent: (event: SseEvent) => void;
  onStatus: (status: StreamStatus) => void;
  signal: AbortSignal;
  firstDelayMs?: number;
  maxDelayMs?: number;
  silenceMs?: number;
}

/** Turns chunks of text, cut anywhere, into events. */
export class SseParser {
  lastEventId = "";
  private buffer = "";

  push(chunk: string): SseEvent[] {
    this.buffer += chunk;
    const blocks = this.buffer.split(/\r?\n\r?\n/);
    this.buffer = blocks.pop() ?? "";
    return blocks.flatMap((block) => this.parse(block));
  }

  private parse(block: string): SseEvent[] {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      const colon = line.indexOf(":");
      if (colon === 0) continue; // a comment: the keep-alive
      const field = colon < 0 ? line : line.slice(0, colon);
      const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "id") this.lastEventId = value;
      else if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
    return data.length ? [{ id: this.lastEventId, event, data: data.join("\n") }] : [];
  }
}

/** Waits, but not once the browser is back online or the caller has stopped. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      globalThis.removeEventListener?.("online", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", done);
    globalThis.addEventListener?.("online", done);
  });
}

/**
 * Follows a stream until `signal` aborts or the session ends. When the connection drops it tries again after
 * 1 s, 2 s, 4 s… up to 30 s, and sends the id of the last event so the server replays what was missed.
 */
export async function followEvents({
  url, headers, onEvent, onStatus, signal, firstDelayMs = 1000, maxDelayMs = 30_000, silenceMs = 40_000,
}: FollowOptions): Promise<void> {
  let lastEventId = "";
  let delay = firstDelayMs;

  while (!signal.aborted) {
    const attempt = new AbortController();
    const drop = () => attempt.abort();
    signal.addEventListener("abort", drop);
    globalThis.addEventListener?.("online", drop); // a connection from before the outage may be dead
    // A lost network often gives no error, only silence. The server sends a keep-alive every 15 s.
    let silence = setTimeout(drop, silenceMs);
    try {
      const res = await fetch(url, {
        headers: { ...headers(), Accept: "text/event-stream", ...(lastEventId ? { "Last-Event-ID": lastEventId } : {}) },
        cache: "no-store",
        signal: attempt.signal,
      });
      if (res.status === 401) {
        onStatus("signed_out");
        return;
      }
      if (!res.ok || !res.body || !res.headers.get("content-type")?.includes("text/event-stream")) {
        throw new Error("Not an event stream");
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      const parser = new SseParser();
      parser.lastEventId = lastEventId;
      let live = false;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        clearTimeout(silence);
        silence = setTimeout(drop, silenceMs);
        if (!live) {
          live = true;
          delay = firstDelayMs;
          onStatus("live");
        }
        const events = parser.push(decoder.decode(value, { stream: true }));
        lastEventId = parser.lastEventId;
        events.forEach(onEvent);
      }
    } catch {
      // dropped or refused: try again below
    } finally {
      clearTimeout(silence);
      signal.removeEventListener("abort", drop);
      globalThis.removeEventListener?.("online", drop);
    }
    if (signal.aborted) return;
    onStatus("reconnecting");
    // Half of the wait is random, so that every browser doesn't come back at once after an API restart.
    await pause(delay * (0.5 + Math.random() / 2), signal);
    delay = Math.min(delay * 2, maxDelayMs);
  }
}
