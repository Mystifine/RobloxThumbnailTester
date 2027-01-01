"""A tiny stand-in for the Roblox APIs, so tests never touch a real account or spend anything."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

STATS = [(8600, 129), (8350, 74), (7900, 44), (620, 3)]


class FakeRoblox:
    def __init__(self):
        self.campaigns, self.bodies, self.tags, self.by_key = [], [], [], {}
        self.uploads, self.minimum, self.lose_reply, self.keys_seen = 0, 1_000_000, False, set()
        self.picture, self.asked, self.starts = b'\x89PNG\r\n\x1a\nfake', [], []
        self.stat_calls, self.stat_limit, self.dimensions = 0, 30, ('CampaignId', 'AdId')
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, d):
                b = d if isinstance(d, bytes) else json.dumps(d).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def handle_any(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                q = parse_qs(urlsplit(self.path).query)
                fake.asked = [int(i) for i in q.get("assetIds", [""])[0].split(",") if i]
                self.reply(*fake.route(self.command, self.path.split("?")[0], raw, self.headers.get("x-api-key")))

            do_GET = do_POST = do_PATCH = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def route(self, method, p, raw, key):
        if p == "/v1/usernames/users":
            assert key is None, "the API key must not go to the public users API"
            return 200, {"data": [{"id": 42}] if json.loads(raw)["usernames"] == ["builder"] else []}
        if p.startswith("/universes/v1/places/"):
            return 200, {"universeId": 123}
        if p == "/v1/assets":
            assert key is None, "the API key must not go to the public preview service"
            return 200, {"data": [{"targetId": i, "state": "Blocked" if i == 666 else "Completed",
                                   "imageUrl": f"{self.url}/cdn/{i}"} for i in self.asked]}
        if p.startswith("/cdn/"):
            assert key is None
            return 200, self.picture
        if key != "good-key":
            return 401, {"errors": [{"message": "Invalid API Key"}]}
        if p.endswith("/campaign-options"):
            return 200, {"eligibility": {"eligible": True}, "paymentTypes": ["ADS_CREDIT"], "budgetConstraints": [
                {"budgetType": "DAILY", "minimumAmountMicros": str(self.minimum), "maximumDurationInDays": 3650}]}
        if p == "/assets/v1/assets":
            assert b'"assetType": "Image"' in raw
            self.uploads += 1
            return 200, {"path": f"operations/op{self.uploads}", "done": False}
        if "/operations/op" in p:
            return 200, {"done": True, "response": {"assetId": "90" + p.split("op")[-1]}}
        if p.endswith("/creatives"):
            if method == "POST":
                self.tags.append(json.loads(raw))
                return 201, {}
            return 200, {"creatives": [{"assetId": "77", "assetName": "KSS-054_geode"}]}
        if p.endswith(":validate"):
            return 200, {"valid": True, "errors": [], "warnings": []}
        if p.endswith("/ads"):
            c = next(c for c in self.campaigns if c["id"] == p.split("/")[-2])
            n = int(c["id"][1:])
            return 200, {"ads": [{"id": f"ad{n + 4 * k if k == 0 else n * 100 + k}", "creativeAssetId": a}
                                 for k, a in enumerate(c.get("creativeAssetIds") or ["1"])]}
        if p.endswith("/metrics"):
            self.stat_calls += 1
            if self.stat_calls > self.stat_limit:
                return 429, {"errors": [{"code": 0, "message": ""}]}
            b = json.loads(raw)
            self.starts.append(b["startTime"])
            dim, series = b["breakdown"][0], []
            for v in b["filter"][0]["values"] if dim in self.dimensions else []:
                imp, clicks = STATS[int(v.lstrip("adc")) % 4]
                n = {"SponsoredAdsImpressions": imp, "SponsoredAdsClicks": clicks, "SponsoredAdsSpendUsd": imp * .000117}
                series.append({"breakdowns": [{"dimension": dim, "value": v}], "dataPoints": [{"value": n[b["metric"]]}]})
            return 200, {"done": True, "response": {"values": series}}
        if method == "PATCH":
            c = next(c for c in self.campaigns if c["id"] == p.split("/")[-1])
            c.update(json.loads(raw))
            return 200, c
        if p.endswith("/campaigns") and method == "GET":
            return 200, {"campaigns": self.campaigns}
        if p.endswith("/campaigns"):
            b = json.loads(raw)
            self.bodies.append(b)
            if b["idempotencyKey"] not in self.by_key:
                c = {**b, "id": f"c{len(self.campaigns)}", "status": "ACTIVE", "deliveryStatus": "SERVING",
                     "deliveryStatusReasons": ["LEARNING"], "autoReloadAdCreditEnabled": True}
                self.campaigns.append(c)
                self.by_key[b["idempotencyKey"]] = c
            if self.lose_reply:
                return 400, {"errors": [{"message": "reply lost"}]}
            return 200, self.by_key[b["idempotencyKey"]]
        return 404, {}
