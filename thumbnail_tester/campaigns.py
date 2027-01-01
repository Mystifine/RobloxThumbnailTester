"""Plan, launch, measure and stop one-thumbnail campaigns."""
import math
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .roblox import ADS, ApiError, AppError, Client

ENDED = {"COMPLETED", "EXPIRED", "CANCELLED"}


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.now(timezone.utc)


def next_half_hour():
    t = (now() + timedelta(minutes=5)).replace(second=0, microsecond=0)
    return t + timedelta(minutes=30 - t.minute % 30)


def is_live(c):
    return c.get("status") == "ACTIVE" and not ENDED & set(c.get("deliveryStatusReasons") or [])


def can_turn_on(c):
    return c.get("status") == "PAUSED" and not ENDED & set(c.get("deliveryStatusReasons") or [])


def usd(micros):
    return int(micros or 0) / 1e6


def client(store):
    if not store.key():
        raise AppError("Add your Roblox API key in Setup first.")
    return Client(store.key())


def game(settings, universe):
    g = next((g for g in settings["games"] if g["universe_id"] == str(universe)), None)
    if not g:
        raise AppError("Add a game in Setup first.")
    return g


def plan(store, universe, count, budget):
    """Read-only. Everything that could block a launch, checked before anything is created."""
    s, api = store.settings(), client(store)
    g = game(s, universe)
    if not (isinstance(budget, (int, float)) and math.isfinite(budget) and budget > 0):
        raise AppError("Enter a daily budget above 0.")
    opt = api.options(g["universe_id"])
    el = opt.get("eligibility") or {}
    if el.get("eligible") is False:
        raise AppError(f"Roblox says this game can't be advertised ({', '.join(el.get('reasons') or ['no reason given'])}).")
    if opt.get("paymentTypes") and "ADS_CREDIT" not in opt["paymentTypes"]:
        raise AppError("Ad credit isn't available. Your balance may be below the minimum daily budget.")
    days, minimum = 3650, 0
    for b in opt.get("budgetConstraints") or []:
        if b.get("budgetType") == "DAILY":
            minimum = usd(b.get("minimumAmountMicros"))
            days = int(b.get("maximumDurationInDays") or days)
    existing = api.campaigns()
    live = [c for c in existing if is_live(c)]
    active = sum(usd((c.get("budget") or {}).get("amountMicros")) for c in live)
    problem = f"Roblox's minimum is {minimum:g} ad credits a day per campaign." if budget < minimum else None
    return {"problem": problem, "total": count * budget, "active_count": len(live), "active_total": active,
            "start": iso(next_half_hour()), "_days": days, "_existing": existing}


def campaign_name(settings, g, thumb, budget):
    try:
        return settings["name_format"].format(game=g["name"], thumb=thumb, budget=f"{budget:g}",
                                              date=datetime.now().strftime("%Y-%m-%d"))
    except (KeyError, IndexError, ValueError):
        raise AppError("The campaign name format can only use {game}, {thumb}, {budget} and {date}.") from None


