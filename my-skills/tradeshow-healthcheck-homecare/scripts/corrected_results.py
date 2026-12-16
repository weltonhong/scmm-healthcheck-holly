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

THE BOOTH SCAN ASKS DATAFORSEO FIRST (Welton 2026-12-16: "the faster booth version with DataForSEO first and ScrapingBee
only on a refused search"). Its one answer carries the map, the ads and the corrected list, in about 9 seconds against 53
(ops/receipts/20261216T080004_booth-supplier-pair-test.txt): page() below, used by google_serp_rank.fetch_booth. The email
cards still buy both, because they rest on the "searched from" town only ScrapingBee prints.

This file is the same, byte for byte, in all five booth tools (each deploys from its own repo): test_corrected_results.py.
"""
import base64
import hashlib
import hmac
import json
import os
import queue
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
# A REFUSED TRY HANGS, A GOOD ONE IS QUICK (2026-12-16, ops/receipts/20261216T113757_booth-stuck-search-variants.txt): on four
# searches that kept failing, 11 of 24 tries answered, nearly all in 3 to 7 seconds, and a refusal took about 16. So a try
# that has not answered in HEDGE_S gets company instead of being waited out; the first answer is used. A refusal is free.
HEDGE_S = 6
HEDGE_N = 2              # more tries each time
IN_FLIGHT = 7            # never more than this at once for one search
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


def _buy(query, lat, lng, bee_key="", deadline=None, refused=None, stop=None):
    """(items, tries, route): everything on the page DataForSEO read. Raises NotCorrected, saying why. refused() is
    called each time a try comes back without an answer; stop() True ends the tries (another supplier answered)."""
    how = route(bee_key)
    if not how:
        raise NotCorrected("no way to buy the corrected list here")
    end = time.monotonic() + (DEADLINE_S if deadline is None else deadline)
    why, tries, dead, flying, back = "no time", 0, 0, 0, queue.Queue()

    def one(left):
        try:
            r = _ask(how, query, lat, lng, bee_key, max(5, min(ONE_TRY_S, left)))
            back.put((r.status_code, r.json() if r.status_code == 200 else None))
        except Exception as e:                                           # noqa: BLE001  judged below
            back.put((e, None))

    start_at, n = time.monotonic(), 1
    while time.monotonic() < end and not (stop and stop()):
        now = time.monotonic()
        if now >= start_at:
            for _ in range(min(n, IN_FLIGHT - flying)):
                tries, flying = tries + 1, flying + 1
                threading.Thread(target=one, args=(end - now,), daemon=True).start()
            start_at, n = now + HEDGE_S, HEDGE_N
        try:
            got, d = back.get(timeout=max(0.01, min(start_at, end) - time.monotonic()))
        except queue.Empty:
            continue
        flying -= 1
        if isinstance(got, Exception):                                   # the kind only: never a header
            why = "request failed (%s)" % type(got).__name__
            dead += isinstance(got, requests.ConnectionError) and not isinstance(got, requests.Timeout)
            if dead >= NO_CONNECTION_TRIES:
                break
            n = 1                                                        # nothing there: no crowd
        elif got != 200:
            why = "HTTP %s" % got
            if 400 <= got < 500:
                raise NotCorrected("%s route: %s" % (how, why))          # a refusal does not change on its own
        elif isinstance(d, dict):
            task = (d.get("tasks") or [{}])[0] or {}
            code = task.get("status_code") or d.get("status_code")
            if code == 20000:
                return ((task.get("result") or [None])[0] or {}).get("items") or [], tries, how
            why = "DataForSEO %s" % code
            if code not in RETRY:
                raise NotCorrected(why)
        if refused:
            refused()
        if not flying:
            start_at, n = min(start_at, time.monotonic() + WAIT_S), 1
    raise NotCorrected("%s, after %d tries" % (why, tries))


def fetch(query, lat, lng, bee_key="", deadline=None):
    """The corrected list: {"organic_results", "repaired", "tries", "route"}. Raises NotCorrected, saying why."""
    items, tries, how = _buy(query, lat, lng, bee_key, deadline)
    found, put_back = to_list(items)
    if found and put_back:
        return {"organic_results": found, "repaired": put_back, "tries": tries, "route": how}
    raise NotCorrected("nothing on the page shows it was corrected" if found else "an empty page one")


_AD_LABEL = re.compile(r"\s{2,}My Ad Center\s*$")


def _ad(i):
    """One ad in the page's own shape. Google hides many ad links behind its own address ("google.com/goto?..."); the
    address it PRINTS on the ad is the advertiser's, so that decides whose ad it is. Neither: no site, whose is unknown."""
    url, site = i.get("url") or "", (i.get("domain") or "").lower()
    if site in ("google.com", "www.google.com"):
        m = re.match(r"\s*(https?://[^\s/\u203a\u00bb>]+)", i.get("breadcrumb") or "", re.I)
        url = m.group(1) if m else ""
        site = re.sub(r"^https?://", "", url, flags=re.I).lower()
    return {"title": i.get("title") or "", "domain": site, "url": url}


def _paid_card(i):
    """A card Google sold: marked is_paid, or its own words start "Sponsored"."""
    return bool(i.get("is_paid")) or (i.get("description") or "").lstrip().lower().startswith("sponsored")


def page(query, lat, lng, bee_key="", deadline=None, refused=None, stop=None):
    """The whole page from DataForSEO, in the shape of ScrapingBee's: the map, the ads and the regular results. repaired 0
    means nothing proves the list, so a miss on it is couldn't check; the map and the ads stand (they are not swapped).
    An empty page one is a failed search, as it always was (Welton 2026-10-20).
    A card Google sold at the top of the map is marked is_paid: it is an ad, not a map position, so it is left out of
    the map and the cards under it keep their real places (recorded 2026-12-16, "home care Salinas CA")."""
    items, tries, how = _buy(query, lat, lng, bee_key, deadline, refused, stop)
    found, put_back = to_list(items)
    if not found:
        raise NotCorrected("an empty page one")
    cards = [{"title": _AD_LABEL.sub("", i.get("title") or "").strip(), "cid": i.get("cid")}
             for i in items if i.get("type") == "local_pack" and not _paid_card(i)]
    return {"organic_results": found, "repaired": put_back, "tries": tries, "corrected_by": how,
            "local_results": cards, "top_ads": [_ad(i) for i in items if i.get("type") == "paid"],
            "page_from": "DataForSEO",
            **({} if put_back else {"not_corrected": "nothing on the page shows it was corrected"})}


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
