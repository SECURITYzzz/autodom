# AutoDom

[🇬🇧 English version](README.md)

Платформа автоматизации для управляющих компаний. Интегрируется с **ГИС ЖКХ** (dom.gosuslugi.ru).

## Модули

- **Monitoring** — мониторинг «атак» конкурентов (попыток перехвата домов) и новых записей в лицензиях через публичное API ГИС ЖКХ; уведомления в Telegram и Google Sheets.
- **Voting** — автоматизация онлайн-голосований собственников: парсинг PDF/Excel реестров, автоматическая загрузка бланков в ГИС ЖКХ, проверка кворума и результатов.

## Архитектура

```
┌──────────────────┐      ┌──────────────────┐
│  FastAPI (REST)  │◄─────│  Telegram bot    │
└────────┬─────────┘      └──────────────────┘
         │
         ├─► Postgres  (organizations, houses, users)
         ├─► Redis     (arq broker + кэш)
         │
         ├─► worker: monitoring    (периодический опрос ГИС ЖКХ)
         ├─► worker: voting        (парсинг PDF + загрузка бланков)
         └─► worker: notifications
```

## Стек

- FastAPI, Pydantic v2
- SQLAlchemy 2 (async) + asyncpg + Alembic
- arq (асинхронный брокер задач поверх Redis)
- aiogram 3 (Telegram-бот)
- Docker Compose

## Структура проекта

```
.
├── api/                   # FastAPI приложение
│   ├── main.py            # точка входа, lifespan, healthcheck
│   └── routers/           # REST endpoints (monitoring, voting, organizations)
├── bot/                   # Telegram-бот (aiogram)
│   ├── main.py
│   └── handlers/
├── workers/               # arq фоновые воркеры
│   └── main.py            # WorkerSettings, cron
├── core/
│   ├── config.py          # pydantic-settings
│   ├── broker.py          # arq RedisSettings
│   └── database/
│       ├── session.py     # async engine + sessionmaker
│       └── models.py      # модели SQLAlchemy
├── modules/
│   ├── monitoring/        # бизнес-логика (Phase 3)
│   └── voting/            # бизнес-логика (Phase 4)
├── migrations/            # Alembic
├── Dockerfile
├── docker-compose.yml
├── alembic.ini
├── requirements.txt
└── .env.example
```

## Статус

Портфолио-проект в разработке. Phase 1 (скелет) завершена; бизнес-логика добавляется в следующих фазах.

## Быстрый старт

```bash
cp .env.example .env
# заполнить BOT_TOKEN и GENERAL_ADMIN
docker compose up --build
```

После запуска:

- API: http://localhost:8000/health
- OpenAPI docs: http://localhost:8000/docs

## Разработка

Создать миграцию Alembic после изменения моделей:

```bash
docker compose run --rm migrate alembic revision --autogenerate -m "message"
docker compose run --rm migrate alembic upgrade head
```
