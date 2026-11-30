"""The agent's own chat-model call: system policy and user content in separate roles, JSON output.

Since the guardrails (Milestone 8 Part 2) every agent generation goes through ONE function,
rag.chat(system_prompt, user_message), which never merges user or retrieved text into the system
role. The JSON shape is requested by the prompt (self_eval.SELF_EVAL_CONTRACT) and parsed
tolerantly by self_eval.parse_turn: plain text becomes the reply, never a memory proposal.
Unit tests replace `chat_json` (memory) or `rag.chat` (guardrails).
"""
from __future__ import annotations

from data.pipelines import rag as rag_pipeline


def chat_json(system_prompt: str, user_message: str) -> str:
    """One model call that should return the {"reply", "memory_proposal"} JSON object."""
    return rag_pipeline.chat(system_prompt, user_message)
