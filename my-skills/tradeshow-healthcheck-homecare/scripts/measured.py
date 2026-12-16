"""Nothing on a booth sheet may rest on a measurement that failed (Welton, 2026-10-21).

THE RULE. Every search and lookup has three answers: found, genuinely absent, couldn't check. The
rows on the sheet already printed all three (2026-10-20). The headline, the grades, the summary
sentences and the bullets did not: they read a failed search as a measured negative. On a scan
where every search failed the sheet still printed OVERALL GRADE F, "your funeral home is not on
the first page", "This is an open lane" and "Your foundation is strong". One bug, not fifteen.

So no headline, grade, summary sentence or bullet is built on a search or lookup that failed. If
what it rests on was "couldn't check", it says so or it does not print. Every app asks this module
before it says anything about the prospect, so the rule lives in one place:

  failed(row)              a search or lookup that did not come back (no answer, or an error)
  organic_failed(row)      the organic half of a search cannot be read: the search failed, or
                           nothing tells which result is theirs (no website to compare)
  read(keys, table)        the searches that came back, the only ones a sentence may count
  overall_grade(grades)    the average of the grades that were measured; None when none were
  everything_read(...)     the only case a "nothing wrong" sentence may print
  answer(value, no_text)   Yes / No / Couldn't check, for a check that may not have been read
  on_their_site(url, site) a search result is theirs only when it is on their own website

A NAME IS NOT A MEASUREMENT OF RANK (the pre-call rule, prospect_identity.website, 2026-10-16).
A directory page that names them (Find a Grave, MapQuest, a county page) is somebody else's
result. Their result is one on their own website; with no website to compare, nothing can be
called theirs, and the row reads couldn't check.

Identical copies live in all five booth tools' scripts/ folders;
tradeshow-healthcheck-homecare/scripts/test_booth_nothing_from_a_failure.py fails if they drift
apart, and proves the rule on a scan where every search and lookup fails, in all five tools.
"""
import datetime
import re
import urllib.parse
from xml.sax.saxutils import escape

POINTS = {"A": 4, "B": 3, "C": 2, "D": 1, "F": 0}
LETTERS = {v: k for k, v in POINTS.items()}
NO_GRADE = "N/A"          # what prints where a grade would be, when nothing behind it was measured


def failed(row):
    """The search or lookup behind this row did not come back."""
    return not row or bool(row.get("error"))


def organic_failed(row):
    """The organic results of this search cannot say where they rank."""
    return failed(row) or bool((row or {}).get("organic_error"))


def read(keys, table, organic=False):
    """The keys whose search came back (organic=True: whose organic results can be read)."""
    test = organic_failed if organic else failed
    return [k for k in keys if not test((table or {}).get(k))]


def overall_grade(grades):
    """The average of the measured grades. None when nothing was measured: never an F."""
    real = [g for g in grades if g in POINTS]
    if not real:
        return None
    return LETTERS[round(sum(POINTS[g] for g in real) / len(real))]


def grade_text(grade):
    """A grade as printed: the letter, or N/A."""
    return grade if grade in POINTS else NO_GRADE


def everything_read(results, keys, listing_known, website_needed=True):
    """True only when every search and lookup the sheet rests on came back and could be read.

    The one case a "nothing is wrong" sentence ("Your foundation is strong...") may print: a
    sentence about everything needs everything measured. A map row with no cards, or a card
    that only may be theirs, is not a measurement of the map.
    """
    if not listing_known:
        return False
    pack = (results.get("3pack") or {}).get("results") or {}
    seo = results.get("seo") or {}
    ads = results.get("ads") or {}
    for k in keys:
        p = pack.get(k)
        if failed(p) or not [t for t in (p.get("top_3") or []) if t] or p.get("maybe_rank") \
                or p.get("no_id"):
            return False
        if organic_failed(seo.get(k)) or failed(ads.get(k)):
            return False
        a = ads.get(k) or {}
        if a.get("theirs_unknown") or (a.get("prospect_maybe_ad") and not a.get("prospect_running_ads")):
            return False
    if website_needed and results.get("website_grade") not in POINTS:
        return False
    return bool(keys)


def answer(value, no_text="No"):
    """Yes / the No text / "Couldn't check" (None: the page the check needed could not be read)."""
    if value is None:
        return "Couldn't check"
    return "Yes" if value else no_text


def _site(url_or_host):
    s = (url_or_host or "").strip().lower()
    if not s:
        return ""
    if "://" not in s:
        s = "http://" + s
    try:
        host = urllib.parse.urlparse(s).hostname or ""
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def on_their_site(url_or_host, their_site):
    """A search result or ad is theirs when it is on their own website (or a subdomain of it)."""
    a, p = _site(url_or_host), _site(their_site)
    return bool(a and p) and (a == p or a.endswith("." + p))


