"""Builds one zip with every advertised thumbnail and its numbers, readable by a person or an AI."""
import csv
import io
import re
import zipfile
from datetime import datetime

from . import __version__, roblox
from .campaigns import began, can_turn_on, client, ctr_range, game, is_live, iso, listed, now, usd
from .roblox import AppError

NUMBERS = ["impressions", "clicks", "ctr_percent", "ctr_low_percent", "ctr_high_percent", "met_min_impressions",
           "spend_ad_credits", "cost_per_click_ad_credits"]
THUMBNAILS = ["thumbnail", "image_file", "image_quality", "vs_best", *NUMBERS, "campaigns_alone", "campaigns_shared", "asset_id"]
CAMPAIGNS = ["campaign", "campaign_status", "started_utc", "budget_ad_credits", "budget_type", "thumbnails_in_campaign",
             "thumbnail", "image_file", *NUMBERS, "campaign_id", "asset_id"]

README = """ROBLOX THUMBNAIL TEST RESULTS
Game: {game} (Roblox universe ID {universe})
Exported: {when} UTC by Thumbnail Tester {version}
Covers: {thumbs} thumbnails in {camps} ad campaigns, from {first} to {last}. All numbers are lifetime totals.
Totals: {imp:,} impressions, {clicks:,} clicks, {spend:.2f} ad credits spent.

WHAT THIS IS
Each thumbnail was shown as a sponsored ad for the game on Roblox. The goal is to find the image that gets the
most clicks per time shown, known as click-through rate (CTR).

FILES
thumbnails.csv   One row per thumbnail, added up across every campaign it ran in. Start here.
campaigns.csv    One row per thumbnail in each campaign, newest campaign first. Shows where each number came from.
thumbnails/      The images. The image_file column gives each one's path.

COLUMNS IN BOTH FILES
thumbnail                   Name of the image, chosen by the creator. Look at the image itself; the name is only a hint.
image_file                  Path of the image in this zip. Blank if it could not be downloaded.
impressions                 Times the ad was shown.
clicks                      Times it was clicked.
ctr_percent                 clicks / impressions x 100. So 0.58 means 0.58%, not 58%.
ctr_low_percent             The true CTR is very likely (about 95%) between low and high.
ctr_high_percent            A wide gap means little data.
met_min_impressions         "yes" if THIS ROW has {minimum:,} or more impressions, the minimum set in the app. It is a simple
                            cutoff, not a verdict. A thumbnail can be "no" in one campaign and "yes" in its total.
spend_ad_credits            Ad credits spent. 1 ad credit costs about 1 US dollar.
cost_per_click_ad_credits   spend / clicks. Blank if there were no clicks. If impressions cost about the same for every
                            image, this is just CTR seen from the other side, not extra proof.
asset_id                    Roblox's ID for the image.

ONLY IN thumbnails.csv
vs_best                     How it compares with the top row: "best", "too close to call" (the ranges overlap) or
                            "clearly lower" (they don't). Blank if no thumbnail has met the minimum yet.
image_quality               "original" is the full-size upload. "preview" is a smaller copy from Roblox.
campaigns_alone             Campaigns where this was the only thumbnail. These are the fairest tests.
campaigns_shared            Campaigns where it ran next to other thumbnails.
Row order: thumbnails that met the minimum come first. Within each group, rows go by ctr_low_percent, so a few
lucky clicks can't reach the top.

ONLY IN campaigns.csv
campaign                    Name of the ad campaign. "ADC" in a name means ad credits.
campaign_status             running, off (can be turned back on) or ended, at the time of this export.
started_utc                 Scheduled start. Roblox doesn't give the date a campaign was turned off, so don't work out
                            daily spend or speed from it.
budget_ad_credits           Budget of the whole campaign, shared by every thumbnail in it.
budget_type                 "per day" or "lifetime".
thumbnails_in_campaign      How many thumbnails shared that budget.
campaign_id                 Roblox's ID for the campaign.

HOW TO READ THE NUMBERS
1. Compare ranges, not just CTR. If two thumbnails' low-high ranges overlap, the difference may be luck.
2. Too few impressions is not the same as bad. It means unknown.
3. In shared campaigns Roblox chooses which thumbnail to show more, so few impressions does not prove an image is
   weak, and the thumbnails may have reached different players.
4. thumbnails.csv adds up campaigns from different days and budgets, which can also shift CTR.
5. CTR measures clicks only. It does not show whether those players stayed in the game.
6. Recent numbers can still change a little as Roblox finishes counting.

NOT INCLUDED
Plays, retention, playtime, home recommendation numbers (such as QPTR, the share of people shown the game on the home
page who start a real play session), images that were never advertised, a description of the game, and your API key.
To design new thumbnails from this, also say what the game is about and what its main action is.
{notes}"""


def _safe(text, fallback):
    return re.sub(r"[^\w .()-]+", "_", text).strip(" ._")[:70] or fallback


def _numbers(imp, clicks, spend, minimum):
    low, high = ctr_range(clicks, imp) or (None, None)
    pct = lambda v: "" if v is None else f"{v * 100:.3f}"
    return {"impressions": round(imp), "clicks": round(clicks), "ctr_percent": pct(clicks / imp if imp else None),
            "ctr_low_percent": pct(low), "ctr_high_percent": pct(high), "met_min_impressions": "yes" if imp >= minimum else "no",
            "spend_ad_credits": f"{spend:.4f}", "cost_per_click_ad_credits": f"{spend / clicks:.4f}" if clicks else ""}


