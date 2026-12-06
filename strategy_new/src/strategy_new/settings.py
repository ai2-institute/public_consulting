"""Private, local connection profiles. The HTTP view never contains API keys."""
import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

from . import db

_lock = threading.Lock()
MODES = ("manual", "openai", "claude", "mcp")


def _path():
    return db.DB_PATH.parent / "ai-settings.json"


def _read():
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"mode": "manual", "keys": {}, "endpoint": ""}


def _public(config):
    return {"mode": config["mode"], "configured": {
        name: bool(config["keys"].get(name)) for name in ("openai", "claude")
    }, "endpoint": config["endpoint"]}


def current():
    with _lock:
        return _public(_read())


def save(body):
    if not isinstance(body, dict) or body.get("mode") not in MODES:
        raise ValueError("Избери валиден режим.")
    mode = body["mode"]
    with _lock:
        config = _read()
        if mode in ("openai", "claude"):
            key = body.get("key", "")
            if not isinstance(key, str) or len(key) > 1024 or any(c.isspace() for c in key):
                raise ValueError("Провери въведения ключ.")
            if body.get("remove") is True:
                config["keys"].pop(mode, None)
                mode = "manual"
            elif key:
                config["keys"][mode] = key
            elif not config["keys"].get(mode):
                raise ValueError("Въведи ключ за избрания доставчик.")
        elif mode == "mcp":
            endpoint = body.get("endpoint", "")
            if not isinstance(endpoint, str) or len(endpoint) > 2048:
                raise ValueError("Провери адреса на MCP сървъра.")
            url = urlsplit(endpoint)
            if (not url.hostname or url.username or url.password or url.query or url.fragment
                    or not (url.scheme == "https" or (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")))):
                raise ValueError("Въведи HTTPS адрес или локален HTTP адрес без идентификационни данни.")
            config["endpoint"] = endpoint
        config["mode"] = mode
        path = _path()
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
            try:
                json.dump(config, tmp)
                tmp.flush()
                os.replace(tmp.name, path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return _public(config)
