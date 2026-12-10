"""Settings, read from environment variables (prefix HONKURA_) or a .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HONKURA_", env_file=".env", extra="ignore")

    # Where downloaded and uploaded files live. The only folder that needs backing up
    # besides the database.
    data_dir: Path = Path("data")
    # Where the SQLite database file lives.
    db_dir: Path = Path("db")

    host: str = "0.0.0.0"
    port: int = 8000

    # How long a login lasts without being used.
    session_days: int = 30
    # Set to true when the server is reached over HTTPS (for example through Caddy),
    # so the browser only sends the login cookie over an encrypted connection.
    secure_cookies: bool = False

    # Largest single upload.
    max_upload_mb: int = 4096

    # Suwayomi-Server, which runs Mihon-style extensions. Admins can change this in Settings;
    # this is only the starting value (compose.yaml sets it to the suwayomi container).
    suwayomi_url: str = ""

    # Prowlarr (torrent search) and qBittorrent (downloads). Starting values only; admins change
    # them in Settings. compose.yaml fills these in when the torrent services are turned on.
    prowlarr_url: str = ""
    qbittorrent_url: str = "http://127.0.0.1:9091"  # Transmission on this same machine (its default port)
    # Where qBittorrent should save Honkura's torrents, as qBittorrent sees the folder.
    torrent_save_path: str = ""

    # Run the timed new-chapter checks. Tests turn this off and run the checks by hand.
    background_checks: bool = True

    # Built web app to serve at "/". Empty means: look for frontend/dist next to the backend.
    frontend_dir: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.db_dir / "honkura.db"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
