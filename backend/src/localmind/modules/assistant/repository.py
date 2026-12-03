import json
from dataclasses import asdict

from localmind.db import Database
from localmind.modules.assistant.models import (
    AssistantConfiguration,
    BusinessProfile,
    KnowledgeSettings,
)

# Phase 2 has a single business profile and a single assistant.
_PROFILE_ID = 1
_DEFAULT_ASSISTANT_ID = 1


class ConfigRepository:
    """Reads and writes configuration. Unsaved configuration reads as the empty defaults."""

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

    def get_assistant(self) -> AssistantConfiguration:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT name, system_prompt, responsibilities, response_rules "
                "FROM assistant_config WHERE id = ?",
                (_DEFAULT_ASSISTANT_ID,),
            ).fetchone()
        if row is None:
            return AssistantConfiguration()
        return AssistantConfiguration(
            name=row["name"],
            system_prompt=row["system_prompt"],
            responsibilities=_load_list(row["responsibilities"]),
            response_rules=_load_list(row["response_rules"]),
        )

    def save_assistant(self, config: AssistantConfiguration) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO assistant_config "
                "(id, name, system_prompt, responsibilities, response_rules) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "name = excluded.name, system_prompt = excluded.system_prompt, "
                "responsibilities = excluded.responsibilities, "
                "response_rules = excluded.response_rules",
                (
                    _DEFAULT_ASSISTANT_ID,
                    config.name,
                    config.system_prompt,
                    json.dumps(list(config.responsibilities), ensure_ascii=False),
                    json.dumps(list(config.response_rules), ensure_ascii=False),
                ),
            )

    def get_knowledge_settings(self) -> KnowledgeSettings:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT knowledge_mode, knowledge_settings FROM assistant_config WHERE id = ?",
                (_DEFAULT_ASSISTANT_ID,),
            ).fetchone()
        if row is None or row["knowledge_settings"] is None:
            return KnowledgeSettings()
        stored = json.loads(row["knowledge_settings"])
        known = {k: v for k, v in stored.items() if k in KnowledgeSettings.__dataclass_fields__}
        return KnowledgeSettings(**known)

    def save_knowledge_settings(self, settings: KnowledgeSettings) -> None:
        defaults = AssistantConfiguration()
        with self._db.transaction() as conn:
            # The assistant row may not exist yet; create it with the default configuration.
            conn.execute(
                "INSERT INTO assistant_config "
                "(id, name, system_prompt, responsibilities, response_rules) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING",
                (
                    _DEFAULT_ASSISTANT_ID,
                    defaults.name,
                    defaults.system_prompt,
                    json.dumps(list(defaults.responsibilities), ensure_ascii=False),
                    json.dumps(list(defaults.response_rules), ensure_ascii=False),
                ),
            )
            conn.execute(
                "UPDATE assistant_config SET knowledge_mode = ?, knowledge_settings = ? "
                "WHERE id = ?",
                (settings.mode, json.dumps(asdict(settings)), _DEFAULT_ASSISTANT_ID),
            )


def _load_list(raw: str) -> tuple[str, ...]:
    items = json.loads(raw)
    return tuple(str(item) for item in items)
