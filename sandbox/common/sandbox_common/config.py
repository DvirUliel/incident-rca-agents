from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    """Settings every sandbox service has. Each service subclasses this with its own fields.

    Values come from environment variables (set in docker-compose.yml), with the
    defaults below for running a service directly on the host.
    """

    model_config = SettingsConfigDict(extra="ignore")

    service_version: str = "0.0.0"
    log_level: str = "INFO"
