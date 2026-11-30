"""Protection harness for the Nexova support agent (Milestone 8 Part 2).

Layers, each with its own module and failure type:

    input_guards.py       security (instruction override, prompt/credential extraction, cross-account)
                          and content (commercial terms, personal chatbot use, casual -> redirect)
    external_content.py   security: RAG chunks and MCP tool text are sanitised, filtered per client
                          and wrapped as <untrusted_source> data, never merged into the system role
    output_guards.py      structural (shape, length, redirect present), security (prompt leak,
                          credentials) and content (other clients, commercial terms)
    observability.py      every block / redirect / sanitisation is logged with its failure type,
                          plus a per-session summary (API endpoint and CLI)
"""
