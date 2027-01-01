"""Local web server. Listens on this computer only."""
import argparse
import ctypes
import hashlib
import json
import re
import secrets
import sys
import threading
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, campaigns, roblox
from .roblox import AppError
from .store import Store

PORT = 8765
WEB = Path(__file__).parent / "web"
MAX_IMAGE = 20_000_000
PUBLIC = ("user_id", "username", "games", "daily_budget", "min_impressions", "name_format")


class App:
    def __init__(self, store):
        self.store, self.token = store, secrets.token_urlsafe(24)
        self.lock, self.stats = threading.Lock(), campaigns.Stats()
        self.job = {"running": False, "items": [], "error": None}

    def settings(self):
        return {**{k: self.store.settings()[k] for k in PUBLIC}, "has_key": bool(self.store.key()),
                "data_dir": str(self.store.dir)}

    def save_settings(self, d):
        s = self.store.settings()
        if "min_impressions" in d:
            n = d["min_impressions"]
            if not isinstance(n, (int, float)) or not 0 < n < 1e9:
                raise AppError("Enter a number of impressions above 0.")
            s["min_impressions"] = n
        if "name_format" in d:
            s["name_format"] = str(d["name_format"]).strip()
            if "{thumb}" not in s["name_format"]:
                raise AppError("The campaign name format needs {thumb} in it.")
            campaigns.campaign_name(s, {"name": "x"}, "x", 1)
        if "username" in d:
            name = str(d["username"]).strip().lstrip("@")
            if name != s["username"] or not s["user_id"]:
                s["user_id"] = roblox.find_user(name) if name else ""
                s["username"] = name
        if str(d.get("key") or "").strip():
            key = d["key"].strip()
            if not key.isascii() or not key.isprintable() or " " in key:
                raise AppError("That doesn't look like an API key. Copy it again from Creator Hub.")
            self.store.save_key(key)
        self.store.save_settings(s)
        return self.settings()

    def add_game(self, d):
        text, name = str(d.get("link") or "").strip(), str(d.get("name") or "").strip()
        m = re.search(r"/games/(\d+)", text)
        if not name:
            raise AppError("Enter the game's name.")
        if m:
            universe = roblox.universe_from_place(m[1])
        elif re.fullmatch(r"\d+", text):
            universe = text
        else:
            raise AppError("Paste the game's Roblox link, or its universe ID.")
        s = self.store.settings()
        s["games"] = [g for g in s["games"] if g["universe_id"] != universe] + [{"name": name, "universe_id": universe}]
        self.store.save_settings(s)
        return self.settings()

    def remove_game(self, d):
        s = self.store.settings()
        s["games"] = [g for g in s["games"] if g["universe_id"] != str(d.get("universe_id"))]
        self.store.save_settings(s)
        return self.settings()

    def add_image(self, data):
        ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg" if data[:3] == b"\xff\xd8\xff" else None
        if not ext:
            raise AppError("Only PNG and JPG images work.")
        sha = hashlib.sha256(data).hexdigest()
        if not self.store.image(sha):
            (self.store.images / (sha + ext)).write_bytes(data)
        return {"sha": sha}

    def clean_items(self, items):
        out = []
        for it in items or []:
            name = re.sub(r"\s+", " ", str(it.get("name") or "")).strip()[:80]
            if not name:
                raise AppError("Every thumbnail needs a name.")
            if it.get("asset"):
                if not re.fullmatch(r"\d+", str(it["asset"])):
                    raise AppError("Bad asset ID.")
                out.append({"name": name, "asset": str(it["asset"])})
            else:
                if not re.fullmatch(r"[0-9a-f]{64}", str(it.get("sha"))) or not self.store.image(it["sha"]):
                    raise AppError(f"Add {name} again. Its image is missing.")
                out.append({"name": name, "sha": it["sha"]})
        if not out:
            raise AppError("Add at least one thumbnail.")
        return out

    def start_launch(self, d):
        items = self.clean_items(d.get("items"))
        if any("sha" in i for i in items) and not self.store.settings()["user_id"]:
            raise AppError("Add your Roblox username in Setup first.")
        with self.lock:
            if self.job["running"]:
                raise AppError("A launch is already running.")
            self.job = {"running": True, "error": None,
                        "items": [{"name": i["name"], "status": "waiting", "note": ""} for i in items]}
        job = self.job

        def update(i, status, note=""):
            job["items"][i].update(status=status, note=note)

        def work():
            try:
                campaigns.launch(self.store, d.get("universe"), items, d.get("budget"), update)
                s = self.store.settings()
                s["daily_budget"] = d["budget"]
                self.store.save_settings(s)
            except AppError as e:
                job["error"] = str(e)
            except Exception as e:  # keep the UI informed whatever happens
                job["error"] = f"Unexpected error: {type(e).__name__}: {e}"
            finally:
                job["running"] = False

        threading.Thread(target=work).start()
        return job

    def plan(self, d):
        p = campaigns.plan(self.store, d.get("universe"), len(self.clean_items(d.get("items"))), d.get("budget"))
        return {k: v for k, v in p.items() if not k.startswith("_")}

    def check(self, d):
        s = self.store.settings()
        if not s["games"]:
            raise AppError("Add a game first.")
        for g in s["games"]:
            campaigns.plan(self.store, g["universe_id"], 0, 1)
        return {"ok": True}

    def library(self, d):
        return {"items": [{"asset": str(c["assetId"]), "name": c.get("assetName") or str(c["assetId"])}
                          for c in campaigns.client(self.store).library()]}


    def previews(self, d):
        """Fetches pictures from Roblox once, then keeps them on this computer."""
        ids = [i for i in map(str, (d.get("ids") or [])[:60]) if re.fullmatch(r"\d{1,20}", i)]
        folder = self.store.previews
        missing = [i for i in ids if not (folder / i).exists()]

        def fetch(item):
            try:
                (folder / item[0]).write_bytes(roblox.download_picture(item[1]))
            except (AppError, OSError):
                pass  # the page shows a placeholder

        if missing:
            try:
                with ThreadPoolExecutor(6) as pool:
                    list(pool.map(fetch, roblox.preview_urls(missing).items()))
            except AppError:
                pass
        return {"ready": [i for i in ids if (folder / i).exists()]}


