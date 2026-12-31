"""LangGraph memory follows the application's database backend."""

import sqlite3
from pathlib import Path

from sqlalchemy.engine import make_url
from langgraph.checkpoint.sqlite import SqliteSaver

from app.config import settings


class ConversationStore:
    def __init__(self, database_url: str):
        url = make_url(database_url)
        self.pool = None
        if url.get_backend_name() in {"postgres", "postgresql"}:
            from langgraph.checkpoint.postgres import PostgresSaver
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            # Share the database, not SQLAlchemy's transaction. LangGraph migrations
            # include CREATE INDEX CONCURRENTLY and need autocommit.
            self.pool = ConnectionPool(
                url.set(drivername="postgresql").render_as_string(hide_password=False),
                min_size=1,
                max_size=3,
                open=False,
                timeout=10,
                check=ConnectionPool.check_connection,
                kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None},
            )
            self.saver = PostgresSaver(self.pool)
        else:
            Path("data").mkdir(exist_ok=True)
            self.sqlite = sqlite3.connect("data/checkpoints.db", check_same_thread=False)
            self.saver = SqliteSaver(self.sqlite)

    def setup(self):
        if self.pool:
            self.pool.open(wait=True)
        self.saver.setup()

    def close(self):
        if self.pool:
            self.pool.close()

    def threads(self):
        query = """SELECT thread_id FROM checkpoints WHERE checkpoint_ns = ''
                   GROUP BY thread_id ORDER BY MAX(checkpoint_id) DESC LIMIT 100"""
        if self.pool:
            with self.pool.connection() as conn:
                return [r["thread_id"] for r in conn.execute(query)]
        self.saver.setup()
        with self.saver.lock:
            return [r[0] for r in self.sqlite.execute(query)]


store = ConversationStore(settings.DATABASE_URL)
