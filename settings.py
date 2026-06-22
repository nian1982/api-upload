from pydantic_settings import BaseSettings, SettingsConfigDict


class APISettings(BaseSettings):
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    temp_dir: str = "/tmp/upload_api"
    redis_url: str = "redis://localhost:6379/0"
    max_workers: int = 10
    temp_max_age_hours: int = 1

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
