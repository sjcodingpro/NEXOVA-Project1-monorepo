# Support chat over WebSocket (Real-Time Systems, Part 2)

Clients talk to the first-line support agent and see each answer as it is written. Writing again while it
answers stops it and starts a new answer. Requirements: [nexova-BRIEFING.md](nexova-BRIEFING.md).

The agent's graph, prompts, tools and memory are the same. Only the channel is new.

## How it works

```
browser ──user_message / interrupt_requested──▶ WS /ws/chat/{session_id} ──▶ ChatService ──▶ agent (one thread)
browser ◀──────────── its own queue ◀── channel chat.<session_id> ◀── tokens ◀──────────────────┘
```

| Part | File |
| --- | --- |
| Socket, authentication, `POST /chat/sessions` and `/close` | `services/api/app/chat/router.py` |
| Turns, interruption, snapshots | `services/api/app/chat/service.py` |
| Pub/sub in memory, one channel per session | `services/api/app/chat/bus.py` |
| Stored conversations (Redis, 30 days) | `services/api/app/chat/store.py` |
| The agent's answer as a stream that can be stopped | `services/agent/streaming.py`, `data/pipelines/rag.py` |
| Chat page at `/support-chat` | `uis/backoffice/components/SupportChat.tsx`, `lib/chat-socket.ts`, `lib/chat-state.ts` |

## Connecting

1. `POST /chat/sessions` creates the `ChatSession`. The server sets `client_id`.
2. Open `WS /ws/chat/{session_id}` with the backoffice JWT, in `?token=` or in a first frame:
   `{"event": "authenticate", "data": {"token": "..."}}`. The UI uses the frame, which keeps the token out of logs.
3. The first event is always `session_snapshot`, with the whole conversation.

Close codes: `4401` log in again (also when the token expires), `4404` not found or someone else's, `1013` try again.
Only the session's client can write. An `admin` can watch.

## Events

The BRIEFING's six, with its fields: `user_message`, `interrupt_requested`, `token_chunk`,
`generation_interrupted`, `generation_completed` and `session_snapshot`.

- The server repeats each `user_message` to everyone connected, with its `message_id`.
- `sequence` starts at 1 in each answer.
- `interrupt_requested` with an empty `new_input` only stops the answer.
- Added: `generation_failed` (`message_id`, `error`), `error` (`message`, only to whoever sent the bad frame) and
  `keepalive` every 15 s.
- Each message in a snapshot has a `status`: `streaming`, `completed`, `interrupted` or `failed`.

## Design questions

**Why WebSockets and not SSE?** SSE only goes from server to client. Here the client has to speak while the server is
still sending, and its message changes what the server is doing. With SSE, each interruption would be a separate HTTP
request that has to be matched with the open stream. One socket carries both directions, in order.

**Several people in one session, one call to the agent.** Connections never call the agent. The session does, once per
turn, and publishes to `chat.<session_id>`. Each connection has its own queue on that channel. Someone who joins in the
middle of an answer gets the snapshot with the text so far and then the next tokens.

**Stopping the stream or LangGraph's `interrupt()`?** `interrupt()` isn't used: it pauses a graph between steps to
resume it later, and would not stop a model that is already writing. An interruption here sets a stop signal, the
thread leaves the model call and the HTTP stream to the model is closed. Any token that was on its way is dropped,
because its generation is no longer the current one. The partial message stays, marked `interrupted`, and `new_input`
starts a new turn with its own message.

## Decisions

- **LangGraph mode `custom`.** `messages` only sees LangChain models, and the agent's nodes call the OpenAI client.
- **The output guard still applies.** The guard used to check the finished answer. Now it checks the text before it is
  shown, and the last 100 or so characters are held back until they are known to be safe. If the final answer differs
  from what was shown, a `session_snapshot` corrects it.
- **Fixed answers arrive at once.** "I don't have information about that" isn't written by the model.

## Limits

- The agent answers each question on its own, as before: it doesn't remember earlier messages in the chat. `new_input`
  should be a full question.
- Pub/sub and running answers live in one API process. With several, the channel would need Redis.
- If the API restarts during an answer, it is kept as `interrupted`.

## Try it

1. `docker compose up`, log in to http://localhost:3001 and open **Support Chat**.
2. **Streaming:** ask "How does Nexova's hiring process work step by step, with the deadlines for each stage?".
3. **Interrupt:** ask it again and, while it writes, send "actually my question was about the training programs". The first
   answer stays, marked Interrupted, and the new one is a separate message.
4. **Reconnect:** run `docker compose restart backend`. The page says "Reconnecting…" and comes back with the history.
5. **Two viewers:** open the same URL in a second tab. Both show the same tokens.

Tests:

```bash
uv run --project services/api pytest tests/services/test_ws_chat.py
node --test tests/uis/*.test.ts
```
