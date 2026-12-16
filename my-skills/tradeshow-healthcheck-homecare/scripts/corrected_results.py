"""Google's regular results list, corrected (Welton 2026-12-16: "Yes to moving the booth tools and those two email cards
onto the corrected results").

Since 2026-11-16 Google hands automated searches a page whose regular results are swapped for directory pages. ScrapingBee
sells that page with nothing on it to say so; DataForSEO sells it repaired (resolve_poisoned_results) and marks every
result it put back "from_web". So each search now buys two things at once, from the same point:
  the page from ScrapingBee, exactly as before: the map, the ads and the town line are read from it (they are not swapped)
  the regular results from DataForSEO, repaired: they REPLACE the page's own list, only when the page proves the repair
No corrected list (no route, a failure, no proof): the page keeps its own list and is not marked, so a miss on it is
"couldn't check" (measured.organic_unread), as on 2026-12-16 morning. Never a miss, never a name above them.

THE SUPPLIER LOGIN IS NEVER IN A BOOTH APP (Welton 2026-12-16: "one shared place that all eight apps read, not pasted
separately into each app"). Two routes, in this order:
  direct  DATAFORSEO_USER / DATAFORSEO_PASS are on this machine (the office PC, the server: the Email 6 and Email 2 cards)
  shared  the booth search service (booth-search/app.py), the one place that holds the login for the apps. A request is
          signed with a key made from SCRAPINGBEE_API_KEY, which every app already has; the key itself is never sent.

This file is the same, byte for byte, in all five booth tools (each deploys from its own repo): test_corrected_results.py.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time

import requests

DIRECT_URL = "https://api.dataforseo.com/v3/serp/google/organic/live/advanced"
SHARED_URL = "https://rrm-booth-search.up.railway.app/search"
# 40101 Google failing on their side, 40106 the repair could not finish, 50000 their own error: asked again.
RETRY = {40101, 40106, 50000}
WAIT_S = 3
DEADLINE_S = 50          # about what the ScrapingBee page takes now, so a booth scan is not held up; the Email 6 runner's
                         # own searches try longer (the booth gives one search 120 seconds in all)
ONE_TRY_S = 45
NO_CONNECTION_TRIES = 3  # nothing answering at the address: three tries, so a booth scan is not held up for it


class NotCorrected(RuntimeError):
    """No corrected list came back. Couldn't check, never a miss."""


def sign(key, stamp, body):
    """The signature the shared service checks. The key is never sent: a key made from it signs the time and the body."""
    made = hmac.new(key.encode(), b"booth-search-v1", hashlib.sha256).digest()
    return hmac.new(made, stamp.encode() + b"\n" + body, hashlib.sha256).hexdigest()


def payload(query, lat, lng):
    """The one search this buys, spelled the same on both routes (booth-search/app.py builds it there)."""
    return [{"keyword": query, "location_coordinate": "%s,%s" % (lat, lng), "language_code": "en", "device": "desktop",
             "depth": 10, "resolve_poisoned_results": True}]


def _env(name):
    return (os.environ.get(name) or "").strip()


def route(bee_key=""):
    if _env("CORRECTED_RESULTS").lower() == "off":      # the tests (conftest.py), so a test run never buys a search
        return None
    if _env("DATAFORSEO_USER") and _env("DATAFORSEO_PASS"):
        return "direct"
    return "shared" if (bee_key or _env("SCRAPINGBEE_API_KEY")) else None


def _ask(how, query, lat, lng, bee_key, timeout):
    if how == "direct":
        login = base64.b64encode(("%s:%s" % (_env("DATAFORSEO_USER"), _env("DATAFORSEO_PASS"))).encode()).decode()
        return requests.post(DIRECT_URL, headers={"Authorization": "Basic " + login}, json=payload(query, lat, lng),
                             timeout=timeout)
    body = json.dumps({"query": query, "lat": lat, "lng": lng}).encode()
    stamp = str(int(time.time()))
    return requests.post(_env("BOOTH_SEARCH_URL") or SHARED_URL, data=body, timeout=timeout, headers={
        "Content-Type": "application/json", "X-Booth-Time": stamp,
        "X-Booth-Signature": sign(bee_key or _env("SCRAPINGBEE_API_KEY"), stamp, body)})