def launch(store, universe, items, budget, update=lambda i, status, note="": None):
    """items: [{"name", "sha"}] for new images or [{"name", "asset"}] for library images."""
    p = plan(store, universe, len(items), budget)
    if p["problem"]:
        raise AppError(p["problem"])
    s, state, api = store.settings(), store.state(), client(store)
    g = game(s, universe)
    for it in items:
        campaign_name(s, g, it["name"], budget)
    ready = []
    for i, it in enumerate(items):  # upload everything first so all campaigns can share one start time
        try:
            asset = it.get("asset") or state["assets"].get(it["sha"])
            if not asset:
                update(i, "working", "Uploading")
                asset = api.upload(store.image(it["sha"]), it["name"], s["user_id"])
                state["assets"][it["sha"]] = asset
                store.save_state(state)
            if it.get("sha"):
                try:
                    api.tag(asset, universe)
                except ApiError:
                    pass  # the tag is a convenience; the campaign works without it
            update(i, "working", "Uploaded")
            ready.append((i, it, str(asset)))
        except AppError as e:
            update(i, "failed", str(e))
    start, checked = iso(next_half_hour()), False
    for i, it, asset in ready:
        try:
            pkey = f"{universe}:{asset}"
            old = state["pending"].get(pkey)
            # A previous try may have created the campaign without us hearing back.
            camp = next((c for c in p["_existing"] if old and c.get("name") == old["name"]
                         and asset in map(str, c.get("creativeAssetIds") or [])
                         and (c.get("schedule") or {}).get("startTime", "")[:16] == old["schedule"]["startTime"][:16]), None)
            micros = str(round(budget * 1e6))
            if not camp:
                if old and old["schedule"]["startTime"] > iso(now()) and old["budget"]["amountMicros"] == micros:
                    body = old  # same body and key, so Roblox won't make a duplicate
                else:
                    body = {"idempotencyKey": str(uuid.uuid4()), "name": campaign_name(s, g, it["name"], budget),
                            "objective": "PLAYS", "paymentType": "ADS_CREDIT", "targetUniverseId": str(universe),
                            "creativeAssetIds": [asset], "budget": {"type": "DAILY", "amountMicros": micros},
                            "schedule": {"startTime": start, "durationInDays": p["_days"]}}
                if not checked:
                    v = api.call("POST", f"{ADS}/campaigns:validate", body)
                    if not v.get("valid"):
                        why = "; ".join(e.get("message") or e.get("reason") or str(e) for e in v.get("errors") or [])
                        raise AppError(f"Roblox rejected the campaign settings: {why or 'no reason given'}")
                    checked = True
                state["pending"][pkey] = body
                store.save_state(state)
                camp = api.call("POST", f"{ADS}/campaigns", body)
            state["campaigns"].append({"id": camp["id"], "name": camp.get("name"), "thumb": it["name"],
                                       "universe": str(universe), "asset": asset, "sha": it.get("sha")})
            state["pending"].pop(pkey, None)
            store.save_state(state)
            note = ""
            if camp.get("autoReloadAdCreditEnabled"):
                try:
                    api.call("PATCH", f"{ADS}/campaigns/{camp['id']}", {"autoReloadAdCreditEnabled": False})
                except ApiError:
                    note = "Auto-reload is ON and couldn't be turned off. Turn it off in Ads Manager."
            update(i, "done", note)
        except AppError as e:
            update(i, "failed", str(e))


def ctr_range(clicks, impressions):
    """Rough 95% range for the true CTR (Wilson score interval)."""
    if not impressions:
        return None
    z, n, p = 1.96, impressions, min(clicks / impressions, 1)
    mid, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [max(0, (mid - half) / (1 + z * z / n)), min(1, (mid + half) / (1 + z * z / n))]


MAX_OFF = 25  # turned-off campaigns to show, newest first
METRICS = ("SponsoredAdsImpressions", "SponsoredAdsClicks", "SponsoredAdsSpendUsd")
PERIODS = {"all": timedelta(days=1400),  # Roblox keeps about four years
           "7d": timedelta(days=7), "24h": timedelta(days=1)}


