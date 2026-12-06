"""SQLite storage for the profile, the plans and the feedback (Repository pattern, ARCHITECTURE.md §9).

This is the only module that contains SQL. Each row holds one domain object as JSON, written and read
by Pydantic, so a new field in `models.py` needs no change here.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from os import PathLike

from fitness.domain.models import Feedback, UserProfile, WorkoutPlan
from fitness.domain.ports import TrainingRepository

# One profile (single user), every plan ever accepted, every rated exercise. Nothing is ever deleted,
# so the id gives the order in which rows were saved.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plans (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY, data TEXT NOT NULL);
"""


class SqliteRepository(TrainingRepository):
    """Keeps the training data in one SQLite file.

    Every call opens its own connection and closes it again. Streamlit runs each rerun in a different
    thread, and a connection may only be used by the thread that opened it. An open connection also
    locks the file on Windows.
    """

    def __init__(self, path: str | PathLike[str]) -> None:
        self._path = path
        with self._connection() as connection:
            connection.executescript(_SCHEMA)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """Commit on success, roll back on error, always close.

        `with connection:` alone commits or rolls back but leaves the connection open.
        """
        connection = sqlite3.connect(self._path)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def save_profile(self, profile: UserProfile) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO profile (id, data) VALUES (1, ?)", (profile.model_dump_json(),)
            )

    def load_profile(self) -> UserProfile | None:
        with self._connection() as connection:
            row = connection.execute("SELECT data FROM profile WHERE id = 1").fetchone()
        return None if row is None else UserProfile.model_validate_json(row[0])

    def save_plan(self, plan: WorkoutPlan) -> None:
        with self._connection() as connection:
            connection.execute("INSERT INTO plans (data) VALUES (?)", (plan.model_dump_json(),))

    def latest_plan(self) -> WorkoutPlan | None:
        with self._connection() as connection:
            row = connection.execute("SELECT data FROM plans ORDER BY id DESC LIMIT 1").fetchone()
        return None if row is None else WorkoutPlan.model_validate_json(row[0])

    def add_feedback(self, items: list[Feedback]) -> None:
        with self._connection() as connection:
            connection.executemany(
                "INSERT INTO feedback (data) VALUES (?)", [(item.model_dump_json(),) for item in items]
            )

    def all_feedback(self) -> list[Feedback]:
        with self._connection() as connection:
            rows = connection.execute("SELECT data FROM feedback ORDER BY id").fetchall()
        return [Feedback.model_validate_json(data) for (data,) in rows]
