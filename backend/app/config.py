from __future__ import annotations

import os
from pathlib import Path
from typing import List

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent

# Load root .env or backend/.env if present
for env_candidate in (ROOT_DIR / ".env", BASE_DIR / ".env"):
    if env_candidate.exists():
        load_dotenv(env_candidate, override=False)


class Settings(BaseSettings):
    app_name: str = "CareGuide Document Intelligence API"
    app_version: str = "1.0.0"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_embedding_model: str = "gemini-embedding-001"

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    database_url: str = f"sqlite:///{(BASE_DIR / 'storage' / 'doc_intel.db').as_posix()}"
    redis_url: str = ""

    max_upload_size_mb: int = 100
    worker_concurrency: int = 3
    allowed_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    admin_email: str = "admin@careguidebd.com"
    admin_password: str = "admin123"
    admin_secret_salt: str = "careguide-doc-intel-hmac-v2"

    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BASE_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def storage_dir(self) -> Path:
        path = BASE_DIR / "storage"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def uploads_dir(self) -> Path:
        path = self.storage_dir / "uploads"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]


settings = Settings()


def update_runtime_api_keys(gemini_key: str | None = None, groq_key: str | None = None) -> None:
    """Allow updating API keys at runtime and persisting cleanly to root .env."""
    env_path = ROOT_DIR / ".env"
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    updates: dict[str, str] = {}
    if gemini_key is not None:
        clean = gemini_key.strip()
        settings.gemini_api_key = clean
        os.environ["GEMINI_API_KEY"] = clean
        updates["GEMINI_API_KEY"] = clean
    if groq_key is not None:
        clean = groq_key.strip()
        settings.groq_api_key = clean
        os.environ["GROQ_API_KEY"] = clean
        updates["GROQ_API_KEY"] = clean

    if not updates:
        return

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        replaced = False
        for k, v in updates.items():
            if stripped.startswith(f"{k}="):
                new_lines.append(f"{k}={v}")
                seen.add(k)
                replaced = True
                break
        if not replaced:
            new_lines.append(line)

    for k, v in updates.items():
        if k not in seen:
            new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
