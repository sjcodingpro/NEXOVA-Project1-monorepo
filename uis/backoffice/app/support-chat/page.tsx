"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import SupportChat from "@/components/SupportChat";
import { closeChatSession, createChatSession, lastChatSession, rememberChatSession } from "@/lib/chat-api";

export default function SupportChatPage() {
  return (
    <div className="max-w-3xl mx-auto px-6 py-10">
      <h1 className="text-2xl font-semibold">Support Chat</h1>
      <p className="text-slate-400 text-sm mt-2 max-w-xl">
        Talk to Nexova&apos;s first-line support agent. You can write again while it is answering: it stops and
        answers your new message.
      </p>
      <Suspense fallback={<p className="mt-6 text-sm text-slate-400">Loading the conversation…</p>}>
        <Conversation />
      </Suspense>
    </div>
  );
}

/** The conversation's id lives in the URL, so a reload or a second tab opens the same one. */
function Conversation() {
  const router = useRouter();
  const sessionId = useSearchParams().get("session");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const last = lastChatSession();
    if (!sessionId && last) router.replace(`/support-chat?session=${encodeURIComponent(last)}`);
  }, [router, sessionId]);

  async function start(previous?: string) {
    setStarting(true);
    setError(null);
    try {
      const session = await createChatSession();
      rememberChatSession(session.session_id);
      router.replace(`/support-chat?session=${encodeURIComponent(session.session_id)}`);
      if (previous) await closeChatSession(previous).catch(() => {}); // the new one is already open
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "The chat couldn't be opened.");
    } finally {
      setStarting(false);
    }
  }

  return (
    <>
      {error && (
        <p role="alert" className="mt-4 rounded-lg border border-red-900 bg-red-950/40 px-4 py-3 text-sm text-red-200">
          {error}
        </p>
      )}
      {sessionId ? (
        <SupportChat key={sessionId} sessionId={sessionId} starting={starting} onNew={start} />
      ) : (
        <button
          onClick={() => void start()}
          disabled={starting}
          className="mt-6 rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
        >
          {starting ? "Starting…" : "Start a conversation"}
        </button>
      )}
    </>
  );
}
