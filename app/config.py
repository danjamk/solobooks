"""App configuration via env + .env file."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent

PORTS = {"dev": 8001, "prod": 8000}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_prefix="SB_",
        extra="ignore",
    )

    env: str = "prod"
    db_path: str = ""
    exports_dir: str = str(REPO_ROOT / "exports")
    pdfs_dir: str = str(REPO_ROOT / "pdfs")
    web_port: int = 0

    def model_post_init(self, __context) -> None:
        if not self.db_path:
            self.db_path = str(REPO_ROOT / "data" / "billing.db")
        if not self.web_port:
            self.web_port = PORTS.get(self.env, 8000)

    @property
    def is_dev(self) -> bool:
        return self.env != "prod"


settings = Settings()
