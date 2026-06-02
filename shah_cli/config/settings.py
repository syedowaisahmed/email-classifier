from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# All persistent data lives under ~/.shah-cli/ so the command works from
# any working directory after installation.
_HOME = Path.home() / ".shah-cli"
_HOME.mkdir(exist_ok=True)

_ENV_FILE = _HOME / ".env"


class Settings(BaseSettings):
    # --- IMAP email connection ---
    email_address: str = ""
    email_password: str = ""
    imap_host: str = "imap-mail.outlook.com"
    imap_port: int = 993

    # --- Microsoft Graph API (optional — alternative to IMAP) ---
    azure_client_id: str = ""
    azure_tenant_id: str = ""

    # --- Ollama ---
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"
    ollama_embed_model: str = "nomic-embed-text"

    # --- Database ---
    # Absolute path so it is the same file regardless of cwd.
    database_url: str = str(_HOME / "shah_cli.db")

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
