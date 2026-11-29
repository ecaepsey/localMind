from pathlib import Path

import pytest

from localmind.db import Database
from localmind.modules.assistant.models import AssistantConfiguration, BusinessProfile
from localmind.modules.assistant.repository import ConfigRepository

PROFILE = BusinessProfile(
    company_name="Acme Dental",
    industry="Healthcare",
    description="A family dental clinic in Almaty.",
    preferred_language="Русский",
)
ASSISTANT = AssistantConfiguration(
    name="Aida",
    system_prompt="Be warm and professional.",
    responsibilities=("Answer questions about opening hours", "Explain how to book a visit"),
    response_rules=("Never give a medical diagnosis", "Keep answers under 100 words"),
)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "localmind.db")
    database.initialize()
    return database


def test_unsaved_configuration_reads_as_defaults(db: Database) -> None:
    repo = ConfigRepository(db)
    assert repo.get_business_profile() == BusinessProfile()
    assert repo.get_assistant() == AssistantConfiguration()


def test_business_profile_round_trip_and_update(db: Database) -> None:
    repo = ConfigRepository(db)
    repo.save_business_profile(PROFILE)
    assert repo.get_business_profile() == PROFILE
    updated = BusinessProfile(company_name="Acme Dental Group")
    repo.save_business_profile(updated)
    assert repo.get_business_profile() == updated


def test_assistant_round_trip_keeps_list_order_and_unicode(db: Database) -> None:
    repo = ConfigRepository(db)
    config = AssistantConfiguration(response_rules=("Отвечай кратко", "B", "A"))
    repo.save_assistant(config)
    assert repo.get_assistant() == config
    repo.save_assistant(ASSISTANT)
    assert repo.get_assistant() == ASSISTANT


def test_configuration_survives_restart(db: Database) -> None:
    ConfigRepository(db).save_business_profile(PROFILE)
    ConfigRepository(db).save_assistant(ASSISTANT)

    # A new Database on the same file is what a process restart looks like.
    reopened = Database(db.path)
    assert reopened.initialize() == []
    repo = ConfigRepository(reopened)
    assert repo.get_business_profile() == PROFILE
    assert repo.get_assistant() == ASSISTANT


def test_profile_and_assistant_are_independent(db: Database) -> None:
    repo = ConfigRepository(db)
    repo.save_business_profile(PROFILE)
    assert repo.get_assistant() == AssistantConfiguration()
    repo.save_assistant(ASSISTANT)
    assert repo.get_business_profile() == PROFILE
