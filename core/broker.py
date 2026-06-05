from arq.connections import RedisSettings

from core.config import settings

redis_settings = RedisSettings(host=settings.REDIS_HOST, port=settings.REDIS_PORT)
