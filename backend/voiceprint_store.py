import os
import sqlite3
import uuid
from pathlib import Path


def _database_path() -> Path:
    configured = os.getenv("XFYUN_VOICEPRINT_DB_PATH")
    if configured:
        return Path(configured).expanduser()
    app_data = os.getenv("LOCALAPPDATA")
    if app_data:
        return Path(app_data) / "MTA" / "voiceprints.sqlite3"
    return Path.home() / ".mta" / "voiceprints.sqlite3"


def _connect() -> sqlite3.Connection:
    path = _database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute(
        "CREATE TABLE IF NOT EXISTS voiceprint_settings "
        "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE IF NOT EXISTS voiceprint_profiles "
        "(feature_id TEXT PRIMARY KEY, display_name TEXT NOT NULL)"
    )
    return connection


def group_id() -> str:
    with _connect() as connection:
        row = connection.execute(
            "SELECT value FROM voiceprint_settings WHERE key = 'group_id'"
        ).fetchone()
        if row:
            return str(row["value"])
        value = "mta_" + uuid.uuid4().hex[:24]
        connection.execute(
            "INSERT INTO voiceprint_settings (key, value) VALUES ('group_id', ?)",
            (value,),
        )
        return value


def is_group_created() -> bool:
    with _connect() as connection:
        row = connection.execute(
            "SELECT value FROM voiceprint_settings WHERE key = 'group_created'"
        ).fetchone()
    return bool(row and row["value"] == "true")


def mark_group_created() -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT OR REPLACE INTO voiceprint_settings (key, value) "
            "VALUES ('group_created', 'true')"
        )


def new_feature_id() -> str:
    return "p_" + uuid.uuid4().hex[:24]


def add_profile(feature_id: str, display_name: str) -> None:
    with _connect() as connection:
        connection.execute(
            "INSERT INTO voiceprint_profiles (feature_id, display_name) VALUES (?, ?)",
            (feature_id, display_name),
        )


def remove_profile(feature_id: str) -> None:
    with _connect() as connection:
        connection.execute(
            "DELETE FROM voiceprint_profiles WHERE feature_id = ?", (feature_id,)
        )


def profiles() -> list[dict[str, str]]:
    with _connect() as connection:
        rows = connection.execute(
            "SELECT feature_id, display_name FROM voiceprint_profiles "
            "ORDER BY display_name COLLATE NOCASE"
        ).fetchall()
    return [
        {"feature_id": str(row["feature_id"]), "display_name": str(row["display_name"])}
        for row in rows
    ]


def profile_name(feature_id: str) -> str | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT display_name FROM voiceprint_profiles WHERE feature_id = ?",
            (feature_id,),
        ).fetchone()
    return str(row["display_name"]) if row else None
