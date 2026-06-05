# AutoDom

[🇷🇺 Русская версия](README.ru.md)

Automation platform for Russian housing management companies (УК) — integrates with the state portal **ГИС ЖКХ** (dom.gosuslugi.ru).

## Modules

- **Monitoring** — tracks competitor "attacks" (takeover attempts on managed houses) and license entries through the ГИС ЖКХ public API; posts alerts to Telegram and Google Sheets.
- **Voting** — automates online homeowner meetings: parses PDF/Excel registries, uploads ballots to ГИС ЖКХ on behalf of the management company, verifies quorum and vote results.

## Architecture

```
┌──────────────────┐      ┌──────────────────┐
│  FastAPI (REST)  │◄─────│  Telegram bot    │
└────────┬─────────┘      └──────────────────┘
         │
         ├─► Postgres  (organizations, houses, users)
         ├─► Redis     (arq broker + cache)
         │
         ├─► worker: monitoring   (periodic ГИС ЖКХ poll)
         ├─► worker: voting       (PDF parsing + ballot upload)
         └─► worker: notifications
```

## Stack

- FastAPI, Pydantic v2
- SQLAlchemy 2 (async) + asyncpg + Alembic
- arq (Redis-based async task broker)
- aiogram 3 (Telegram bot)
- Docker Compose

## Project structure

```
.
├── api/                   # FastAPI app
│   ├── main.py            # app entry, lifespan, healthcheck
│   └── routers/           # REST endpoints (monitoring, voting, organizations)
├── bot/                   # Telegram bot (aiogram)
│   ├── main.py
│   └── handlers/
├── workers/               # arq background workers
│   └── main.py            # WorkerSettings, cron jobs
├── core/
│   ├── config.py          # pydantic-settings
│   ├── broker.py          # arq RedisSettings
│   └── database/
│       ├── session.py     # async engine + sessionmaker
│       └── models.py      # SQLAlchemy models
├── modules/
│   ├── monitoring/        # business logic (Phase 3)
│   └── voting/            # business logic (Phase 4)
├── migrations/            # Alembic
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
├── requirements.txt
└── .env.example
```

## Status

This is a work-in-progress portfolio project. Phase 1 (skeleton) is complete; business logic lands in later phases.

## Quick start

```bash
cp .env.example .env
# fill BOT_TOKEN and GENERAL_ADMIN
docker compose up --build
```

After startup:

- API: http://localhost:8000/health
- OpenAPI docs: http://localhost:8000/docs

## Development

Create an Alembic migration after editing models:

```bash
docker compose run --rm migrate alembic revision --autogenerate -m "message"
docker compose run --rm migrate alembic upgrade head
```
