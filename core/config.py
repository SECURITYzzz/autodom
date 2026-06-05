from pydantic import computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    POSTGRES_USER: str = "autodom"
    POSTGRES_PASSWORD: str = "autodom"
    POSTGRES_DB: str = "autodom"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432

    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379

    BOT_TOKEN: str = ""
    GENERAL_ADMIN: int | None = None

    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000
    API_URL: str = "http://api:8000"

    MONITORING_INTERVAL_SECONDS: int = 300

    @field_validator("GENERAL_ADMIN", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v):
        if v == "" or v is None:
            return None
        return v

    @computed_field
    @property
    def DB_URL(self) -> str:
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
