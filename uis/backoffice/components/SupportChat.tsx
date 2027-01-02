"use client";

import { FormEvent, useEffect, useReducer, useRef, useState } from "react";
import Link from "next/link";
import { currentUserId, getToken } from "@/lib/auth";
import { chatSocketUrl } from "@/lib/chat-api";
import { CONNECTION_LABELS, MESSAGE_LABELS, SESSION_LABELS } from "@/lib/chat-labels";
import { ChatSocket, type ChatStatus } from "@/lib/chat-socket";
import { EMPTY_CHAT, isAnswering, reduceChat } from "@/lib/chat-state";
import type { ChatMessage } from "@/types/chat";

interface Props {
  sessionId: string;
  starting: boolean;
  onNew: (previous?: string) => void;
}

export default function SupportChat({ sessionId, starting, onNew }: Props) {
  const [chat, dispatch] = useReducer(reduceChat, EMPTY_CHAT);
  const [status, setStatus] = useState<ChatStatus>("connecting");
  const [draft, setDraft] = useState("");
  const socket = useRef<ChatSocket | null>(null);
  const sent = useRef<string | null>(null); // kept in the box until the server confirms it

  useEffect(() => {
    const connection = new ChatSocket({
      url: chatSocketUrl(sessionId),
      token: () => getToken() ?? "",
      onStatus: setStatus,
      onEvent: (event) => {
        dispatch(event);
        const confirmed =
          event.event === "user_message" ? event.data.text
          : event.event === "session_snapshot" ? event.data.messages.findLast((m) => m.role === "user")?.content
          : null;
        if (sent.current !== null && confirmed === sent.current) {
          const text = sent.current;
          setDraft((current) => (current.trim() === text ? "" : current));
        }
        if (confirmed !== null || event.event === "error") sent.current = null;
      },
    });
    socket.current = connection;
    return () => connection.close();
  }, [sessionId]);

  const answering = isAnswering(chat);
  const owner = chat.session !== null && chat.session.user_id === currentUserId();
  const closed = chat.session?.status === "closed";
  const canWrite = owner && !closed;
  const text = draft.trim();

  function send() {
    if (!text || sent.current !== null) return;
    const delivered = socket.current?.send(
      answering
        ? { event: "interrupt_requested", data: { session_id: sessionId, new_input: text } }
        : { event: "user_message", data: { session_id: sessionId, text } },
    );
    if (delivered) sent.current = text;
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    send();
  }

  if (status === "not_found") {
    return (
      <div className="mt-6 rounded-lg border border-slate-800 bg-slate-900/50 px-5 py-4 text-sm">
        <p>This conversation doesn&apos;t exist any more, or it belongs to another account.</p>
        <button onClick={() => onNew()} disabled={starting} className="mt-3 underline hover:text-white disabled:opacity-50">
          Start a new conversation
        </button>
      </div>
    );
  }

  return (
    <section className="mt-6" aria-label="Conversation">
      <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-400">
        <p role="status">
          {CONNECTION_LABELS[status]}
          {status === "live" && chat.session && ` · ${SESSION_LABELS[chat.session.status]}`}
          {status === "signed_out" && (
            <>
              .{" "}
              <Link href="/login" className="underline">
                Log in again
              </Link>
            </>
          )}
        </p>
        {owner && (
          <button
            onClick={() => onNew(closed ? undefined : sessionId)}
            disabled={starting}
            className="underline hover:text-white disabled:opacity-50"
          >
            {starting ? "Starting…" : "New conversation"}
          </button>
        )}
      </div>

      <Messages messages={chat.messages} />

      {chat.error && (
        <p role="alert" className="mt-3 text-sm text-red-300">
          {chat.error}
        </p>
      )}

      {chat.session && !canWrite && (
        <p className="mt-4 text-sm text-slate-400">
          {closed ? "This conversation is closed." : "You are watching this conversation. Only the client can write in it."}
        </p>
      )}

      {canWrite && (
        <form onSubmit={onSubmit} className="mt-4">
          <label htmlFor="message" className="sr-only">
            Your message
          </label>
          <textarea
            id="message"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send();
              }
            }}
            rows={2}
            maxLength={1000}
            placeholder={answering ? "Write to interrupt and change the question…" : "Write your question…"}
            className="w-full rounded-lg border border-slate-700 bg-slate-900 px-4 py-3 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
          />
          <div className="mt-3 flex items-center gap-3">
            <button
              type="submit"
              disabled={!text || status !== "live"}
              className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {answering ? "Interrupt and send" : "Send"}
            </button>
            {answering && (
              <button
                type="button"
                disabled={status !== "live"}
                onClick={() =>
                  socket.current?.send({ event: "interrupt_requested", data: { session_id: sessionId, new_input: "" } })
                }
                className="rounded-lg border border-slate-600 px-4 py-2 text-sm text-slate-200 hover:border-slate-400 disabled:opacity-50"
              >
                Stop
              </button>
            )}
          </div>
        </form>
      )}
    </section>
  );
}

function Messages({ messages }: { messages: ChatMessage[] }) {
  const box = useRef<HTMLDivElement>(null);
  const following = useRef(true); // until the reader scrolls up

  useEffect(() => {
    if (box.current && following.current) box.current.scrollTop = box.current.scrollHeight;
  }, [messages]);

  return (
    <div
      ref={box}
      role="log"
      aria-busy={messages.at(-1)?.status === "streaming"} // read out once, when the answer is complete
      tabIndex={0}
      onScroll={({ currentTarget: el }) => {
        following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
      }}
      className="mt-3 flex h-[50vh] flex-col gap-3 overflow-y-auto rounded-lg border border-slate-800 bg-slate-900/50 p-4"
    >
      {messages.length === 0 && <p className="text-sm text-slate-500">No messages yet.</p>}
      {messages.map((message, index) => (
        <Message key={index} message={message} />
      ))}
    </div>
  );
}

function Message({ message }: { message: ChatMessage }) {
  const mine = message.role === "user";
  const label = MESSAGE_LABELS[message.status];
  const streaming = message.status === "streaming";
  return (
    <article
      className={`max-w-[85%] rounded-lg px-4 py-3 text-sm leading-relaxed ${
        mine ? "self-end bg-sky-900/60" : "self-start border border-slate-700 bg-slate-900"
      }`}
    >
      <p className="text-xs text-slate-400">{mine ? "Client" : "Support agent"}</p>
      <p className="mt-1 whitespace-pre-wrap break-words">
        {message.content || (streaming && <span className="text-slate-400">Looking into it…</span>)}
        {streaming && message.content && <span aria-hidden className="ml-0.5 animate-pulse">▍</span>}
      </p>
      {label && <p className="mt-2 text-xs font-medium text-amber-300">{label}</p>}
    </article>
  );
}
