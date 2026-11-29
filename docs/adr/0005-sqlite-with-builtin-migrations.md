# ADR 0005: SQLite with a built-in migration runner

**Status:** Accepted, 2026-11-29

## Context
Phase 2 needs persistent business and assistant configuration that survives restarts, plus schema migrations. LocalMind is a single-process, single-machine app that will be packaged with PyInstaller and run as a Windows service. The PRD asks for no unnecessary dependencies.

## Decision
- Use SQLite through Python's standard-library `sqlite3` module. The file is `localmind.db` in the data directory (`LOCALMIND_DATA_DIR`, defaulting to the per-user application data folder for the OS).
- Each operation opens a short-lived connection in autocommit mode, with explicit `BEGIN IMMEDIATE`/`COMMIT`. WAL journal mode is enabled once at startup.
- Migrations are numbered SQL scripts kept in a Python module (`localmind/db/migrations.py`), not separate `.sql` files, so packaging needs no data-file configuration. Applied versions are recorded in `schema_migrations`. Each migration runs in its own transaction at startup and rolls back completely on failure.
- Migrations are forward-only. A database with a version newer than the code knows is refused at startup.
- Business logic uses plain repository classes and dataclasses, not an ORM.

## Alternatives considered
- **SQLAlchemy + Alembic**: mature, but two dependencies and a migration environment for two small tables. Reconsider if the schema grows large or a second database engine is needed.
- **JSON file**: no migrations, no transactions, and poor fit for the conversation history coming later.

## Consequences
- Database calls are synchronous. They are tiny, but async endpoints must run them with `asyncio.to_thread` so they don't block the event loop.
- Schema changes require a new numbered migration. Never edit a migration that has shipped.