# ----------------------------------------------------------------- the date on the sheet --
# "Scanned <date>" is a claim too (Welton, 2026-10-21): the app's server runs on UTC, so a scan after
# 5 pm Pacific printed tomorrow's date. The date is the rep's own day, from the rep's browser (the app
# passes it as results["browser_tz"]). Without it, the day where the prospect is, from their state,
# with the time zone named beside it. The server's UTC day is never used.
STATE_ZONES = {
    "CT": "America/New_York", "DE": "America/New_York", "DC": "America/New_York", "FL": "America/New_York",
    "GA": "America/New_York", "IN": "America/Indiana/Indianapolis", "KY": "America/New_York",
    "ME": "America/New_York", "MD": "America/New_York", "MA": "America/New_York", "MI": "America/Detroit",
    "NH": "America/New_York", "NJ": "America/New_York", "NY": "America/New_York", "NC": "America/New_York",
    "OH": "America/New_York", "PA": "America/New_York", "RI": "America/New_York", "SC": "America/New_York",
    "VT": "America/New_York", "VA": "America/New_York", "WV": "America/New_York",
    "AL": "America/Chicago", "AR": "America/Chicago", "IL": "America/Chicago", "IA": "America/Chicago",
    "KS": "America/Chicago", "LA": "America/Chicago", "MN": "America/Chicago", "MS": "America/Chicago",
    "MO": "America/Chicago", "NE": "America/Chicago", "ND": "America/Chicago", "OK": "America/Chicago",
    "SD": "America/Chicago", "TN": "America/Chicago", "TX": "America/Chicago", "WI": "America/Chicago",
    "CO": "America/Denver", "ID": "America/Boise", "MT": "America/Denver", "NM": "America/Denver",
    "UT": "America/Denver", "WY": "America/Denver", "AZ": "America/Phoenix",
    "CA": "America/Los_Angeles", "NV": "America/Los_Angeles", "OR": "America/Los_Angeles",
    "WA": "America/Los_Angeles", "AK": "America/Anchorage", "HI": "Pacific/Honolulu",
}
ZONE_NAMES = {
    "America/New_York": "Eastern Time", "America/Indiana/Indianapolis": "Eastern Time",
    "America/Detroit": "Eastern Time", "America/Chicago": "Central Time", "America/Denver": "Mountain Time",
    "America/Boise": "Mountain Time", "America/Phoenix": "Arizona Time", "America/Los_Angeles": "Pacific Time",
    "America/Anchorage": "Alaska Time", "Pacific/Honolulu": "Hawaii Time",
}


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def sheet_day(results):
    """(date, zone name or "") for "Scanned <date>"; (None, "") when neither the rep's browser nor the
    prospect's state gives a time zone. A state that spans two zones uses the zone most of it keeps,
    and the sheet names that zone."""
    from zoneinfo import ZoneInfo
    now = _now()
    tz = (results or {}).get("browser_tz")
    if tz:
        try:
            return now.astimezone(ZoneInfo(tz)).date(), ""
        except Exception:
            pass
    zone = STATE_ZONES.get(((results or {}).get("state") or "").strip().upper())
    if zone:
        return now.astimezone(ZoneInfo(zone)).date(), ZONE_NAMES[zone]
    return None, ""


def sheet_date_text(results):
    """'October 21, 2026', 'October 21, 2026 (Pacific Time)', or '' when no time zone is known."""
    day, zone = sheet_day(results)
    if day is None:
        return ""
    text = day.strftime("%B %d, %Y")
    return "%s (%s)" % (text, zone) if zone else text


# ------------------------------------------- W8: a page on a company-wide website ------------
# Welton, 2026-10-21: a prospect whose Google listing points at a page on a company-wide site
# (Dignity Memorial, a franchise brand, a family firm's chapel pages) was credited with everything on
# that domain: Dignity Memorial's corporate ad printed as "Frank E. Campbell: Their ad was seen", and
# any other location's page counted as their rank. The pre-call rule of 10-16: a shared site is
# "could not confirm", never yes or no. And "a business genuinely running its own ads on its own page
# should still be credited": a result or ad on their own page (or under it) is theirs.
# Which hosts are company-wide is measured, not guessed: shared_hosts.py (built from 28,260 real
# listing websites by ops/build_shared_hosts.py). Any other host keeps the whole-domain rule.
THEM, CANT_TELL, NOT_THEM = "them", "cant_tell", "not_them"


