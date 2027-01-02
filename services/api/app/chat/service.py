"""Chat sessions: one answer at a time, produced once and published to everyone who is listening.

Everything here runs on the event loop except the agent, which is blocking and runs in a thread. A generation
only reaches the channel while it is the session's current one, so after an interruption none of its tokens
can appear, whatever its thread is still doing.
"""
import asyncio
import logging
import threading
from dataclasses import dataclass, field

from app.chat import store
from app.chat.bus import Bus
from app.chat.schemas import ChatMessage, ChatSession, Conversation, event
from services.agent.harness.policy import SupportSession, default_client_id
from services.agent.streaming import stream_agent

logger = logging.getLogger("nexova_api.chat")

# How long a new turn waits for the thread of the interrupted one. It normally ends with the next token.
STOP_TIMEOUT_SECONDS = 10

ERRORS = {
    "retrieval_failed": "I couldn't search the support information right now. Please try again.",
    "generation_failed": "I couldn't finish this answer. Please try again.",
}
DEFAULT_ERROR = "Something went wrong with this answer. Please try again."


@dataclass(eq=False)
class Generation:
    message: ChatMessage
    stop: threading.Event = field(default_factory=threading.Event)
    task: asyncio.Task | None = None
    sequence: int = 0


@dataclass(eq=False)
class LiveChat:
    """A conversation that someone has open, or that is being answered."""
    conversation: Conversation
    generation: Generation | None = None
    saving: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def session(self) -> ChatSession:
        return self.conversation.session

    @property
    def channel(self) -> str:
        return f"chat.{self.session.session_id}"


class ChatService:
    def __init__(self) -> None:
        self.bus = Bus()
        self._live: dict[str, LiveChat] = {}

    # --- sessions ----------------------------------------------------------------------------
    async def create(self, user_id: str) -> ChatSession:
        # The account isn't the customer's to choose: it decides whose support data the agent may use.
        session = ChatSession(user_id=user_id, client_id=default_client_id())
        await asyncio.to_thread(store.save, session.session_id, Conversation(session=session).model_dump_json())
        return session

    async def open(self, session_id: str) -> LiveChat | None:
        if chat := self._live.get(session_id):
            return chat
        conversation = await asyncio.to_thread(store.load, session_id)
        if conversation is None:
            return None
        for message in conversation.messages:
            if message.status == "streaming":  # the API stopped in the middle of this answer
                message.status = "interrupted"
        return self._live.setdefault(session_id, LiveChat(conversation))

    def join(self, chat: LiveChat) -> asyncio.Queue:
        """The snapshot first, then everything that happens after it."""
        queue = self.bus.subscribe(chat.channel)
        queue.put_nowait(self._snapshot(chat))
        return queue

    async def leave(self, chat: LiveChat, queue: asyncio.Queue) -> None:
        self.bus.unsubscribe(chat.channel, queue)
        self._forget(chat)

    async def close(self, chat: LiveChat) -> None:
        self._stop(chat)
        chat.session.status = "closed"
        self._publish_snapshot(chat)
        await self._save(chat)
        self._forget(chat)

    # --- turns -------------------------------------------------------------------------------
    async def send(self, chat: LiveChat, text: str) -> None:
        """A new turn. If an answer is being written, it stops there."""
        previous = self._stop(chat)
        if text:
            answer = ChatMessage(role="assistant", status="streaming")
            question = ChatMessage(role="user", content=text)
            chat.conversation.messages += [question, answer]
            chat.session.status = "active"
            self._publish(chat, "user_message", message_id=question.message_id, text=text)
            generation = chat.generation = Generation(answer)
            generation.task = asyncio.create_task(self._generate(chat, generation, text, previous))
        await self._save(chat)

    def _stop(self, chat: LiveChat) -> Generation | None:
        generation, chat.generation = chat.generation, None
        if generation:
            generation.stop.set()  # the thread closes the model's stream
            generation.message.status = "interrupted"
            chat.session.status = "interrupted"
            self._publish(chat, "generation_interrupted", message_id=generation.message.message_id,
                          status="interrupted")
        return generation

    async def _generate(self, chat: LiveChat, generation: Generation, text: str, previous: Generation | None) -> None:
        loop, message = asyncio.get_running_loop(), generation.message
        session = SupportSession(client_id=chat.session.client_id, session_id=chat.session.session_id)
        try:
            if previous and previous.task:
                await asyncio.wait({previous.task}, timeout=STOP_TIMEOUT_SECONDS)
            result = await asyncio.to_thread(
                stream_agent, text, session,
                lambda piece: loop.call_soon_threadsafe(self._token, chat, generation, piece), generation.stop)
            error = result.error if result else None
        except Exception:
            logger.exception("chat %s: the agent failed", chat.session.session_id)
            result, error = None, "agent_failed"
        if chat.generation is not generation:
            return  # interrupted: already announced
        chat.generation = None
        if error:
            message.status = "failed"
            self._publish(chat, "generation_failed", message_id=message.message_id,
                          error=ERRORS.get(error, DEFAULT_ERROR))
        else:
            message.status = "completed"
            if message.content != result.answer:  # the output guard changed what was being shown
                message.content = result.answer
                self._publish_snapshot(chat)
            self._publish(chat, "generation_completed", message_id=message.message_id)
        await self._save(chat)
        self._forget(chat)

    def _token(self, chat: LiveChat, generation: Generation, piece: str) -> None:
        if chat.generation is not generation:
            return
        generation.sequence += 1
        generation.message.content += piece
        self._publish(chat, "token_chunk", token=piece, sequence=generation.sequence)

    # --- helpers -----------------------------------------------------------------------------
    def _publish(self, chat: LiveChat, name: str, **data) -> None:
        self.bus.publish(chat.channel, event(name, chat.session.session_id, **data))

    def _snapshot(self, chat: LiveChat) -> dict:
        data = chat.session.model_dump(mode="json")
        return event("session_snapshot", **data,
                     messages=[m.model_dump(mode="json") for m in chat.conversation.messages])

    def _publish_snapshot(self, chat: LiveChat) -> None:
        self.bus.publish(chat.channel, self._snapshot(chat))

    async def _save(self, chat: LiveChat) -> None:
        async with chat.saving:  # in order, so that an older copy never lands last
            try:
                await asyncio.to_thread(store.save, chat.session.session_id, chat.conversation.model_dump_json())
            except Exception:  # the conversation goes on from memory
                logger.exception("chat %s could not be saved", chat.session.session_id)

    def _forget(self, chat: LiveChat) -> None:
        if not (chat.generation or chat.saving.locked() or self.bus.has_subscribers(chat.channel)):
            self._live.pop(chat.session.session_id, None)


chats = ChatService()
