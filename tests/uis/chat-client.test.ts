// Run with: node --test tests/uis/*.test.ts   (Node 24, no dependencies)
import assert from "node:assert/strict";
import { test, type TestContext } from "node:test";
import { ChatSocket } from "../../uis/backoffice/lib/chat-socket.ts";
import { EMPTY_CHAT, isAnswering, reduceChat, type ChatState } from "../../uis/backoffice/lib/chat-state.ts";

const ID = "chat_0157";
const ev = (event: string, data = {}): any => ({ event, data: { session_id: ID, ...data } });
const snapshot = (messages: unknown[] = []) =>
  ev("session_snapshot", { agent_id: "first_line_support", user_id: "7", client_id: "c", status: "active", messages });
const play = (events: any[], from: ChatState = EMPTY_CHAT) => events.reduce(reduceChat, from);
const shown = (state: ChatState) => state.messages.map((m) => [m.role, m.content, m.status]);

class FakeSocket {
  static OPEN = 1;
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: any[] = [];
  url: string;
  onopen?: () => void;
  onmessage?: (e: { data: string }) => void;
  onclose?: (e: { code: number }) => void;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  send(text: string) { this.sent.push(JSON.parse(text)); }
  close() { this.readyState = 3; }
  open() { this.readyState = 1; this.onopen?.(); }
  receive(event: unknown) { this.onmessage?.({ data: JSON.stringify(event) }); }
  drop(code = 1006) { this.readyState = 3; this.onclose?.({ code }); }
}

/** A client on a fake socket and a fake clock. Math.random is fixed, so each wait is the full delay. */
function connect(t: TestContext) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  t.mock.method(Math, "random", () => 1);
  const original = globalThis.WebSocket;
  globalThis.WebSocket = FakeSocket as any;
  FakeSocket.all = [];
  const statuses: string[] = [];
  let state = EMPTY_CHAT;
  let token = "first";
  const client = new ChatSocket({
    url: `ws://api/ws/chat/${ID}`,
    token: () => token,
    onStatus: (s) => statuses.push(s),
    onEvent: (e) => { state = reduceChat(state, e); },
  });
  t.after(() => {
    client.close();
    globalThis.WebSocket = original;
  });
  return { client, statuses, state: () => state, setToken: (next: string) => { token = next; }, last: () => FakeSocket.all.at(-1)! };
}

test("an answer grows token by token and then completes", () => {
  let state = play([snapshot(), ev("user_message", { message_id: "msg_1", text: "Hi" })]);
  assert.ok(isAnswering(state));
  state = play([ev("token_chunk", { token: "Su", sequence: 1 })], state);
  assert.equal(state.messages[1].content, "Su");
  state = play([ev("token_chunk", { token: "re", sequence: 2 }), ev("generation_completed", { message_id: "msg_2" })], state);
  assert.deepEqual(shown(state), [["user", "Hi", "completed"], ["assistant", "Sure", "completed"]]);
  assert.equal(state.messages[1].message_id, "msg_2");
});

test("an interrupted answer stays, marked, and the redirected reply is a new message", () => {
  const state = play([
    snapshot(),
    ev("user_message", { message_id: "msg_1", text: "Hi" }),
    ev("token_chunk", { token: "Your plan", sequence: 1 }),
    ev("generation_interrupted", { message_id: "msg_2", status: "interrupted" }),
    ev("token_chunk", { token: " LATE", sequence: 2 }), // must not reach the closed message
    ev("user_message", { message_id: "msg_3", text: "the invoice" }),
    ev("token_chunk", { token: "Invoices", sequence: 1 }),
    ev("generation_completed", { message_id: "msg_4" }),
  ]);
  assert.deepEqual(shown(state), [
    ["user", "Hi", "completed"], ["assistant", "Your plan", "interrupted"],
    ["user", "the invoice", "completed"], ["assistant", "Invoices", "completed"],
  ]);
});

