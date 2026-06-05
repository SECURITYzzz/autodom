from contextlib import asynccontextmanager

from arq import create_pool
from fastapi import FastAPI
from loguru import logger
from sqlalchemy import text

from api.routers import monitoring, organizations, votings
from core.broker import redis_settings
from core.database.session import engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.arq = await create_pool(redis_settings)
    logger.info("AutoDom API started")
    yield
    await app.state.arq.close()
    await engine.dispose()


app = FastAPI(title="AutoDom API", version="0.1.0", lifespan=lifespan)
app.include_router(organizations.router)
app.include_router(monitoring.router)
app.include_router(votings.router)


@app.get("/health")
async def health():
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        logger.warning(f"DB healthcheck failed: {exc}")
        db_ok = False

    return {"status": "ok" if db_ok else "degraded", "db": db_ok}