class Stats:
    """Remembers the last numbers, so changing the view never asks Roblox again."""
    FRESH, MIN_GAP = 60, 10  # seconds

    def __init__(self):
        self.lock, self.saved, self.ads = threading.Lock(), {}, {}
        self.tops, self.names = {}, {"at": 0, "data": {}}

    def last(self, universe, period="all"):
        return self.saved.get((str(universe), period), {"at": 0, "ids": set(), "data": {}})

    def load(self, api, universe, found, force=False, period="all"):
        """Returns ({campaign id: (impressions, clicks, spend)}, problem or None)."""
        ids = [c["id"] for c in found if began(c) < iso(now())]
        with self.lock:  # a second request waits, then reuses the first one's answer
            old = self.last(universe, period)
            age = time.monotonic() - old["at"] if old["at"] else 1e9
            if not ids or age < (self.MIN_GAP if force else self.FRESH) and set(ids) <= old["ids"]:
                return old["data"], None
            oldest = iso(now() - PERIODS[period])
            start = max(oldest, min(began(c) for c in found if c["id"] in ids))
            try:
                data = self.fetch(api, universe, ids, start)
            except AppError as e:
                return old["data"], str(e)
            self.saved[str(universe), period] = {"at": time.monotonic(), "ids": set(ids), "data": data}
            return data, None

    def fetch(self, api, universe, ids, start):
        end = iso(now())
        try:
            imp, clicks, spend = (api.totals(universe, m, "CampaignId", ids, start, end) for m in METRICS)
        except ApiError as e:
            if e.code != 400:
                raise
            imp = {}
        if not imp:  # nothing matched by campaign, so look the numbers up by ad instead
            self.find_ads(api, ids)
            owner = {a: i for i in ids for a in self.ads[i]}
            if not owner:
                return {}
            by_ad = [api.totals(universe, m, "AdId", list(owner), start, end) for m in METRICS]
            imp, clicks, spend = ({} for _ in METRICS)
            for target, source in zip((imp, clicks, spend), by_ad):
                for ad, n in source.items():
                    target[owner[ad]] = target.get(owner[ad], 0) + n
        return {i: (imp[i], clicks.get(i, 0), spend.get(i, 0)) for i in imp}

    def find_ads(self, api, ids, counts=None):
        """Fills self.ads with {campaign id: {ad id: image asset id}}. A campaign's ads rarely change, so ask once."""
        for cid, count in (counts or {}).items():
            if len(self.ads.get(cid, {})) < count:
                self.ads.pop(cid, None)  # thumbnails were added since we last looked
        missing = [i for i in ids if i not in self.ads]
        with ThreadPoolExecutor(4) as pool:
            for cid, ads in zip(missing, pool.map(lambda i: {a["id"]: str(a.get("creativeAssetId") or "") for a in
                                                            api.pages(f"{ADS}/campaigns/{i}/ads", "ads")}, missing)):
                self.ads[cid] = ads

    def find_names(self, api):
        if time.monotonic() - self.names["at"] > 600 or not self.names["at"]:
            self.names = {"at": time.monotonic(),
                          "data": {str(x["assetId"]): x.get("assetName") for x in api.library()}}
        return self.names["data"]

    def every_ad(self, api, universe, found):
        """Lifetime numbers for each thumbnail in each campaign: [(campaign, asset, impressions, clicks, spend)]."""
        with self.lock:
            started = [c for c in found if began(c) < iso(now())]
            counts = {c["id"]: len(c.get("creativeAssetIds") or []) for c in started}
            self.find_ads(api, counts, counts)
            ads, totals = [a for cid in counts for a in self.ads[cid]], [{} for _ in METRICS]
            if ads:
                start = max(iso(now() - PERIODS["all"]), min(map(began, started)))
                for i in range(0, len(ads), 200):
                    for total, m in zip(totals, METRICS):
                        total.update(api.totals(universe, m, "AdId", ads[i:i + 200], start, iso(now())))
            return [(c, self.ads[c["id"]][a], *(t.get(a, 0) for t in totals)) for c in started for a in self.ads[c["id"]]]

    def best(self, api, universe, found):
        """The strongest thumbnail so far in each campaign that has several: {campaign id: {...}}."""
        several = {c["id"]: len(c["creativeAssetIds"]) for c in found
                   if len(c.get("creativeAssetIds") or []) > 1 and began(c) < iso(now())}
        with self.lock:
            old = self.tops.get(str(universe))
            if not several or old and time.monotonic() - old["at"] < self.FRESH and set(several) <= old["ids"]:
                return old["data"] if old else {}
            self.find_ads(api, several, several)
            ads = [a for cid in several for a in self.ads[cid]]
            if not ads:
                return {}
            start = max(iso(now() - PERIODS["all"]), min(began(c) for c in found if c["id"] in several))
            imp, clicks = (api.totals(universe, m, "AdId", ads, start, iso(now())) for m in METRICS[:2])
            self.find_names(api)
            out = {}
            for cid in several:
                # Rank by the low end of the likely range, so two lucky clicks can't win.
                ranked = [(ctr_range(clicks.get(a, 0), imp[a])[0], imp[a], a) for a in self.ads[cid] if imp.get(a)]
                if ranked:
                    low, n, ad = max(ranked)
                    asset = self.ads[cid][ad]
                    out[cid] = {"asset": asset, "name": self.names["data"].get(asset) or f"Image {asset}",
                                "ctr": clicks.get(ad, 0) / n, "impressions": n}
            self.tops[str(universe)] = {"at": time.monotonic(), "ids": set(several), "data": out}
            return out


