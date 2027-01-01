"""Small client for the Roblox Open Cloud endpoints this app uses. Standard library only."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

API = "https://apis.roblox.com"
USERS = "https://users.roblox.com"
THUMBS = "https://thumbnails.roblox.com"
ADS = "/ads-management/v1"
TYPES = {".png": "image/png", ".jpg": "image/jpeg"}


class AppError(Exception):
    """A problem the user can read and act on."""


class ApiError(AppError):
    def __init__(self, code, text):
        self.code = code
        hint = " Check the API key, its permissions and its allowed IP addresses." if code in (401, 403) else ""
        super().__init__(f"Roblox returned {code}: {text}{hint}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # never forward the API key to another address


_opener = urllib.request.build_opener(_NoRedirect)


def _describe(raw):
    try:
        d = json.loads(raw)
        parts = [" ".join(str(e[k]) for k in ("field", "reason", "message", "remediation") if e.get(k))
                 for e in d.get("errors") or []]
        return "; ".join(p for p in parts if p) or d.get("detail") or d.get("message") or raw[:300]
    except (ValueError, AttributeError, TypeError):
        return raw[:300]


def request(url, method="GET", body=None, raw=None, ctype="application/json", key=None, retry=True):
    """retry=False for requests that could create something twice if repeated."""
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, method=method)
        if key:
            req.add_header("x-api-key", key)
        if data is not None:
            req.add_header("Content-Type", ctype)
        try:
            with _opener.open(req, timeout=60) as r:
                text = r.read().decode()
                return json.loads(text) if text else {}
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            if attempt < 4 and (e.code == 429 or (retry and e.code >= 500)):
                wait = e.headers.get("Retry-After") or ""
                time.sleep(min(int(wait), 60) if wait.isdigit() else 2 ** (attempt + 1))
                continue
            if e.code == 429:
                raise ApiError(429, "too many requests. Wait a minute, then try again.") from None
            raise ApiError(e.code, _describe(text)) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if retry and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            raise ApiError("no response", str(e)) from None


def find_user(name):
    d = request(USERS + "/v1/usernames/users", "POST", {"usernames": [name], "excludeBannedUsers": True})
    if not d.get("data"):
        raise AppError(f"No Roblox user is called '{name}'.")
    return str(d["data"][0]["id"])


def universe_from_place(place_id):
    u = request(f"{API}/universes/v1/places/{place_id}/universe").get("universeId")
    if not u:
        raise AppError("Roblox couldn't find a game at that link.")
    return str(u)


def _from_roblox_cdn(url):
    u = urllib.parse.urlsplit(url)
    return u.scheme == "https" and (u.hostname or "").endswith(".rbxcdn.com")


def preview_urls(asset_ids, size="384x216"):
    """{asset id: picture address} from Roblox's public preview service. No API key involved."""
    d = request(f"{THUMBS}/v1/assets?assetIds={','.join(asset_ids)}&size={size}&format=Png&isCircular=false")
    return {str(x["targetId"]): x["imageUrl"] for x in d.get("data") or []
            if x.get("state") == "Completed" and _from_roblox_cdn(x.get("imageUrl") or "")}


def save_previews(ids, folder, size="384x216"):
    """Downloads pictures we don't have yet. Returns the ids that are on disk."""
    missing = [i for i in ids if not (folder / i).exists()]

    def fetch(item):
        try:
            (folder / item[0]).write_bytes(download_picture(item[1]))
        except (OSError, AppError):
            pass  # a missing picture is never worth stopping for

    for n in range(0, len(missing), 50):
        try:
            with ThreadPoolExecutor(6) as pool:
                list(pool.map(fetch, preview_urls(missing[n:n + 50], size).items()))
        except AppError:
            pass
    return [i for i in ids if (folder / i).exists()]


def download_picture(url, limit=5_000_000):
    with _opener.open(url, timeout=30) as r:
        data = r.read(limit + 1)
    if len(data) > limit or not data.startswith((b"\x89PNG", b"\xff\xd8\xff")):
        raise AppError("Not a picture")
    return data


class Client:
    def __init__(self, key):
        self.key = key

    def call(self, method, path, body=None, **kw):
        return request(API + path, method, body, key=self.key, **kw)

    def pages(self, path, field):
        token = None
        while True:
            sep = "&" if "?" in path else "?"
            d = self.call("GET", path + (f"{sep}pageToken={urllib.parse.quote(token)}" if token else ""))
            yield from d.get(field) or []
            token = d.get("nextPageToken")
            if not token:
                return

    def options(self, universe):
        return self.call("GET", f"{ADS}/campaign-options?universeId={universe}&objective=PLAYS")

    def campaigns(self):
        return list(self.pages(f"{ADS}/campaigns", "campaigns"))

    def library(self):
        return [c for c in self.pages(f"{ADS}/creatives", "creatives") if not c.get("isArchived")]

    def upload(self, path, name, user_id):
        meta = {"assetType": "Image", "displayName": name[:50], "description": "Ad thumbnail",
                "creationContext": {"creator": {"userId": str(user_id)}}}
        b = uuid.uuid4().hex
        body = (f'--{b}\r\nContent-Disposition: form-data; name="request"\r\n\r\n{json.dumps(meta)}\r\n'
                f'--{b}\r\nContent-Disposition: form-data; name="fileContent"; filename="thumb{path.suffix}"\r\n'
                f"Content-Type: {TYPES[path.suffix]}\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{b}--\r\n".encode()
        op = self.call("POST", "/assets/v1/assets", raw=body, ctype=f"multipart/form-data; boundary={b}", retry=False)
        op_id = op.get("operationId") or op["path"].split("/")[-1]
        for _ in range(60):
            if op.get("done"):
                break
            time.sleep(2)
            op = self.call("GET", f"/assets/v1/operations/{op_id}")
        res = op.get("response") or {}
        if not res.get("assetId"):
            raise AppError(f"Upload failed: {op.get('error') or op.get('status') or 'timed out'}")
        if (res.get("moderationResult") or {}).get("moderationState") == "Rejected":
            raise AppError("Roblox moderation rejected this image.")
        return str(res["assetId"])

    def tag(self, asset_id, universe):
        """Add the image to the ads asset library, tagged with the game."""
        try:
            self.call("POST", f"{ADS}/creatives", {"assetId": asset_id, "universeId": str(universe)})
        except ApiError as e:
            if e.code != 409:  # 409 = already in the library
                raise

    def totals(self, universe, metric, dimension, ids, start, end):
        """One request for many campaigns or ads: {id: total}. Roblox allows 30 of these a minute."""
        d = self.call("POST", f"/analytics-query-api/v1/universes/{universe}/metrics",
                      {"metric": metric, "granularity": "None", "startTime": start, "endTime": end,
                       "breakdown": [dimension], "limit": len(ids),
                       "filter": [{"dimension": dimension, "operation": "In", "values": ids}]})
        for _ in range(30):
            if d.get("done", True):
                break
            time.sleep(2)
            d = self.call("GET", "/analytics-query-api/" + d["path"].lstrip("/"))
        if d.get("error"):
            raise AppError(f"Roblox analytics: {d['error'].get('message') or d['error']}")
        if not d.get("done", True):
            raise AppError("Roblox analytics took too long. Try again in a minute.")
        out = {}
        for series in (d.get("response") or {}).get("values") or []:
            key = next((b.get("value") for b in series.get("breakdowns") or [] if b.get("dimension") == dimension), None)
            if key in ids:
                out[key] = out.get(key, 0) + sum(p.get("value") or 0 for p in series.get("dataPoints") or [])
        return out