def _url_path(u):
    s = (u or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "http://" + s
    try:
        return urllib.parse.urlparse(s).path.rstrip("/").lower()
    except ValueError:
        return ""


def company_wide(their_site):
    """Their website is a page on a host that several businesses' listings share."""
    from shared_hosts import SHARED_HOSTS
    h = _site(their_site)
    return bool(_url_path(their_site)) and (h in SHARED_HOSTS or any(h.endswith("." + s) for s in SHARED_HOSTS))


def page_verdict(url_or_host, their_site):
    """THEM, CANT_TELL or NOT_THEM for one search result or ad, by its address."""
    if not on_their_site(url_or_host, their_site):
        return NOT_THEM
    if not company_wide(their_site):
        return THEM
    mine, other = _url_path(their_site), _url_path(url_or_host)
    if other == mine or other.startswith(mine + "/"):
        return THEM
    return CANT_TELL


def organic_text(row):
    """What an organic row says when it cannot give a rank."""
    maybe = (row or {}).get("organic_maybe")
    if maybe and not failed(row) and row.get("organic_error") == OTHER_SITE:
        return "Couldn't confirm: #%s may be their own website (not the address on their Google listing)" % maybe
    if maybe and not failed(row) and row.get("organic_error") == FORWARDED:
        return "Couldn't confirm: #%s is the website their Google listing forwards to" % maybe
    if maybe and not failed(row):
        return "Couldn't confirm: #%s is a page on their company's website" % maybe
    return "Couldn't check this search"


# SWAPPED RESULTS (Welton 2026-12-16: "never say someone is absent from a page we could not confirm"). Since 2026-11-16
# Google hands automated searches a page whose regular results are swapped for directory pages, and the prospect's own
# website is missing from it: they were on 27 of 50 test searches as ScrapingBee sold the page and on 41 of 50 repaired
# (ops/receipts/20261216T020000_precall-organic-three-way-test.txt). Nothing in ScrapingBee's answer says which page it
# is, so their absence from it is couldn't check. Being on it is real: "page one" stands. Who stands above them is not
# named. The map is not swapped. list_confirmed is True only for a source that proves its list; ScrapingBee never does.
LIST_NOT_CONFIRMED = "they are not on the page we were given, and nothing shows that page is Google's real one"


# A PAGE-ONE SITE WITH THEIR NAME IN ITS ADDRESS THAT IS NOT THE ONE ON THEIR GOOGLE LISTING may still be theirs (Welton
# 2026-12-16, the standing rule: their name without their own address is can't tell, never missing). The case: Caterer Family
# Funerals, Flushing MI: the listing still names the old owner's website, rossellfh.com, and catererfamily.com was #1 and #3.
# Not their name: trade words, the words of the search and town (`place`), a state, and the place a franchise adds after
# "of" or a dash ("Interim HealthCare of Cincinnati" is not cincinnatihomecareinc.com).
_STATE_WORDS = set("""alabama alaska arizona arkansas california carolina colorado connecticut dakota delaware florida
georgia hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota
mississippi missouri montana nebraska nevada hampshire jersey mexico york ohio oklahoma oregon pennsylvania rhode island
tennessee texas utah vermont virginia washington wisconsin wyoming""".split())
OTHER_SITE = "a page-one website has their name in its address but is not the website on their Google listing; may be theirs"


def other_site(results, business, their_site, place=""):
    """The position of the first page-one result on another website whose address has a word of their name, or None."""
    import pack_identity
    skip = _STATE_WORDS | set(re.findall(r"[a-z0-9]+", (place or "").lower()))
    name = re.split(r"\s+of\s+|\s+[-\u2013|]\s+", business or "", maxsplit=1)[0]
    words = [w for w in pack_identity._agree_tokens(name) if len(w) >= 4 and w not in skip
             and pack_identity._is_distinctive(w, tokens=pack_identity.PRECALL_MATCH_TOKENS)]
    for r in results or []:
        host = _site(r.get("domain") or r.get("url") or "")
        if not r.get("hidden") and any(w in re.sub(r"[^a-z0-9]", "", host.lower()) for w in words) \
                and not on_their_site(host, their_site):
            return r.get("position")
    return None


# WHERE THEIR LISTING'S WEBSITE REALLY LEADS (Welton 2026-12-16: "he wants the booth at 21 of 21"). other_site looks for a word
# of their name in the address. Five of the 21 had none to find: the new address is initials (cfhprospect.com, thescfh.com,
# sfhkc.com) or only the town and trade words (northportfuneralservice.net, communityfuneralhomebeulaville.com). All five
# listings simply FORWARD there. So before a miss prints, their listing's website is opened once and followed. A website
# that does not answer at all leads nowhere we can see, so a miss beside it is couldn't check.
FORWARDED = "a page-one website is the one their Google listing forwards to"
NO_ANSWER = "the website on their Google listing did not answer, so whether another page-one website is theirs is unknown"
_META_GO = re.compile(r"<meta[^>]+http-equiv=[\"']?refresh[^>]+url=\s*[\"']?([^\"'>\s]+)", re.I)


def leads_to(website, get=None, timeout=10):
    """The address their listing's website ends at (the same address when it forwards nowhere), or None when nothing
    answered. BOOTH_FOLLOW_SITES=off (the tests) opens nothing."""
    import os
    import requests
    if get is None:
        if (os.environ.get("BOOTH_FOLLOW_SITES") or "").lower() == "off":
            return website
        get = requests.get
    host = _site(website)
    first = website if "://" in website else "https://" + website
    for url in (first, "http://" + host if first.startswith("https") else "https://" + host):
        try:
            for _ in range(3):
                r = get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"})
                go = _META_GO.search((r.text or "")[:20000])
                if not go or _site(r.url) != host:
                    break
                url = urllib.parse.urljoin(r.url, go.group(1))
                if _site(url) == host:
                    break
            return r.url
        except requests.RequestException:
            continue
    return None


def follow_miss(row, results, their_site, leads):
    """A miss that counts, checked against where their listing's website leads. leads() is asked only when it matters.
    Changes the row's organic_error / organic_maybe in place and returns it."""
    if not their_site or failed(row) or row.get("rank") or row.get("organic_error") or row.get("organic_maybe"):
        return row
    end = leads()
    if end is None:
        row["organic_error"] = NO_ANSWER
    elif _site(end) != _site(their_site):
        from shared_hosts import SHARED_HOSTS
        h = _site(end)
        shared = h in SHARED_HOSTS or any(h.endswith("." + x) for x in SHARED_HOSTS)
        for r in results or []:
            if r.get("hidden") or not on_their_site(r.get("domain") or r.get("url"), end):
                continue
            # On a site many businesses share (Facebook, a chain's) only their own page is theirs; another page on it
            # is couldn't check, with no position.
            theirs = not shared or (_url_path(end) and page_verdict(r.get("url"), end) == THEM)
            row.update(organic_error=FORWARDED, organic_maybe=r.get("position") if theirs else None)
            if theirs:
                break
    return row


def organic_unread(rank, results, their_site, list_confirmed=False, business="", place=""):
    """{"organic_error", "organic_maybe"} for one search's organic results."""
    out = _organic_unread(rank, results, their_site)
    if not rank and not out["organic_error"]:
        maybe = other_site(results, business, their_site, place)
        if maybe:
            return {"organic_error": OTHER_SITE, "organic_maybe": maybe}
    if not rank and not list_confirmed and not out["organic_error"]:
        out["organic_error"] = LIST_NOT_CONFIRMED
    return out


def _organic_unread(rank, results, their_site):
    if not _site(their_site):
        return {"organic_error": "no website for the business to compare results with", "organic_maybe": None}
    if rank:
        return {"organic_error": None, "organic_maybe": None}
    hidden = [r.get("position") for r in results or [] if r.get("hidden")]
    if hidden:
        return {"organic_error": "a page-one result hid its web address, so whether they are on page one is unknown",
                "organic_maybe": None}
    if company_wide(their_site):
        # A shared franchise website: only the page's phone says whose page it is (franchise_rank below). Any page of
        # their site on page one that the phone did not confirm may be theirs: never "not on page one".
        maybe = next((r.get("position") for r in results or []
                      if on_their_site(r.get("domain") or r.get("url"), their_site) and r.get("identity") != THEM),
                     None)
        return {"organic_error": ("a page on their company's website ranks; its phone did not confirm it is theirs"
                                  if maybe else None), "organic_maybe": maybe}
    maybe = next((r.get("position") for r in results or []
                  if page_verdict(r.get("url") or r.get("domain"), their_site) == CANT_TELL), None)
    return {"organic_error": ("a page on their company's website ranks; could not confirm it is theirs"
                              if maybe else None), "organic_maybe": maybe}


# ------------------------------------ a shared franchise website: the page's phone decides (Welton 2026-11-04) --
# On a franchise's company-wide website (shared_hosts.py) the web address cannot say whose page ranks: on 8/19 path
# matching hid real rankings (one franchisee owns several paths, one page lives at several aliases). On 11-04 the
# booth read Assisting Hands - Boston Northwest's own page, #8 for "home care Lexington MA", as "not on page one":
# it judged the result by its host alone, found no path, and nothing then said "couldn't tell". Now the first result
# on their shared site is opened once and the phone numbers on it are compared with the phone on their own Google
# listing, and its street with the street on the listing:
#   their listing's phone, or their listing's street (house number, then the street's first word), is on the page,
#   and the page is not a list of many offices                                            theirs, at that position
#   anything else: other phones, no phone, the page could not be read, no listing         couldn't tell, row left off
# The street is the Quick Intel standard of 2026-10-22: Assisting Hands - Boston Northwest's own page shows other
# phone numbers than its Google listing ((781) 739-0313 on the listing; 781-315-6700 and 781-514-6172 on the page)
# and its listing's street, "450 Bedford Street, STE 2200, Lexington", in the page's own business details.
# The first result on their site decides: a page above theirs that the phone cannot place may be theirs too (the
# Quick Intel rule of 2026-10-22, serp_helpers.shared_site_rank). The web address is never evidence either way.
_LOOSE_PHONE = re.compile(r"(?<!\d)\(?(\d{3})\)?[\s.\-]*(\d{3})[\s.\-]*(\d{4})(?!\d)")
_SHOWN_PHONE = re.compile(r"(?<!\d)(?:\(([2-9]\d{2})\)\s*|([2-9]\d{2})[\s.\-])([2-9]\d{2})[\s.\-](\d{4})(?!\d)")
_TEL = re.compile(r'tel:\s*([+0-9().\-\s%]+)', re.I)
MANY_OFFICES = 5          # a page showing more than this many phone numbers is a list of offices, not one office's page


def phone10(v):
    d = re.sub(r"\D", "", v or "")
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return d if len(d) == 10 else ""


_DIRECTION = r"(?:[nsew]\.?\s+|north\s+|south\s+|east\s+|west\s+)?"


def street_key(street):
    """'450 Bedford St Ste 2200, Lexington, MA' -> ('450', 'bedford'): the house number and the street's first word."""
    m = re.match(r"\s*(\d+[a-z]?)\s+" + _DIRECTION + r"([a-z0-9]+)", (street or "").lower())
    return m.groups() if m else None


def page_identity(html, phones, street=""):
    """THEM when the page shows one of their phones or their street and is not a list of many offices; CANT_TELL
    otherwise."""
    mine = {phone10(p) for p in phones or ()} - {""}
    k = street_key(street)
    if not html or not (mine or k):
        return CANT_TELL
    text = re.sub(r"<[^>]+>", " ", html)
    tel = {phone10(urllib.parse.unquote(t)) for t in _TEL.findall(html)} - {""}
    by_phone = bool(mine & ({"".join(m.groups()) for m in _LOOSE_PHONE.finditer(text)} | tel))
    by_street = bool(k) and bool(re.search(r"(?<![\w-])%s\s+%s%s\b" % (re.escape(k[0]), _DIRECTION, re.escape(k[1])),
                                           text.lower()))
    if not (by_phone or by_street):
        return CANT_TELL
    shown = {"".join(g for g in m.groups() if g) for m in _SHOWN_PHONE.finditer(text)} | tel
    return CANT_TELL if len(shown) > MANY_OFFICES else THEM


def fetch_page(url, timeout=20):
    """The page's HTML, or None when it could not be read (an error, a block page, a stub). A plain GET, no cost."""
    import requests
    try:
        r = requests.get(url, timeout=timeout, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/124.0 Safari/537.36"})
    except Exception:                                            # noqa: BLE001  unread is couldn't tell
        return None
    h = r.text or ""
    low = h[:5000].lower()
    if r.status_code != 200 or len(h) < 2000 or "<title>attention required! | cloudflare" in low \
            or "<title>just a moment" in low:
        return None
    return h


def page_url(r):
    """The address to open for one result: its link, or the address inside Google's redirect."""
    url = r.get("url") or ""
    if "/goto?" in url or url.startswith("/url?"):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        url = (q.get("url") or q.get("q") or [""])[0]
    return url if url.startswith("http") else ""


def franchise_rank(results, their_site, phones, fetch=None, cache=None, street=""):
    """The rank on a shared franchise website, by the phone or street on the page. Marks the first page-one result on their
    site with r["identity"] (THEM or CANT_TELL) and returns its position when it is theirs, else None. None for a
    site that is not company-wide (the whole-domain rule decides there)."""
    if not company_wide(their_site):
        return None
    fetch = fetch or fetch_page
    cache = {} if cache is None else cache
    for r in sorted((r for r in results or [] if r.get("position")), key=lambda r: r["position"]):
        if r.get("hidden") or not on_their_site(r.get("domain") or r.get("url"), their_site):
            continue
        url = page_url(r)
        if url not in cache:
            cache[url] = page_identity(fetch(url) if url else None, phones, street)
        r["identity"] = cache[url]
        return r["position"] if r["identity"] == THEM else None
    return None


# ------------------------------------------------ the prospect's own listing among competitors --
# Welton 2026-10-21: the self-filter dropped real rivals ("Guardian Angels Home Health" for "Angels Home
# Health", Smithfield for Smith), and a dropped rival can turn into telling an owner they lead their market.
# A competitor is the prospect's own listing only when it IS that listing: the same Google place id, or the
# same street address. With no listing to compare, only an identical name.


def _norm(s):
    return " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))


def same_listing(candidate, target, business=""):
    """True when a competitor from the lookup is the prospect's own listing."""
    import map_identity
    c, t = candidate or {}, target or {}
    cc, tc = map_identity.cid_of(c.get("maps_url")), map_identity.cid_of(t.get("maps_url"))
    if cc and tc:
        return cc == tc
    ca, ta = _norm(c.get("address")), _norm(t.get("address"))
    if ca and ta:
        return ca == ta
    return bool(_norm(c.get("name"))) and _norm(c.get("name")) in (_norm(business), _norm(t.get("name")))


# ------------------------------------------- when the searches ran (Welton 2026-10-22) ------
# Organic rank moved five places in forty minutes on our own re-run (Haven, "medicare home health Ozark MO": Rank 1,
# then 6), so a rank is what Google showed at one moment, not where a business stands. The sheet says that moment
# once: "All searches run at 9:42 am on 22 October. Google reshuffles these results through the day." The time is
# the searches' own start (results["searched_at"], UTC), shown in the same zone as the sheet's date (sheet_day).


def _search_moment(results):
    """(local datetime, zone name or "") of when the searches started; (None, "") when unknown."""
    from zoneinfo import ZoneInfo
    at = (results or {}).get("searched_at")
    try:
        t = datetime.datetime.fromisoformat(at) if at else None
    except ValueError:
        t = None
    if t is None or t.tzinfo is None:
        return None, ""
    # The zone is always named (Welton 2026-10-24): Engram's sheet said "7:07 am" in the rep's Pacific time and a
    # Virginia owner reads that as Eastern, three hours off. The rep's zone when it has a name we know, else the
    # prospect's state's zone (its name), else the zone's own short name; never a time with no zone.
    tz = (results or {}).get("browser_tz")
    if tz in ZONE_NAMES:
        return t.astimezone(ZoneInfo(tz)), ZONE_NAMES[tz]
    zone = STATE_ZONES.get(((results or {}).get("state") or "").strip().upper())
    if zone:
        return t.astimezone(ZoneInfo(zone)), ZONE_NAMES[zone]
    if tz:
        try:
            local = t.astimezone(ZoneInfo(tz))
            if local.strftime("%Z"):
                return local, local.strftime("%Z")
        except Exception:
            pass
    return None, ""


def searched_line(results):
    """'All searches run at 9:42 am on 22 October. Google reshuffles these results through the day.'"""
    t, zone = _search_moment(results)
    if t is None:
        return "Each search was run once. Google reshuffles these results through the day."
    clock = t.strftime("%I:%M %p").lstrip("0").lower()
    return "All searches run at %s%s on %d %s. Google reshuffles these results through the day." % (
        clock, (" " + zone) if zone else "", t.day, t.strftime("%B"))


def searched_when(results):
    """'this morning', 'this afternoon', 'this evening', or 'today' when the time is unknown."""
    t, _ = _search_moment(results)
    if t is None:
        return "today"
    return "this morning" if t.hour < 12 else "this afternoon" if t.hour < 17 else "this evening"


# The search-results row is not graded (Welton 2026-10-22). A bare "N/A" beside rows that were read looked like
# nothing was measured; Welton's words for it, 2026-10-24. Only where at least one row was read: with none read,
# N/A is the honest answer and stays.
SEO_NOT_GRADED = "Not graded: your position changes depending on where someone searches from."


def seo_not_graded(results, grade=None):
    """True when the search-results row has no grade AND at least one of its searches was read."""
    rows = ((results or {}).get("seo") or {}).values()
    return not grade and any(isinstance(r, dict) and not organic_failed(r) for r in rows)


def reviews_word(n):
    """'review' for exactly one, else 'reviews' (Welton 2026-10-24: Valley View's sheet said "1 reviews").
    n may be an int, a digit string, None or '-'; only a count of one is singular."""
    return "review" if str(n).strip() == "1" else "reviews"


def organic_row_text(d):
    """One organic row as printed: '#7' or 'not on page one', then who ranked above them (listing-backed)."""
    above = [n for n in (d.get("above") or []) if n]
    tail = " (ranked above you: %s)" % ", ".join(above) if above else ""
    return ("#%d" % d["rank"] if d.get("rank") else "not on page one") + tail


def speed_text(web):
    """Google's mobile speed score as printed: the range across the scan's runs ("30 to 57"), or one number when they
    agree (Welton 2026-10-22: one run swings about 25 points, so one number is a thing the owner can disprove).
    A sheet scanned before the runs were kept carries one score; it prints as that score. None: not measured."""
    low, high = web.get("pagespeed_low"), web.get("pagespeed_high")
    if low is not None and high is not None:
        return str(high) if low == high else "%d to %d" % (low, high)
    s = web.get("pagespeed_score")
    return None if s is None else str(s)


# ------------------------------------------------ two points: their office and the town's center --
# Welton 2026-10-22: the map is local. Measured on 33 searches, the same search from the prospect's own address and from
# the town's center put them in a different map spot on 14 (receipt ops/receipts/20261022T111500_map-gap-measured.txt),
# and the owner checks from his own desk. Every map and organic line names where it searched from; no map claim
# without a stated point. Organic says page one or not, never a number (a rank moved up to seven places between points).

NO_DOOR = "no confirmed address"     # the door row's error when the listing (and so its address) is not confirmed
OFFICE = "your office"


def door_point(target):
    """(lat, lng) of the prospect's own listing, or None. Only a confirmed listing has an address to search from."""
    loc = (target or {}).get("location") or {}
    la, lo = loc.get("latitude"), loc.get("longitude")
    return (la, lo) if la is not None and lo is not None else None


def center(town):
    return "the center of %s" % town


def no_door(row):
    return row is None or (row or {}).get("error") == NO_DOOR


def map_point(row):
    """("in" | "out" | "unconfirmed" | "nopack" | "unchecked", rank, top 3) for one point's map row."""
    row = row or {}
    if row.get("error"):
        return "unchecked", None, []
    top = [t for t in (row.get("top_3") or []) if t][:3]
    if row.get("in_3_pack"):
        return "in", row.get("rank"), top
    if row.get("maybe_rank") or row.get("no_id"):
        return "unconfirmed", row.get("maybe_rank"), top
    if not top:
        return "nopack", None, []
    return "out", None, top


def _map_phrase(row, where):
    st, rank, _ = map_point(row)
    if st == "in":
        return "#%s searched from %s" % (rank, where)
    if st == "out":
        return "not in the top 3 searched from %s" % where
    if st == "unconfirmed":
        return ("couldn't confirm which card is yours (#%s may be you), searched from %s" % (rank, where) if rank
                else "couldn't confirm which card is yours, searched from %s" % where)
    if st == "nopack":
        return ("Google showed no map, searched from %s" % where if (row or {}).get("confirmed_empty")
                else "map results unconfirmed, searched from %s" % where)
    return "couldn't check, searched from %s" % where


def map_line(town_row, door_row, town):
    """One map line naming both points (wording approved by Welton 2026-10-22)."""
    c = center(town)
    t_st, t_rank, t_top = map_point(town_row)
    there = " (top 3 there: %s)" % ", ".join(t_top) if t_top and t_st != "in" else ""
    if t_st == "unchecked" and (no_door(door_row) or map_point(door_row)[0] == "unchecked"):
        return "couldn't check, searched from %s" % c + ("" if no_door(door_row) else " or from your office")
    if no_door(door_row):
        return _map_phrase(town_row, c) + there      # the office: office_note, once under the lines
    d_st, d_rank, _ = map_point(door_row)
    if d_st == "in" and t_st == "in":
        return "#%s searched from your office, #%s searched from %s" % (d_rank, t_rank, c)
    if d_st == "in" and t_st == "out":
        return "#%s searched from your office; not in the top 3 searched from %s%s" % (d_rank, c, there)
    if d_st == "out" and t_st == "in":
        return "#%s searched from %s; not in the top 3 searched from your office" % (t_rank, c)
    if d_st == "out" and t_st == "out":
        return "not in the top 3, searched from your office or from %s (top 3 from the center: %s)" % (
            c, ", ".join(t_top))
    return "%s; %s%s" % (_map_phrase(door_row, OFFICE), _map_phrase(town_row, c), there)


def page_one(row):
    """True / False when the organic results were read, None when they could not say."""
    if organic_failed(row) or (row or {}).get("organic_maybe"):
        return None
    r = (row or {}).get("rank")
    return bool(r) and r <= 10


def organic_line(town_row, door_row, town):
    """One organic line: page one or not, from both points, never a number (Welton 2026-10-22)."""
    c = center(town)
    say = lambda v: "page one" if v else "not on page one"
    t = page_one(town_row)
    above = [n for n in ((town_row or {}).get("above") or []) if n] if t is not None else []
    tail = " (ranked above you from the center: %s)" % ", ".join(above) if above else ""
    if t is None and (no_door(door_row) or page_one(door_row) is None):
        # Said once: neither point can give an answer.
        why = organic_text(town_row)
        return "%s, searched from %s%s" % ("Couldn't check" if why == "Couldn't check this search" else why, c,
                                           "" if no_door(door_row) else " or from your office")
    if no_door(door_row):
        head = ("%s, searched from %s" % (say(t), c)) if t is not None else "%s, searched from %s" % (organic_text(town_row), c)
        return head + tail                           # the office: office_note, once under the lines
    d = page_one(door_row)
    if t is None and d is None:
        return "%s, searched from your office and from %s" % (organic_text(town_row), c)
    if t is None:
        return "%s searched from your office; %s, searched from %s" % (say(d), organic_text(town_row), c)
    if d is None:
        return "%s searched from %s%s; couldn't check from your office" % (say(t), c, tail)
    if t == d:
        return ("page one, searched from your office and from %s%s" % (c, tail) if t
                else "not on page one, searched from your office or from %s%s" % (c, tail))
    return "%s from your office, %s from %s%s" % (say(d), say(t), c, tail)


def town_of(key):
    """The town a search row was measured in: 'funeral home / Depew' -> 'Depew'; a town-keyed row is the town."""
    return (key or "").split("/")[-1].strip()


def _names(names):
    names = ["<b>%s</b>" % escape(n) for n in names]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def map_bullet(items, who="Families"):
    """(score, text) for the map bullet, or None. items: (key, town row, office row, typed search) in sheet order.

    Wording approved by Welton 2026-10-22, with his change: say who Google shows, never what a family then does
    ("get those calls" was a claim nothing measured). Every sentence names the point it searched from.
    """
    picked, gaps = None, 0
    for key, town_row, door_row, typed in items:
        t_st, t_rank, t_top = map_point(town_row)
        d_st, d_rank, d_top = (None, None, []) if no_door(door_row) else map_point(door_row)
        q = "&quot;%s&quot;" % escape(typed)
        c = center(escape(town_of(key)))
        text = None
        # The point searched is named, never widened (Welton 2026-10-22, the footer check): the office line is the
        # listing's own pin, and half a mile away (OMNIACARE, Henderson) the map was different, so "from your own
        # neighborhood" was not true. `who` is kept for callers and no longer printed.
        if t_st == "out" and d_st == "in":
            text = ("Searched from your office, Google shows you at #%s for %s. Searched from %s, you're not in the top "
                    "3 on the map: Google shows %s instead." % (d_rank, q, c, _names(t_top)))
        elif t_st == "out" and d_st == "out":
            text = ("Searched from your office or from %s, you're not in the top 3 on the map for %s. From %s, Google "
                    "shows %s instead." % (c, q, c, _names(t_top)))
        elif t_st == "out":
            text = ("Searched from %s, you're not in the top 3 on the map for %s. Google shows %s instead."
                    % (c, q, _names(t_top)))
        elif t_st == "in" and d_st == "out" and d_top:
            text = ("Searched from %s, Google shows you at #%s for %s. Searched from your office, you're not in the "
                    "top 3: Google shows %s instead." % (c, t_rank, q, _names(d_top)))
        if text:
            gaps += 1
            picked = picked or text
    return (100 + gaps * 8, picked) if picked else None



def office_note(rows):
    """One line under a section when the office could not be searched (no confirmed address): said once, not per line."""
    return "From your office: couldn't check (no confirmed address)" if any(no_door(r) for r in rows) else None


# --------------------------------- a listing Google marks closed (Welton 2026-10-28, booth item 8) --
# Google's own businessStatus comes back on every Places lookup (google_intel.places_search keeps it as "status").
# When the prospect's confirmed listing is marked closed, the sheet says what Google shows, in Google's words, and does
# not grade that listing's reviews or map position; with those two out, no overall letter either (standing ruling 18).
# It says what Google shows, never what it means: for a cemetery a closed listing means the office or operator changed,
# never that the grounds closed (standing ruling 20). A rival Google marks closed is never named as one (open_rivals).
# Wording approved by Welton 2026-10-28, "temporarily closed" the same way with the word changed.

CLOSED_WORDS = {"CLOSED_PERMANENTLY": "permanently closed", "CLOSED_TEMPORARILY": "temporarily closed"}


def closed_word(place):
    """"permanently closed" / "temporarily closed" when Google's businessStatus says so; None otherwise (open, or not read)."""
    p = place or {}
    if not isinstance(p, dict) or p.get("error"):
        return None
    return CLOSED_WORDS.get(p.get("status") or "")


def listing_closed(results):
    """The closed word for the prospect's own listing in a scan's results, or None."""
    return closed_word(((results or {}).get("google_intel") or {}).get("target"))


# NO RIVAL IS SAID, NOT LEFT BLANK (Welton 2026-10-30: "make the sheet say plainly that no rival could be identified
# rather than printing nothing or guessing"). The lookup failing is a different fact and keeps its own words.
NO_RIVAL = "No rival could be identified nearby"
COULDNT_CHECK_RIVALS = "Couldn't check competitors"


def no_rival_line(intel):
    """What the sheet says where a rival would be named, when none is: the lookup failed, or none could be identified."""
    intel = intel or {}
    return COULDNT_CHECK_RIVALS if intel.get("error") or intel.get("competitors_error") else NO_RIVAL


def open_rivals(places):
    """The rivals Google does not mark closed: a closed listing is never named as a rival."""
    return [p for p in (places or []) if not closed_word(p)]


def closed_not_graded(word):
    """The note beside a blank grade (reviews, map)."""
    return "Not graded: Google shows this listing as %s." % word


def closed_overall(word):
    """Where the overall letter would be."""
    return "Not graded: Google shows your listing as %s." % word


def closed_confirm(word):
    """The rep's line at "Is this your address?"."""
    return "Google shows this listing as %s." % word


def _stars(rating):
    try:
        return "%.1f" % float(rating)
    except (TypeError, ValueError):
        return "-"


def closed_reviews_detail(target, word):
    """The sheet's reviews line: what Google shows, and what that listing shows, ungraded."""
    t = target or {}
    street = (t.get("address") or "").split(",")[0].strip()
    n = t.get("review_count") or 0
    return "Google shows your listing%s as %s. That listing shows %s %s, %s stars." % (
        " at %s" % street if street else "", word, n, reviews_word(n), _stars(t.get("rating")))


def closed_log_reviews(target, word):
    """The rep's live log, GOOGLE REVIEWS."""
    t = target or {}
    n = t.get("review_count") or 0
    return "%s %s, %s stars. %s Not graded." % (n, reviews_word(n), _stars(t.get("rating")), closed_confirm(word))


def closed_log_map_grade(word):
    """The rep's live log, the map section's grade line."""
    return "Grade: not graded (Google shows their listing as %s)" % word


def closed_map_line(town_row, door_row, town, word):
    """One map line for a closed listing: who Google showed, from each point searched (every map line names its point,
    Welton 2026-10-22), and no position for their listing."""
    parts = []
    for row, where in ((None if no_door(door_row) else door_row, OFFICE), (town_row, center(town))):
        if row is not None:
            top = map_point(row)[2]
            parts.append("top 3 searched from %s: %s" % (where, ", ".join(top)) if top else _map_phrase(row, where))
    head = "; ".join(parts)
    return "%s. Your listing: Google shows it as %s." % (head[:1].upper() + head[1:], word)

# ---------------------------------------------------------------- the double-read --
# Every search runs twice, from the town's center and from the office alike (office searches added by Welton
# 2026-10-28: "a single read can be wrong wherever it's searched from"); agreement prints. If the two reads disagree, one tiebreak read runs
# and the row prints only when two of the three agree; otherwise it is couldn't check, so "not on page one" never
# prints from a split result (Welton 2026-10-28). Why: the coordinate search sometimes comes back as a page that
# was not searched from the town (Valley View, Manhattan KS, 2026-10-28: 1 of 4 reads, plus the 11:50 run), and
# Google's answer says "Manhattan, KS" either way (receipt 20261028T233500).
SPLIT_READS = "couldn't check: %d reads of this search from the town's center did not agree"
SPLIT_READS_OFFICE = "couldn't check: %d reads of this search from your office did not agree"


def read_answer(row):
    """What the sheet prints from one read of a search, or None when the read failed. Ads are left out: they
    rotate between reads of the same page."""
    if failed(row):
        return None
    lp = row.get("local_pack") or {}
    return (row.get("rank"), bool(row.get("organic_error")), row.get("organic_maybe"),
            tuple(row.get("top_3") or ()), tuple(row.get("above") or ()),
            lp.get("rank"), lp.get("maybe_rank"), bool(lp.get("no_id")), bool(lp.get("confirmed_empty")),
            tuple((lp.get("card_ids") or [])[:3]), tuple(lp.get("top_3") or ()))


def agreed(rows):
    """The first row whose answer at least two of the reads share, else None."""
    keys = [read_answer(r) for r in rows]
    for row, key in zip(rows, keys):
        if key is not None and keys.count(key) >= 2:
            return row
    return None


def _map_alone(row):
    """One look with its regular results taken out: couldn't check, nothing below the map compared or printed."""
    return row if failed(row) else dict(row, rank=None, organic_error=LIST_NOT_CONFIRMED, organic_maybe=None, top_3=[],
                                        above=[])


def agreed_map(rows):
    """The looks split because only ONE of them got Google's corrected list (corrected_results.py): its list never
    matches a swapped one, and the split threw a good map answer away with it (the Engram scan of 2026-12-16). The map
    is not swapped, so it is judged alone and the regular results read couldn't check. Two corrected lists that differ
    are still a split, and so are looks with no corrected list at all: both as before."""
    if sum(bool(r and r.get("list_confirmed")) for r in rows) != 1:
        return None
    return agreed([_map_alone(r) for r in rows])


def double_read(run_one, key, *point, split=SPLIT_READS):
    """(label, row) for one search, read as Welton ruled. run_one(key, *point) -> (label, row) is one read; `point`
    is the office's (lat, lng) for an office search, nothing for the town's center, and `split` names that point in
    the couldn't-check text. Both reads failed: the first read's own failure, as before. The row records how many
    reads it took."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = [f.result() for f in [pool.submit(run_one, key, *point) for _ in range(2)]]
    label, rows = first[0][0], [r for _, r in first]
    if all(failed(r) for r in rows):
        return label, rows[0]
    row = agreed(rows)
    if row is None:
        rows.append(run_one(key, *point)[1])
        row = agreed(rows) or agreed_map(rows)
    if row is None:
        return label, {"query": next((r.get("query") for r in rows if r and r.get("query")), None),
                       "rank": None, "top_3": [], "ads": [], "error": split % len(rows), "reads": len(rows)}
    return label, dict(row, reads=len(rows))

# HIDDEN LINKS (Welton 2026-10-31). The one rule for every booth tool: a result's site from its link, or, when Google
# wrapped the link in a redirect, from the address it prints. Receipt ops/receipts/20261031T153425_booth-proving-
# search-hidden-links.txt (6 of 9 page-one results wrapped).
_SHOWN = re.compile(r"^\s*https?://([^\s/›»>]+)", re.I)


def result_site(r):
    """(host, hidden) for one organic result of the structured answer."""
    url = r.get("url") or ""
    dom = (r.get("domain") or "").lower().replace("www.", "").strip()
    wrapped = url.startswith("/goto?") or "/goto?url=" in url or (not dom and not url.startswith("http"))
    if not wrapped:
        return dom or (re.sub(r"^https?://", "", url).split("/")[0].lower().replace("www.", "")), False
    m = _SHOWN.match(r.get("displayed_url") or "")
    if m:
        return m.group(1).lower().replace("www.", ""), False
    return "", True