def began(c):
    return (c.get("schedule") or {}).get("startTime") or c.get("createTime") or iso(now())


def listed(api, universe, limit=MAX_OFF):
    everything = api.campaigns()
    found = [c for c in everything if str(c.get("targetUniverseId")) == str(universe)]
    off = sorted((c for c in found if not is_live(c)), key=lambda c: c.get("createTime") or "", reverse=True)
    return everything, off, [c for c in found if is_live(c)] + off[:limit]


def best(store, stats, universe):
    api = client(store)
    return {"best": stats.best(api, universe, listed(api, universe)[2])}


def results(store, stats, universe, with_stats=True, force=False, period="all"):
    """Every campaign for this game, whether it was made here or in Ads Manager."""
    if period not in PERIODS:
        raise AppError("Unknown time range.")
    s, api = store.settings(), client(store)
    made_here = {c["id"]: c for c in store.state()["campaigns"]}
    everything, off, shown = listed(api, universe)
    data, problem = (stats.load(api, universe, shown, force, period) if with_stats else
                     (stats.last(universe, period)["data"], None))

    def row(c):
        here = made_here.get(c["id"], {})
        why = c.get("deliveryStatusReasons") or []
        label = ("Off" if can_turn_on(c) else "Ended" if not is_live(c) else "Learning" if "LEARNING" in why else
                 "Scheduled" if "SCHEDULED" in why else
                 {"SERVING": "Running", "IN_REVIEW": "In review", "REJECTED": "Rejected",
                  "NOT_SERVING": "Not running"}.get(c.get("deliveryStatus"), "Unknown"))
        imp, clicks, spend = data.get(c["id"], (None, None, None))
        return {"id": c["id"], "thumb": here.get("thumb") or c.get("name") or c["id"], "sha": here.get("sha"),
                "made_here": bool(here), "asset": str((c.get("creativeAssetIds") or [""])[0]), "thumb_count": len(c.get("creativeAssetIds") or []),
                "status": label, "live": is_live(c), "can_turn_on": can_turn_on(c),
                "budget": usd((c.get("budget") or {}).get("amountMicros")), "budget_type": (c.get("budget") or {}).get("type"),
                "impressions": imp, "clicks": clicks, "spend": spend, "ctr": clicks / imp if imp else None, "cpc": spend / clicks if clicks else None,
                "range": ctr_range(clicks, imp) if imp else None, "enough": bool(imp and imp >= s["min_impressions"])}

    rows = sorted(map(row, shown), key=lambda r: (r["live"], r["enough"], r["ctr"] or 0), reverse=True)
    return {"rows": rows, "problem": problem, "off_count": len(off), "off_hidden": max(0, len(off) - MAX_OFF),
            "other_games": 0 if shown else len(everything)}


def switch(store, universe, ids, on):
    """Turn campaigns on or off, limited to ones that advertise the chosen game."""
    api, out = client(store), []
    allowed = {c["id"] for c in api.campaigns() if str(c.get("targetUniverseId")) == str(universe)}
    for cid in ids:
        try:
            if cid not in allowed:
                raise AppError("This campaign wasn't found for this game.")
            api.call("PATCH", f"{ADS}/campaigns/{cid}", {"status": "ACTIVE" if on else "PAUSED"})
            out.append({"id": cid, "ok": True})
        except AppError as e:
            out.append({"id": cid, "ok": False, "error": str(e)})
    return out
