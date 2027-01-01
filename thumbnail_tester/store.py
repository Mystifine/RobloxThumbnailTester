"""Settings, API key and launch history. Kept in the user's home folder, never in the project folder."""
import json
import os
from pathlib import Path

DEFAULTS = {
    "user_id": "", "username": "", "games": [], "daily_budget": 1,
    "min_impressions": 5000, "name_format": "{game} | {thumb} | {budget} ADC",
}


class Store:
    def __init__(self, folder=None):
        self.dir = Path(folder or os.environ.get("THUMBNAIL_TESTER_HOME") or Path.home() / ".thumbnail-tester")
        self.images = self.dir / "images"
        self.previews = self.dir / "previews"
        self.images.mkdir(parents=True, exist_ok=True)
        (self.previews / "large").mkdir(parents=True, exist_ok=True)
        self.env = self.dir / ".env"

    def _read(self, name, default):
        f = self.dir / name
        return json.loads(f.read_text("utf-8")) if f.exists() else default

    def _write(self, name, data):
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), "utf-8")
        tmp.replace(self.dir / name)

    def settings(self):
        return {**DEFAULTS, **self._read("settings.json", {})}

    def save_settings(self, s):
        self._write("settings.json", s)

    def state(self):
        return self._read("state.json", {"assets": {}, "pending": {}, "campaigns": []})

    def save_state(self, s):
        self._write("state.json", s)

    def key(self):
        if self.env.exists():
            for line in self.env.read_text("utf-8-sig").splitlines():
                if line.startswith("ROBLOX_API_KEY="):
                    return line.split("=", 1)[1].strip()
        return ""

    def save_key(self, key):
        # Create with owner-only access from the start (Windows uses the home folder's own permissions).
        fd = os.open(self.env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"ROBLOX_API_KEY={key}\n")

    def delete_key(self):
        self.env.unlink(missing_ok=True)

    def original(self, asset):
        """The full-size file, if this image was uploaded through the app."""
        sha = next((k for k, v in self.state()["assets"].items() if str(v) == str(asset)), None)
        return self.image(sha) if sha else None

    def image(self, sha):
        return next(iter(self.images.glob(sha + ".*")), None)
