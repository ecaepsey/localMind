import json
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime

from localmind.db import Database
from localmind.modules.assistant.models import (
    Assistant,
    AssistantConfiguration,
    BusinessProfile,
    KnowledgeSettings,
)

# One business profile; several assistants (Phase 6), one of them the default. The Phase 2
# assistant has id 1 and is the default unless another one was made the default.
_PROFILE_ID = 1
_FIRST_ASSISTANT_ID = 1

_ASSISTANT_COLUMNS = (
    "id, name, system_prompt, responsibilities, response_rules, knowledge_settings, "
    "all_collections, is_default, created_at, updated_at"
)


class ConfigRepository:
    """Reads and writes configuration. Unsaved configuration reads as the empty defaults.

    `get_assistant`/`save_assistant` and the knowledge settings methods act on the default
    assistant, as in Phases 2 and 5.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    def get_business_profile(self) -> BusinessProfile:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT company_name, industry, description, preferred_language "
                "FROM business_profile WHERE id = ?",
                (_PROFILE_ID,),
            ).fetchone()
        if row is None:
            return BusinessProfile()
        return BusinessProfile(
            company_name=row["company_name"],
            industry=row["industry"],
            description=row["description"],
            preferred_language=row["preferred_language"],
        )

    def save_business_profile(self, profile: BusinessProfile) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO business_profile "
                "(id, company_name, industry, description, preferred_language) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "company_name = excluded.company_name, industry = excluded.industry, "
                "description = excluded.description, "
                "preferred_language = excluded.preferred_language",
                (
                    _PROFILE_ID,
                    profile.company_name,
                    profile.industry,
                    profile.description,
                    profile.preferred_language,
                ),
            )

    # The default assistant (Phase 2 and 5 API)

    def get_assistant(self) -> AssistantConfiguration:
        return self.default_assistant().configuration

    def save_assistant(self, config: AssistantConfiguration) -> None:
        with self._db.transaction() as conn:
            assistant_id = _ensure_default(conn)
            _write_configuration(conn, assistant_id, config)

    def get_knowledge_settings(self) -> KnowledgeSettings:
        return self.default_assistant().knowledge

    def save_knowledge_settings(self, settings: KnowledgeSettings) -> None:
        with self._db.transaction() as conn:
            assistant_id = _ensure_default(conn)
            _write_knowledge(conn, assistant_id, settings)

    # Assistants

    def default_assistant(self) -> Assistant:
        """The default assistant; the built-in defaults if none was ever saved."""
        with self._db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_ASSISTANT_COLUMNS} FROM assistant_config WHERE is_default = 1"
            ).fetchone()
            if row is None:
                return Assistant(id=_FIRST_ASSISTANT_ID, is_default=True)
            return _assistant(conn, row)

    def ensure_default_assistant(self) -> Assistant:
        """Store the default assistant if it does not exist yet (at startup)."""
        with self._db.transaction() as conn:
            _ensure_default(conn)
        return self.default_assistant()

    def list_assistants(self) -> list[Assistant]:
        with self._db.transaction() as conn:
            rows = conn.execute(
                f"SELECT {_ASSISTANT_COLUMNS} FROM assistant_config "
                "ORDER BY is_default DESC, casefold(name), id"
            ).fetchall()
            return [_assistant(conn, row) for row in rows]

    def get_assistant_by_id(self, assistant_id: int) -> Assistant | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                f"SELECT {_ASSISTANT_COLUMNS} FROM assistant_config WHERE id = ?",
                (assistant_id,),
            ).fetchone()
            return _assistant(conn, row) if row else None

    def create_assistant(
        self,
        config: AssistantConfiguration,
        knowledge: KnowledgeSettings,
        collection_ids: Sequence[str] | None,
    ) -> Assistant:
        with self._db.transaction() as conn:
            _ensure_default(conn)
            now = _now()
            cursor = conn.execute(
                "INSERT INTO assistant_config (name, system_prompt, responsibilities, "
                "response_rules, is_default, created_at, updated_at) "
                "VALUES (?, '', '[]', '[]', 0, ?, ?)",
                (config.name, now, now),
            )
            assistant_id = int(cursor.lastrowid or 0)
            _write_configuration(conn, assistant_id, config)
            _write_knowledge(conn, assistant_id, knowledge)
            _write_collections(conn, assistant_id, collection_ids)
        created = self.get_assistant_by_id(assistant_id)
        assert created is not None
        return created

    def update_assistant(
        self,
        assistant_id: int,
        config: AssistantConfiguration,
        knowledge: KnowledgeSettings,
        collection_ids: Sequence[str] | None,
    ) -> Assistant | None:
        with self._db.transaction() as conn:
            if not _exists(conn, assistant_id):
                return None
            _write_configuration(conn, assistant_id, config)
            _write_knowledge(conn, assistant_id, knowledge)
            _write_collections(conn, assistant_id, collection_ids)
        return self.get_assistant_by_id(assistant_id)

    def delete_assistant(self, assistant_id: int) -> bool | None:
        """Delete a non-default assistant; its conversations continue with the default one.
        Returns None if it does not exist and False if it is the default."""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT is_default FROM assistant_config WHERE id = ?", (assistant_id,)
            ).fetchone()
            if row is None:
                return None
            if row["is_default"]:
                return False
            conn.execute("DELETE FROM assistant_config WHERE id = ?", (assistant_id,))
        return True

    def set_default_assistant(self, assistant_id: int) -> bool:
        with self._db.transaction() as conn:
            if not _exists(conn, assistant_id):
                return False
            conn.execute("UPDATE assistant_config SET is_default = 0 WHERE is_default = 1")
            conn.execute(
                "UPDATE assistant_config SET is_default = 1, updated_at = ? WHERE id = ?",
                (_now(), assistant_id),
            )
        return True


def _ensure_default(conn: sqlite3.Connection) -> int:
    """The default assistant's id, creating it with the built-in configuration if needed."""
    row = conn.execute("SELECT id FROM assistant_config WHERE is_default = 1").fetchone()
    if row is not None:
        return int(row["id"])
    first = conn.execute("SELECT MIN(id) FROM assistant_config").fetchone()[0]
    if first is not None:
        conn.execute("UPDATE assistant_config SET is_default = 1 WHERE id = ?", (first,))
        return int(first)
    defaults = AssistantConfiguration()
    now = _now()
    conn.execute(
        "INSERT INTO assistant_config (id, name, system_prompt, responsibilities, "
        "response_rules, is_default, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
        (
            _FIRST_ASSISTANT_ID,
            defaults.name,
            defaults.system_prompt,
            _dump_list(defaults.responsibilities),
            _dump_list(defaults.response_rules),
            now,
            now,
        ),
    )
    return _FIRST_ASSISTANT_ID