# A RESULT THAT PRINTS A COUNT WHERE ITS ADDRESS BELONGS ("4.4K+ followers"). Half of ten recorded pages had one, all
# four funeral home pages among them, and each would have turned a true miss into couldn't check. Google still prints whose
# site it is ("Facebook \u00b7 Wright Funeral Home"), and that decides it only when BOTH signs are there: one of these site
# names first, and a count in place of the address. Anything else stays hidden: couldn't check. (Welton 2026-12-16;
# ops/receipts/20261216T062018_booth-corrected-results-probe.txt.)
SOCIAL = {"facebook": "facebook.com", "instagram": "instagram.com", "reddit": "reddit.com", "linkedin": "linkedin.com",
          "youtube": "youtube.com", "tiktok": "tiktok.com"}
_COUNT = re.compile(r"^\s*[\d.,]+\s*[KMB]?\+?\s+(followers|comments|likes|reactions|views|posts|answers)\b", re.I)


def printed_address(i):
    """The address the result prints, or the social site it names beside a count; else what it printed."""
    shown = i.get("breadcrumb") or ""
    name, dot, _ = (i.get("website_name") or "").replace("\u00a0", " ").partition(" \u00b7 ")
    if dot and _COUNT.match(shown) and name.strip().lower() in SOCIAL:
        return "https://www." + SOCIAL[name.strip().lower()]
    return shown


def to_list(items):
    """(organic results in the booth's own shape, how many the repair put back)."""
    out, put_back = [], 0
    for i in items or []:
        if i.get("type") != "organic":
            continue
        put_back += "from_web" in (i.get("checks") or [])
        # displayed_url: the address Google prints on the result, so measured.result_site reads a wrapped link as before.
        out.append({"position": i.get("rank_group"), "title": i.get("title") or "", "url": i.get("url") or "",
                    "domain": i.get("domain") or "", "displayed_url": printed_address(i),
                    "description": i.get("description") or ""})
    return out, put_back


def fetch(query, lat, lng, bee_key="", deadline=None):
    """The corrected list: {"organic_results", "repaired", "tries", "route"}. Raises NotCorrected, saying why."""
    how = route(bee_key)
    if not how:
        raise NotCorrected("no way to buy the corrected list here")
    end = time.monotonic() + (DEADLINE_S if deadline is None else deadline)
    why, tries, dead = "no time", 0, 0
    while time.monotonic() < end:
        tries += 1
        try:
            r = _ask(how, query, lat, lng, bee_key, max(5, min(ONE_TRY_S, end - time.monotonic())))
            d = r.json() if r.status_code == 200 else None
        except Exception as e:                                           # noqa: BLE001  the kind only: never a header
            d, why = None, "request failed (%s)" % type(e).__name__
            dead += isinstance(e, requests.ConnectionError) and not isinstance(e, requests.Timeout)
            if dead >= NO_CONNECTION_TRIES:
                break
        else:
            if d is None:
                why = "HTTP %s" % r.status_code
                if 400 <= r.status_code < 500:
                    raise NotCorrected("%s route: %s" % (how, why))      # a refusal does not change on its own
        if isinstance(d, dict):
            task = (d.get("tasks") or [{}])[0] or {}
            code = task.get("status_code") or d.get("status_code")
            if code == 20000:
                res = (task.get("result") or [None])[0] or {}
                found, put_back = to_list(res.get("items"))
                if found and put_back:
                    return {"organic_results": found, "repaired": put_back, "tries": tries, "route": how}
                raise NotCorrected("nothing on the page shows it was corrected" if found else "an empty page one")
            why = "DataForSEO %s" % code
            if code not in RETRY:
                raise NotCorrected(why)
        if time.monotonic() + WAIT_S >= end:
            break
        time.sleep(WAIT_S)
    raise NotCorrected("%s, after %d tries" % (why, tries))


def start(query, coords, bee_key=""):
    """Begin buying the corrected list beside the page, so a booth scan does not wait twice. apply() collects it."""
    box = {}

    def go():
        try:
            box["ok"] = fetch(query, coords[0], coords[1], bee_key)
        except Exception as e:                                           # noqa: BLE001  any failure is couldn't check
            box["why"] = str(e)[:160] if isinstance(e, NotCorrected) else type(e).__name__
    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t, box


def apply(doc, job):
    """The page with its regular results replaced by the corrected list, and marked. The list as sold is kept beside it."""
    t, box = job
    t.join(DEADLINE_S + ONE_TRY_S)
    good = box.get("ok")
    if not good:
        return dict(doc, repaired=0, not_corrected=box.get("why") or "no answer in time")
    return dict(doc, organic_results=good["organic_results"], repaired=good["repaired"],
                organic_as_sold=doc.get("organic_results"), corrected_by=good["route"])


def proven(doc):
    """True only for a page whose regular results were replaced by a list the supplier marked as corrected."""
    return bool((doc or {}).get("repaired"))