test("a failed answer and a refused message show their reason", () => {
  let state = play([snapshot(), ev("user_message", { message_id: "m", text: "Hi" }),
    ev("generation_failed", { message_id: "n", error: "Try again." })]);
  assert.deepEqual([state.messages[1].status, state.error], ["failed", "Try again."]);
  state = play([ev("error", { message: "Too long." })], state);
  assert.equal(state.error, "Too long.");
});

test("the token goes in the first frame, never in the URL, and nothing is sent before the snapshot", (t) => {
  const { client, last, statuses } = connect(t);
  const message = { event: "user_message" as const, data: { session_id: ID, text: "Hi" } };
  last().open();
  assert.deepEqual(last().sent, [{ event: "authenticate", data: { token: "first" } }]);
  assert.ok(!last().url.includes("first"));
  assert.equal(client.send(message), false);
  last().receive(snapshot());
  assert.equal(client.send(message), true);
  assert.deepEqual(last().sent[1], message);
  assert.deepEqual(statuses, ["connecting", "live"]);
});

test("after a drop it returns to the same conversation, and the answer goes on from the snapshot", (t) => {
  const { last, state, statuses, setToken } = connect(t);
  last().open();
  last().receive(snapshot());
  last().receive(ev("user_message", { message_id: "m", text: "Hi" }));
  last().receive(ev("token_chunk", { token: "Su", sequence: 1 }));
  setToken("renewed");
  last().drop();
  t.mock.timers.tick(1000);
  assert.equal(FakeSocket.all.length, 2);
  assert.equal(last().url, FakeSocket.all[0].url);
  last().open();
  assert.equal(last().sent[0].data.token, "renewed");
  last().receive(snapshot([
    { message_id: "m", role: "user", content: "Hi", status: "completed" },
    { message_id: "n", role: "assistant", content: "Sure, I", status: "streaming" },
  ]));
  last().receive(ev("token_chunk", { token: " can", sequence: 4 }));
  assert.deepEqual(shown(state()), [["user", "Hi", "completed"], ["assistant", "Sure, I can", "streaming"]]);
  assert.deepEqual(statuses, ["connecting", "live", "reconnecting", "live"]);
});

test("the wait doubles up to 30 s and starts again after a good connection", (t) => {
  const { last } = connect(t);
  for (const wait of [1000, 2000, 4000, 8000, 16_000, 30_000, 30_000]) {
    const attempts = FakeSocket.all.length;
    last().drop();
    t.mock.timers.tick(wait - 1);
    assert.equal(FakeSocket.all.length, attempts, `before ${wait} ms`);
    t.mock.timers.tick(1);
    assert.equal(FakeSocket.all.length, attempts + 1, `at ${wait} ms`);
  }
  last().open();
  last().receive(snapshot());
  const attempts = FakeSocket.all.length;
  last().drop();
  t.mock.timers.tick(1000);
  assert.equal(FakeSocket.all.length, attempts + 1);
});

test("a connection that goes silent is replaced; keepalives hold it", (t) => {
  const { last, statuses } = connect(t);
  last().open();
  last().receive(snapshot());
  for (let i = 0; i < 4; i++) {
    t.mock.timers.tick(15_000);
    last().receive(ev("keepalive"));
  }
  assert.equal(statuses.at(-1), "live");
  t.mock.timers.tick(40_000);
  assert.equal(statuses.at(-1), "reconnecting");
  t.mock.timers.tick(1000);
  assert.equal(FakeSocket.all.length, 2);
});

test("it doesn't insist when the session ended, the conversation isn't theirs or the page was left", (t) => {
  for (const [code, status] of [[4401, "signed_out"], [4404, "not_found"]] as const) {
    const { last, statuses } = connect(t);
    last().open();
    last().drop(code);
    t.mock.timers.tick(60_000);
    assert.equal(FakeSocket.all.length, 1);
    assert.equal(statuses.at(-1), status);
    t.mock.timers.reset();
    t.mock.restoreAll();
  }
  const { client } = connect(t);
  client.close();
  t.mock.timers.tick(60_000);
  assert.equal(FakeSocket.all.length, 1);
});