def _exists(conn: sqlite3.Connection, assistant_id: int) -> bool:
    row = conn.execute("SELECT 1 FROM assistant_config WHERE id = ?", (assistant_id,)).fetchone()
    return row is not None


def _write_configuration(
    conn: sqlite3.Connection, assistant_id: int, config: AssistantConfiguration
) -> None:
    conn.execute(
        "UPDATE assistant_config SET name = ?, system_prompt = ?, responsibilities = ?, "
        "response_rules = ?, updated_at = ? WHERE id = ?",
        (
            config.name,
            config.system_prompt,
            _dump_list(config.responsibilities),
            _dump_list(config.response_rules),
            _now(),
            assistant_id,
        ),
    )


def _write_knowledge(
    conn: sqlite3.Connection, assistant_id: int, settings: KnowledgeSettings
) -> None:
    conn.execute(
        "UPDATE assistant_config SET knowledge_mode = ?, knowledge_settings = ?, "
        "updated_at = ? WHERE id = ?",
        (settings.mode, json.dumps(asdict(settings)), _now(), assistant_id),
    )


def _write_collections(
    conn: sqlite3.Connection, assistant_id: int, collection_ids: Sequence[str] | None
) -> None:
    conn.execute(
        "UPDATE assistant_config SET all_collections = ? WHERE id = ?",
        (int(collection_ids is None), assistant_id),
    )
    conn.execute("DELETE FROM assistant_collections WHERE assistant_id = ?", (assistant_id,))
    if collection_ids:
        conn.executemany(
            "INSERT INTO assistant_collections (assistant_id, collection_id) "
            "SELECT ?, id FROM collections WHERE id = ?",
            [(assistant_id, i) for i in dict.fromkeys(collection_ids)],
        )


def _assistant(conn: sqlite3.Connection, row: sqlite3.Row) -> Assistant:
    collection_ids: tuple[str, ...] | None = None
    if not row["all_collections"]:
        collection_ids = tuple(
            r[0]
            for r in conn.execute(
                "SELECT collection_id FROM assistant_collections WHERE assistant_id = ? "
                "ORDER BY collection_id",
                (row["id"],),
            )
        )
    return Assistant(
        id=int(row["id"]),
        configuration=AssistantConfiguration(
            name=row["name"],
            system_prompt=row["system_prompt"],
            responsibilities=_load_list(row["responsibilities"]),
            response_rules=_load_list(row["response_rules"]),
        ),
        knowledge=_load_knowledge(row["knowledge_settings"]),
        collection_ids=collection_ids,
        is_default=bool(row["is_default"]),
        created_at=_time(row["created_at"]),
        updated_at=_time(row["updated_at"]),
    )


def _load_knowledge(raw: str | None) -> KnowledgeSettings:
    if raw is None:
        return KnowledgeSettings()
    stored = json.loads(raw)
    known = {k: v for k, v in stored.items() if k in KnowledgeSettings.__dataclass_fields__}
    return KnowledgeSettings(**known)


def _dump_list(items: Sequence[str]) -> str:
    return json.dumps(list(items), ensure_ascii=False)


def _load_list(raw: str) -> tuple[str, ...]:
    items = json.loads(raw)
    return tuple(str(item) for item in items)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None
