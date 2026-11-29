"""Schema migrations, applied in version order at startup (see ADR 0005).

Never edit a migration that has shipped; add a new one with the next version number.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        1,
        "business_profile_and_assistant_config",
        """
        CREATE TABLE business_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            company_name TEXT NOT NULL,
            industry TEXT NOT NULL,
            description TEXT NOT NULL,
            preferred_language TEXT NOT NULL
        );
        -- One row per assistant; Phase 2 uses only id 1. Lists are JSON arrays of strings.
        CREATE TABLE assistant_config (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            system_prompt TEXT NOT NULL,
            responsibilities TEXT NOT NULL,
            response_rules TEXT NOT NULL
        );
        """,
    ),
)
