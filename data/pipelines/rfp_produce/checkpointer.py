"""Where paused approvals are stored. They survive restarts: PostgreSQL in the app, a SQLite file in tests."""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy.engine import Engine

TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def thread_id(ticket_id: str, department: str | None = None) -> str:
    """One thread per ticket and department, so neither tickets nor departments share a checkpoint."""
    return f"rfp-{ticket_id}:{department}" if department else f"rfp-{ticket_id}"


@contextmanager
def open_checkpointer(engine: Engine):
    if engine.dialect.name == "sqlite":
        import sqlite3

        from langgraph.checkpoint.sqlite import SqliteSaver

        if not engine.url.database:
            raise RuntimeError("approvals need a database file: an in-memory one would lose the paused state")
        connection = sqlite3.connect(f"{engine.url.database}.checkpoints", check_same_thread=False)
        saver = SqliteSaver(connection)
    else:
        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver
        from psycopg.rows import dict_row

        url = engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
        # Supabase's transaction pooler doesn't support prepared statements.
        connection = psycopg.connect(url, autocommit=True, prepare_threshold=None, row_factory=dict_row)
        saver = PostgresSaver(connection)
    try:
        yield saver
    finally:
        connection.close()


def create_checkpoint_tables(engine: Engine) -> None:
    """Run once, when the API starts. SQLite creates its tables by itself."""
    if engine.dialect.name == "sqlite":
        return
    with open_checkpointer(engine) as saver:
        saver.setup()
        for table in TABLES:  # same reason as in rfp_intake/models.py: Supabase publishes public tables
            saver.conn.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
