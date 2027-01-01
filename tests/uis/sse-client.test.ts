// Run with: node --test tests/uis/*.test.ts   (Node 24, no dependencies)
import assert from "node:assert/strict";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { test, type TestContext } from "node:test";
import { addArrival, readArrival, withArrivals } from "../../uis/backoffice/lib/rfp-arrivals.ts";
import { followEvents, SseParser, type SseEvent } from "../../uis/backoffice/lib/sse.ts";

const frame = (id: string, ticket: string) =>
  `id: ${id}\nevent: rfp_ticket_created\ndata: ${JSON.stringify({ ticket_id: ticket, status: "analyzing" })}\n\n`;

type Handler = (req: IncomingMessage, res: ServerResponse, attempt: number) => void;

/** A server that answers each connection as `handler` says, and a client following it. */
async function follow(t: TestContext, handler: Handler, options = {}) {
  const requests: { at: number; headers: IncomingMessage["headers"] }[] = [];
  const server = createServer((req, res) => {
    requests.push({ at: performance.now(), headers: req.headers });
    handler(req, res, requests.length);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const stop = new AbortController();
  const events: SseEvent[] = [];
  const statuses: string[] = [];
  const finished = followEvents({
    url: `http://127.0.0.1:${(server.address() as AddressInfo).port}/events/stream`,
    headers: () => ({ Authorization: "Bearer token" }),
    onEvent: (event) => events.push(event),
    onStatus: (status) => statuses.push(status),
    signal: stop.signal,
    firstDelayMs: 40,
    maxDelayMs: 160,
    ...options,
  });
  t.after(async () => {
    stop.abort();
    server.closeAllConnections();
    server.close();
    await finished;
  });
  return { requests, events, statuses, finished };
}

const open = (res: ServerResponse) => res.writeHead(200, { "Content-Type": "text/event-stream" });

async function until(condition: () => boolean) {
  for (let i = 0; i < 300 && !condition(); i++) await new Promise((r) => setTimeout(r, 10));
  assert.ok(condition(), "timed out");
}

test("the parser doesn't depend on where the chunks are cut", () => {
  const text = `: connected\nid: 1-0\n\n${frame("2-0", "a")}: keepalive\n\n${frame("3-0", "ñ")}`;
  for (const size of [1, 2, 7, text.length]) {
    const parser = new SseParser();
    const events: SseEvent[] = [];
    for (let i = 0; i < text.length; i += size) events.push(...parser.push(text.slice(i, i + size)));
    assert.deepEqual(events.map((e) => [e.id, e.event]), [["2-0", "rfp_ticket_created"], ["3-0", "rfp_ticket_created"]]);
    assert.equal(readArrival(events[1])?.ticket_id, "ñ");
  }
});

test("a dropped stream reconnects, recovers what was missed and shows each ticket once", async (t) => {
  const { requests, events, statuses } = await follow(t, (_req, res, attempt) => {
    open(res);
    if (attempt === 1) {
      res.write(`: connected\nid: 1-0\n\n${frame("2-0", "first")}`);
      setTimeout(() => res.destroy(), 20);
    } else {
      res.write(frame("2-0", "first") + frame("3-0", "missed")); // even if the server repeats one
    }
  });
  await until(() => events.length === 3);
  assert.equal(requests[0].headers.authorization, "Bearer token");
  assert.equal(requests[0].headers["last-event-id"], undefined);
  assert.equal(requests[1].headers["last-event-id"], "2-0");
  assert.deepEqual(statuses, ["live", "reconnecting", "live"]);
  const shown = events.map(readArrival).reduce((list, ticket) => addArrival(list, ticket!), [] as never[]);
  assert.deepEqual(shown.map((a: { ticket_id: string }) => a.ticket_id), ["missed", "first"]);
});

test("the wait grows with each failure, up to a limit", async (t) => {
  t.mock.method(Math, "random", () => 1);
  const timers = t.mock.method(globalThis, "setTimeout");
  const { requests } = await follow(t, (_req, res) => res.writeHead(503).end());
  await until(() => requests.length === 6);
  const waits = timers.mock.calls.map((call) => call.arguments[1]).filter((ms) => [40, 80, 160, 320, 640].includes(ms as number)); // not those of fetch
  assert.deepEqual(waits.slice(0, 5), [40, 80, 160, 160, 160]);
});

test("a connection that goes silent is replaced", async (t) => {
  const { requests, statuses } = await follow(t, (_req, res) => void open(res).write(": connected\n\n"), { silenceMs: 60 });
  await until(() => requests.length >= 2);
  assert.deepEqual(statuses.slice(0, 2), ["live", "reconnecting"]);
});

test("an expired session stops the stream and says so", async (t) => {
  const { requests, statuses, finished } = await follow(t, (_req, res) => res.writeHead(401).end());
  await finished;
  assert.deepEqual([requests.length, statuses], [1, ["signed_out"]]);
});

test("other events are not taken for an RFP", () => {
  assert.equal(readArrival({ id: "1-0", event: "kpi_threshold_alert", data: '{"ticket_id":"x"}' }), null);
  assert.equal(readArrival({ id: "1-0", event: "rfp_ticket_created", data: "{broken" }), null);
});

test("the list gets a row for a new ticket only", () => {
  const arrival = {
    ticket_id: "b", rfp_id: "r", client_name: "NubeSoft", client_hq: "Miami" as const,
    services_requested: ["soporte"], status: "analyzing" as const, created_at: "2026-07-24T14:32:00Z",
  };
  const list = withArrivals([], [arrival]);
  assert.deepEqual([list.length, list[0].client_name, list[0].status], [1, "NubeSoft", "analyzing"]);
  assert.equal(withArrivals(list, [arrival]), list);
});
