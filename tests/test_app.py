import csv
import http.client
import importlib.util
import io
import json
import os
import stat
import tempfile
import threading
import time
import unittest
import zipfile
from unittest import mock

from tests.fake_roblox import FakeRoblox
from thumbnail_tester import campaigns, roblox
from thumbnail_tester.server import App, Server, handler
from thumbnail_tester.store import Store

PNG = b"\x89PNG\r\n\x1a\n"


class AppTest(unittest.TestCase):
    def setUp(self):
        self.fake, self.tmp = FakeRoblox(), tempfile.TemporaryDirectory()
        for name, value in (("API", self.fake.url), ("USERS", self.fake.url), ("THUMBS", self.fake.url),
                            ("_from_roblox_cdn", lambda u: u.startswith(self.fake.url))):
            p = mock.patch.object(roblox, name, value)
            p.start()
            self.addCleanup(p.stop)
        real_sleep = time.sleep
        p = mock.patch.object(roblox.time, "sleep", lambda s: real_sleep(.001))
        p.start()
        self.addCleanup(p.stop)
        self.app = App(Store(self.tmp.name))
        self.srv = Server(("127.0.0.1", 0), handler(self.app))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.tmp.cleanup)
        for s in (self.srv, self.fake.server):
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)

    def post(self, name, data=None, raw=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
        c.request("POST", "/api/" + name, raw if raw is not None else json.dumps(data or {}),
                  {"X-Token": self.app.token, **(headers or {})})
        r = c.getresponse()
        out = r.status, json.loads(r.read())
        c.close()
        return out

    def ok(self, name, data=None, raw=None):
        code, d = self.post(name, data, raw)
        self.assertEqual(code, 200, d)
        return d

    def ready(self):
        self.ok("save", {"key": "good-key", "username": "builder"})
        self.ok("add-game", {"name": "Kick to Steal a Striker", "link": "https://www.roblox.com/games/555/Kick"})

    def order(self, *names, budget=1):
        return {"universe": "123", "budget": budget,
                "items": [{"name": n, "sha": self.ok("image", raw=PNG + n.encode())["sha"]} for n in names]}

    def launch(self, order):
        self.ok("launch", order)
        for _ in range(500):
            job = self.ok("job")
            if not job["running"]:
                return job
            time.sleep(.01)
        self.fail("launch never finished")

    def test_setup_and_key_safety(self):
        self.ready()
        s = self.ok("settings")
        self.assertEqual((s["user_id"], s["games"][0]["universe_id"], s["has_key"]), ("42", "123", True))
        self.assertNotIn("good-key", json.dumps(s))
        self.assertEqual(s["data_dir"], self.tmp.name)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.app.store.env.stat().st_mode), 0o600)
        self.ok("check")
        self.assertFalse(self.ok("forget-key")["has_key"])
        self.assertIn("API key", self.post("check")[1]["error"])

    def test_bad_key_is_explained(self):
        self.ready()
        self.ok("save", {"key": "wrong"})
        code, d = self.post("check")
        self.assertEqual(code, 400)
        self.assertIn("401", d["error"])

    def test_other_websites_are_refused(self):
        self.assertEqual(self.post("settings", headers={"X-Token": "x"})[0], 403)
        self.assertEqual(self.post("settings", headers={"Host": "evil.example"})[0], 403)

    def test_launch_one_campaign_per_image(self):
        self.ready()
        job = self.launch(self.order("KSS-1", "KSS-2", "KSS-3"))
        self.assertIsNone(job["error"])
        self.assertEqual([i["status"] for i in job["items"]], ["done"] * 3)
        b = self.fake.bodies[0]
        self.assertEqual(b["name"], "Kick to Steal a Striker | KSS-1 | 1 ADC")
        self.assertEqual(b["budget"], {"type": "DAILY", "amountMicros": "1000000"})
        self.assertEqual((b["objective"], b["paymentType"], b["creativeAssetIds"]), ("PLAYS", "ADS_CREDIT", ["901"]))
        self.assertNotIn("targeting", b)
        self.assertRegex(b["schedule"]["startTime"], r":(00|30):00Z$")
        self.assertEqual(len({x["schedule"]["startTime"] for x in self.fake.bodies}), 1)
        self.assertEqual(self.fake.tags[0], {"assetId": "901", "universeId": "123"})
        self.assertTrue(all(c["autoReloadAdCreditEnabled"] is False for c in self.fake.campaigns))

    def test_minimum_budget_blocks_before_anything_is_created(self):
        self.ready()
        order = self.order("a", "b")
        self.fake.minimum = 5_000_000
        self.assertIn("minimum is 5", self.ok("plan", order)["problem"])
        self.assertIn("minimum is 5", self.launch(order)["error"])
        self.assertEqual((self.fake.uploads, self.fake.bodies), (0, []))
        for bad in (0, -1, None, "1"):
            self.assertEqual(self.post("plan", {**order, "budget": bad})[0], 400)

    def test_other_campaigns_do_not_block_a_launch(self):
        self.ready()
        self.fake.campaigns.append({"id": "c9", "name": "Mine", "status": "ACTIVE", "budget": {"amountMicros": "99000000"}})
        p = self.ok("plan", self.order("a"))
        self.assertEqual((p["problem"], p["total"], p["active_count"], p["active_total"]), (None, 1, 1, 99))
        self.assertEqual(self.launch(self.order("a"))["items"][0]["status"], "done")

    def test_version_matches_installer(self):
        from pathlib import Path
        from thumbnail_tester import __version__
        self.assertIn(f'AppVersion "{__version__}"', (Path(__file__).parent.parent / "installer/setup.iss").read_text())

    def test_retry_after_lost_reply_does_not_duplicate(self):
        self.ready()
        order = self.order("a")
        self.fake.lose_reply = True
        self.assertEqual(self.launch(order)["items"][0]["status"], "failed")
        self.fake.lose_reply = False
        self.assertEqual(self.launch(order)["items"][0]["status"], "done")
        self.assertEqual((len(self.fake.campaigns), self.fake.uploads), (1, 1))

    def test_results_library_and_stop(self):
        self.ready()
        lib = self.ok("library")["items"]
        self.launch({"universe": "123", "budget": 1, "items": lib})
        self.launch(self.order("b", "c", "d"))
        for c in self.fake.campaigns:
            c["schedule"]["startTime"] = "2026-01-01T00:00:00Z"
        manual = {"status": "ACTIVE", "schedule": {"startTime": "2026-01-01T00:00:00Z"}}
        self.fake.campaigns += [
            {**manual, "id": "c5", "name": "By hand", "targetUniverseId": "123", "creativeAssetIds": ["1", "2"]},
            {**manual, "id": "c6", "name": "Paused", "targetUniverseId": "123", "status": "PAUSED"},
            {**manual, "id": "c7", "name": "Other game", "targetUniverseId": "999"}]
        d = self.ok("results", {"universe": "123"})
        rows = [r for r in d["rows"] if r["live"]]
        self.assertEqual([r["thumb"] for r in rows], ["KSS-054_geode", "b", "By hand", "c", "d"])
        self.assertEqual([r["enough"] for r in rows], [True, True, True, True, False])
        self.assertEqual((rows[2]["made_here"], rows[2]["thumb_count"], d["off_count"]), (False, 2, 1))
        self.assertLess(rows[0]["range"][0], rows[0]["ctr"])
        self.assertAlmostEqual(rows[0]["cpc"], rows[0]["spend"] / rows[0]["clicks"])
        everything = d["rows"]
        self.assertEqual([r["status"] for r in everything if r["thumb"] == "Paused"], ["Off"])
        self.assertEqual(everything[-1]["thumb"], "Paused")
        out = self.ok("switch", {"universe": "123", "ids": ["c0", "c5", "c7"], "on": False})["results"]
        self.assertEqual([r["ok"] for r in out], [True, True, False])
        self.assertEqual([c["id"] for c in self.fake.campaigns if c["status"] == "PAUSED"], ["c0", "c5", "c6"])
        self.assertEqual(sum(r["live"] for r in self.ok("results", {"universe": "123"})["rows"]), 3)
        self.ok("switch", {"universe": "123", "ids": ["c0"], "on": True})
        self.assertEqual(self.fake.campaigns[0]["status"], "ACTIVE")
        self.assertEqual(self.ok("results", {"universe": "555"})["other_games"], 7)

    def many(self, n):
        self.ready()
        self.fake.campaigns += [{"id": f"c{i}", "name": f"n{i}", "targetUniverseId": "123", "status": "ACTIVE",
                                 "schedule": {"startTime": "2026-01-01T00:00:00Z"}} for i in range(n)]

    def test_many_campaigns_use_three_requests_and_are_reused(self):
        self.many(40)
        threads = [threading.Thread(target=self.ok, args=("results", {"universe": "123"})) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        d = self.ok("results", {"universe": "123", "force": True})
        self.assertEqual(self.fake.stat_calls, 3)
        self.assertTrue(all(r["impressions"] for r in d["rows"]))
        self.assertEqual(len(d["rows"]), 40)

    def test_falls_back_to_ads_when_campaign_ids_do_not_match(self):
        self.many(3)
        self.fake.dimensions = ("AdId",)
        self.assertEqual([r["impressions"] for r in self.ok("results", {"universe": "123"})["rows"]], [8600, 8350, 7900])

    def test_rate_limit_keeps_the_last_numbers(self):
        self.many(3)
        self.ok("results", {"universe": "123"})
        self.fake.stat_limit = 0
        self.app.stats.MIN_GAP = 0
        d = self.ok("results", {"universe": "123", "force": True})
        self.assertIn("Wait a minute", d["problem"])
        self.assertTrue(all(r["impressions"] for r in d["rows"]))

    def test_time_range(self):
        self.many(2)
        self.ok("results", {"universe": "123"})
        self.assertEqual(self.fake.starts[-1], "2026-01-01T00:00:00Z")
        self.ok("results", {"universe": "123", "period": "24h"})
        self.assertGreater(self.fake.starts[-1], campaigns.iso(campaigns.now() - campaigns.timedelta(hours=25)))
        self.ok("results", {"universe": "123"})
        self.assertEqual(self.fake.stat_calls, 6)
        self.assertEqual(self.post("results", {"universe": "123", "period": "x"})[0], 400)

    def test_best_thumbnail_ignores_lucky_starts(self):
        self.many(1)
        self.fake.campaigns[0]["creativeAssetIds"] = ["77", "88", "99"]  # 8,600 / 8,350 / 7,900 impressions
        best = self.ok("best", {"universe": "123"})["best"]["c0"]
        self.assertEqual((best["asset"], best["name"], best["impressions"]), ("77", "KSS-054_geode", 8600))
        self.ok("best", {"universe": "123"})
        self.assertEqual(self.fake.stat_calls, 2)

    def test_previews_are_saved_and_need_the_token(self):
        self.assertEqual(self.ok("previews", {"ids": ["5", "666", "../x"]}), {"ready": ["5"]})
        for token, code in ((self.app.token, 200), ("bad", 404)):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
            c.request("GET", f"/preview/5?t={token}")
            self.assertEqual(c.getresponse().status, code)
            c.close()
        self.fake.picture = b"<svg>"
        self.assertEqual(self.ok("previews", {"ids": ["6"]}), {"ready": []})

    def test_only_roblox_picture_addresses_are_trusted(self):
        fresh = importlib.util.module_from_spec(roblox.__spec__)
        roblox.__spec__.loader.exec_module(fresh)
        for url, ok in (("https://tr.rbxcdn.com/a", True), ("http://tr.rbxcdn.com/a", False),
                        ("https://rbxcdn.com.evil.example/a", False), ("https://127.0.0.1/a", False)):
            self.assertEqual(fresh._from_roblox_cdn(url), ok)

    def test_export(self):
        self.ready()
        self.launch(self.order("KSS-1"))  # asset 901, original image, alone in c0
        for c in self.fake.campaigns:
            c["schedule"]["startTime"] = "2026-01-01T00:00:00Z"
        self.fake.campaigns += [
            {"id": "c5", "name": 'Shared, "two"', "targetUniverseId": "123", "status": "PAUSED", "creativeAssetIds": ["901", "77", "666"],
             "budget": {"type": "DAILY", "amountMicros": "5000000"}, "schedule": {"startTime": "2026-02-01T00:00:00Z"}},
            {"id": "c7", "name": "Other game", "targetUniverseId": "999", "status": "ACTIVE", "creativeAssetIds": ["5"],
             "schedule": {"startTime": "2026-01-01T00:00:00Z"}}]
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
        conn.request("POST", "/api/export", '{"universe": "123"}', {"X-Token": self.app.token})
        res = conn.getresponse()
        info, body = json.loads(res.headers["X-Export"]), res.read()
        conn.close()
        self.assertEqual((info["thumbnails"], info["campaigns"], info["missing"]), (3, 2, 1))
        self.assertRegex(info["file"], r"^KickToStealAStriker_[0-9-]+[.]zip$")
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertNotIn(b"good-key", b"".join(z.read(n) for n in z.namelist()))
        table = lambda n: list(csv.DictReader(io.StringIO(z.read(n).decode("utf-8-sig"))))
        thumbs, camps = {t["asset_id"]: t for t in table("thumbnails.csv")}, table("campaigns.csv")
        self.assertEqual(len(camps), 4)
        one = thumbs["901"]
        self.assertEqual(int(one["impressions"]), sum(int(c["impressions"]) for c in camps if c["asset_id"] == "901"))
        self.assertEqual((one["thumbnail"], one["image_quality"], one["campaigns_alone"], one["campaigns_shared"]),
                         ("KSS-1", "original", "1", "1"))
        self.assertEqual([t["vs_best"] for t in table("thumbnails.csv")], ["best", "too close to call", "clearly lower"])
        readme = z.read("README.txt").decode("utf-8-sig")
        for column in {**one, **camps[0]}:
            self.assertRegex(readme, rf"(?m)^{column} ", f"{column} isn't explained in the README")
        self.assertEqual(z.read(one["image_file"]), PNG + b"KSS-1")
        self.assertEqual((thumbs["77"]["thumbnail"], thumbs["77"]["image_quality"]), ("KSS-054_geode", "preview"))
        self.assertEqual(thumbs["666"]["image_file"], "")
        self.assertIn("1 image(s) could not", z.read("README.txt").decode("utf-8-sig"))
        self.fake.campaigns.clear()
        self.assertIn("nothing to export", self.post("export", {"universe": "123"})[1]["error"])

    def test_zero_clicks_still_has_a_range(self):
        low, high = campaigns.ctr_range(0, 117)
        self.assertAlmostEqual(low, 0, places=6)
        self.assertTrue(.02 < high < .04)

    def test_zero_clicks_has_no_cost_per_click(self):
        self.many(1)
        with mock.patch("tests.fake_roblox.STATS", [(900, 0)] * 4):
            row = self.ok("results", {"universe": "123"})["rows"][0]
        self.assertEqual((row["clicks"], row["cpc"]), (0, None))

    def test_only_images_accepted(self):
        self.assertEqual(self.post("image", raw=b"<svg>")[0], 400)


if __name__ == "__main__":
    unittest.main()
