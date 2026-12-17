from typing import Annotated

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CommonConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class BotConfig(CommonConfig):
    bot_token: Annotated[str, Field(...)]
    channel_id: Annotated[int, Field(...)]
    channel_link: Annotated[str, Field(...)]


class RedisConfig(CommonConfig):
    redis_url: Annotated[str, Field(...)]


class DatabaseConfig(CommonConfig):
    db_name: str = Field(...)
    db_user: str = Field(...)
    db_password: str = Field(...)
    db_host: str = Field(...)
    db_port: int = Field(...)

    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )


class LlmConfig(CommonConfig):
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"


class IscoConfig(CommonConfig):
    isco_login: str = ""
    isco_password: str = ""
    isco_public_url: str = "https://isco-i.ru/free/prices/citypr_1.htm"
    isco_private_url: str = "https://www.isco-i.ru/Data/Prices/citypr_1.htm"


class AccessConfig(CommonConfig):
    reviewer_usernames: str = "dmitbor"
    manager_ids: str = ""
    indicative_hour: int = 12

    def reviewers(self) -> set[str]:
        return {
            item.strip().lstrip("@").lower()
            for item in self.reviewer_usernames.split(",")
            if item.strip()
        }

    def managers(self) -> set[int]:
        result = set()
        for item in self.manager_ids.split(","):
            item = item.strip()
            if item.isdigit():
                result.add(int(item))
        return result


class Settings:
    bot = BotConfig()
    redis = RedisConfig()
    database = DatabaseConfig()
    llm = LlmConfig()
    isco = IscoConfig()
    access = AccessConfig()


config = Settings()
