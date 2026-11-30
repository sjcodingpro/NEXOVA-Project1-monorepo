"""The agent's own chat-model call: system policy and user content in separate roles, JSON output.

Uses the same OpenAI-compatible endpoint and generation model as the RAG pipeline
(rag._generation_client / rag.generation_model), but its own prompt: the support agent is not the
salesperson Q&A UI. Unit tests replace `chat_json`.
"""
from __future__ import annotations

from data.pipelines import rag as rag_pipeline


def chat_json(system_prompt: str, user_message: str) -> str:
    """One model call that should return a JSON object (self_eval parses and validates it)."""
    client = rag_pipeline._generation_client()
    kwargs = dict(model=rag_pipeline.generation_model(), temperature=0.2,
                  messages=[{"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_message}])
    try:
        response = client.chat.completions.create(response_format={"type": "json_object"}, **kwargs)
    except Exception as exc:  # endpoint without JSON mode: the prompt still asks for JSON
        if "response_format" not in str(exc) and "json" not in str(exc).lower():
            raise
        response = client.chat.completions.create(**kwargs)
    return (response.choices[0].message.content or "").strip()