def _csv(columns, rows):
    out = io.StringIO(newline="")
    w = csv.DictWriter(out, columns)
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode("utf-8-sig")  # the mark makes Excel read accents correctly


def build(store, stats, universe):
    """Returns (zip bytes, summary)."""
    s, api = store.settings(), client(store)
    g, minimum = game(s, universe), s["min_impressions"]
    found = listed(api, universe, limit=None)[2]
    rows = [r for r in stats.every_ad(api, universe, found) if r[1]]
    if not rows:
        raise AppError("There's nothing to export yet. Launch a thumbnail for this game first.")
    names = {**{c["asset"]: c["thumb"] for c in store.state()["campaigns"]}, **stats.find_names(api)}

    totals, sizes = {}, {}
    for c, asset, *n in rows:
        sizes[c["id"]] = sizes.get(c["id"], 0) + 1
        totals[asset] = [a + b for a, b in zip(totals.get(asset, [0, 0, 0]), n)]
    originals = {a: store.original(a) for a in totals}
    large = store.previews / "large"
    have = set(roblox.save_previews([a for a in totals if not originals[a]], large, "768x432"))

    labels, used, pictures = {}, set(), {}
    for a in totals:
        label = names.get(a) or f"Image {a}"
        if label.lower() in used:
            label = f"{label} ({a})"
        used.add(label.lower())
        source = originals[a] or (large / a if a in have else None)
        path = ""
        if source:
            data = source.read_bytes()
            stem, ext = _safe(label, a), ".png" if data.startswith(b"\x89PNG") else ".jpg"
            path = f"thumbnails/{stem}{ext}"
            if path.lower() in pictures:
                path = f"thumbnails/{stem}_{a}{ext}"
            pictures[path.lower()] = (path, data)
        labels[a] = (label, path, "original" if originals[a] else "preview" if path else "")

    thumbs, camps = [], []
    for a, n in totals.items():
        inside = [sizes[c["id"]] for c, asset, *_ in rows if asset == a]
        thumbs.append({"thumbnail": labels[a][0], "image_file": labels[a][1], "image_quality": labels[a][2],
                       **_numbers(*n, minimum), "campaigns_alone": inside.count(1),
                       "campaigns_shared": len(inside) - inside.count(1), "asset_id": a})
    # Enough data first, then by the low end of the range, so a lucky start doesn't top the list.
    thumbs.sort(key=lambda t: (t["met_min_impressions"] == "yes", float(t["ctr_low_percent"] or -1), t["impressions"]), reverse=True)
    leader = thumbs[0]
    for t in thumbs:
        t["vs_best"] = ("" if leader["met_min_impressions"] == "no" or not t["ctr_high_percent"] else "best" if t is leader else
                        "clearly lower" if float(t["ctr_high_percent"]) < float(leader["ctr_low_percent"]) else "too close to call")
    for c, a, *n in rows:
        budget = c.get("budget") or {}
        camps.append({"campaign": c.get("name") or c["id"],
                      "campaign_status": "running" if is_live(c) else "off" if can_turn_on(c) else "ended",
                      "started_utc": began(c)[:16].replace("T", " "), "budget_ad_credits": f"{usd(budget.get('amountMicros')):g}",
                      "budget_type": {"DAILY": "per day", "LIFETIME": "lifetime"}.get(budget.get("type"), ""),
                      "thumbnails_in_campaign": sizes[c["id"]], "thumbnail": labels[a][0], "image_file": labels[a][1],
                      **_numbers(*n, minimum), "campaign_id": c["id"], "asset_id": a})
    camps.sort(key=lambda r: (r["started_utc"], r["campaign_id"], r["impressions"]), reverse=True)

    missing = sum(not t["image_file"] for t in thumbs)
    notes = f"\nNOTE: {missing} image(s) could not be downloaded from Roblox. Their numbers are still here.\n" if missing else ""
    starts = [r["started_utc"][:10] for r in camps]
    imp, clicks, spend = (sum(n[i] for n in totals.values()) for i in range(3))
    readme = README.format(universe=universe, game=g["name"], when=iso(now())[:16].replace("T", " "), version=__version__, thumbs=len(thumbs),
                           camps=len(sizes), first=min(starts), last=iso(now())[:10], imp=round(imp), clicks=round(clicks),
                           spend=spend, minimum=round(minimum), notes=notes)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", readme.replace("\n", "\r\n").encode("utf-8-sig"))
        z.writestr("thumbnails.csv", _csv(THUMBNAILS, thumbs))
        z.writestr("campaigns.csv", _csv(CAMPAIGNS, camps))
        for path, data in pictures.values():
            z.writestr(path, data)
    title = re.sub(r"[^A-Za-z0-9]+", "", g["name"].title()) or "Thumbnails"
    return buf.getvalue(), {"file": f"{title}_{datetime.now():%Y-%m-%d}.zip", "thumbnails": len(thumbs),
                            "campaigns": len(sizes), "missing": missing}
