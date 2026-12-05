"""Persist explicit provider and model selections, never credentials or messages."""

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PROVIDER = "openai_oauth"


@dataclass
class Preferences:
    path: Path
    provider: str | None = None
    models: dict[str, str] = field(default_factory=dict)
    setup_seen: bool = False

    @classmethod
    def load(cls, path: Path) -> "Preferences":
        prefs = cls(path)
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return prefs
        if not isinstance(value, dict):
            raise ValueError("Invalid preferences.")
        if isinstance(value.get("provider"), str):
            prefs.provider = value["provider"]
        prefs.setup_seen = value.get("setup_seen") is True
        if isinstance(value.get("models"), dict):
            prefs.models = {
                key: model for key, model in value["models"].items() if isinstance(model, str)
            }
        return prefs

    def save(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".selection-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(
                    {
                        "provider": self.provider,
                        "models": self.models,
                        "setup_seen": self.setup_seen,
                    },
                    file,
                )
            os.replace(tmp, self.path)
        finally:
            Path(tmp).unlink(missing_ok=True)


def preferences_path() -> Path:
    state = os.environ.get("XDG_STATE_HOME")
    root = Path(state) if state and Path(state).is_absolute() else Path.home() / ".local" / "state"
    return root / "genesis" / "selection.json"