def handler(app):
    routes = {
        "settings": lambda d: app.settings(), "save": app.save_settings, "add-game": app.add_game,
        "remove-game": app.remove_game, "check": app.check, "plan": app.plan, "launch": app.start_launch,
        "job": lambda d: app.job, "library": app.library,
        "forget-key": lambda d: (app.store.delete_key(), app.settings())[1],
        "results": lambda d: campaigns.results(app.store, app.stats, d.get("universe"), d.get("stats") is not False, d.get("force") is True,
                                               d.get("period") or "all"),
        "best": lambda d: campaigns.best(app.store, app.stats, d.get("universe")), "previews": app.previews,
        "switch": lambda d: {"results": campaigns.switch(app.store, d.get("universe"), d.get("ids") or [], d.get("on") is True)},
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            for k, v in (("Content-Type", ctype), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"),
                         ("Referrer-Policy", "no-referrer"),
                         ("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; style-src 'self'; "
                          "script-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def local(self):
            port = self.server.server_port
            if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            self.close_connection = True
            self.reply(403, {"error": "Forbidden"})
            return False

        def do_GET(self):
            if not self.local():
                return
            u = urlsplit(self.path)
            if u.path == "/":
                page = (WEB / "index.html").read_text("utf-8").replace("%TOKEN%", app.token).replace("%VERSION%", __version__)
                return self.reply(200, page.encode(), "text/html; charset=utf-8")
            if u.path in ("/app.js", "/style.css"):
                return self.reply(200, (WEB / u.path[1:]).read_bytes(),
                                  "text/javascript" if u.path.endswith("js") else "text/css")
            if u.path == "/ping":
                return self.reply(200, {"app": "thumbnail-tester", "version": __version__})
            m = re.fullmatch(r"/image/([0-9a-f]{64})", u.path)
            f = app.store.image(m[1]) if m and parse_qs(u.query).get("t") == [app.token] else None
            if f:
                return self.reply(200, f.read_bytes(), roblox.TYPES[f.suffix])
            m = re.fullmatch(r"/preview/(\d{1,20})", u.path)
            f = app.store.previews / m[1] if m and parse_qs(u.query).get("t") == [app.token] else None
            if f and f.exists():
                data = f.read_bytes()
                return self.reply(200, data, "image/png" if data.startswith(b"\x89PNG") else "image/jpeg")
            self.reply(404, {"error": "Not found"})

        def do_POST(self):
            if not self.local():
                return
            size = int(self.headers.get("Content-Length") or 0)
            # The token stops other websites open in the same browser from using this app.
            if not secrets.compare_digest(self.headers.get("X-Token") or "", app.token):
                self.close_connection = True
                return self.reply(403, {"error": "This page is out of date. Reload it."})
            if size > MAX_IMAGE:
                self.close_connection = True
                return self.reply(413, {"error": "Images must be under 20 MB."})
            raw, name = self.rfile.read(size), self.path.removeprefix("/api/")
            try:
                if name == "image":
                    return self.reply(200, app.add_image(raw))
                if name not in routes:
                    return self.reply(404, {"error": "Not found"})
                self.reply(200, routes[name](json.loads(raw or b"{}")))
            except AppError as e:
                self.reply(400, {"error": str(e)})
            except Exception as e:
                self.reply(500, {"error": f"Unexpected error: {type(e).__name__}: {e}"})

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, reuse would let two copies share the port
    daemon_threads = True


def already_running():
    """The version of the copy that's already open, or None."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ping", timeout=2) as r:
            d = json.load(r)
            return d.get("version", "older") if d.get("app") == "thumbnail-tester" else None
    except (OSError, ValueError):
        return None


def main():
    p = argparse.ArgumentParser(prog="thumbnail-tester")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args()
    url = f"http://127.0.0.1:{PORT}"
    running = already_running()
    if running and running != __version__:
        print(f"A different version ({running}) is already open. Close its black window, then start this one again.")
        if getattr(sys, "frozen", False):
            input("Press Enter to close.")
        sys.exit(1)
    if running:
        print("Thumbnail Tester is already open.")
        return None if a.no_browser else webbrowser.open(url)
    if sys.platform == "win32":  # lets the installer and uninstaller see that the app is open
        ctypes.windll.kernel32.CreateMutexW(None, False, "RobloxThumbnailTester")
    app = App(Store())
    try:
        srv = Server(("127.0.0.1", PORT), handler(app))
    except OSError:
        srv = Server(("127.0.0.1", 0), handler(app))
        url = f"http://127.0.0.1:{srv.server_port}"
    print(f"Thumbnail Tester is open at {url}\nKeep this window open while you use it. Closing it does not stop your ads.")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
