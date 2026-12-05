"""Setup wizard progress, kept in `app_state` so an interrupted setup continues where it
stopped (closed browser, restart, crash)."""

import json
from dataclasses import asdict, dataclass, replace
from typing import Literal

from localmind.core.config import Settings
from localmind.db import Database

SetupStep = Literal[
    "welcome", "hardware", "model", "download", "business", "assistant", "documents", "ready"
]
STEPS: tuple[SetupStep, ...] = (
    "welcome", "hardware", "model", "download", "business", "assistant", "documents", "ready",
)  # fmt: skip
_KEY = "setup"


@dataclass(frozen=True, slots=True)
class SetupState:
    completed: bool = False
    step: SetupStep = "welcome"
    # The chat model chosen in the wizard; None keeps the configured default.
    chat_model: str | None = None


class SetupRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self) -> SetupState:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT value FROM app_state WHERE key = ?", (_KEY,)).fetchone()
            if row is None:
                # Installations from before Phase 7 were configured without the wizard.
                existing = conn.execute(
                    "SELECT EXISTS (SELECT 1 FROM business_profile) "
                    "OR EXISTS (SELECT 1 FROM documents) OR EXISTS (SELECT 1 FROM conversations)"
                ).fetchone()[0]
                return SetupState(completed=bool(existing), step="ready" if existing else "welcome")
        try:
            raw = json.loads(row[0])
            step: SetupStep = raw["step"] if raw.get("step") in STEPS else "welcome"
            return SetupState(bool(raw.get("completed")), step, raw.get("chat_model"))
        except (ValueError, AttributeError):
            return SetupState()

    def save(self, state: SetupState) -> SetupState:
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO app_state (key, value) VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (_KEY, json.dumps(asdict(state))),
            )
        return state

    def update(self, **changes: object) -> SetupState:
        return self.save(replace(self.get(), **changes))  # type: ignore[arg-type]


def apply_setup_choices(settings: Settings, db: Database) -> Settings:
    """Settings with the chat model chosen in the setup wizard, if one was chosen."""
    chosen = SetupRepository(db).get().chat_model
    return settings.model_copy(update={"default_model": chosen}) if chosen else settings
