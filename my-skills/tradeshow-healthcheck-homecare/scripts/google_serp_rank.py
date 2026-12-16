"""
Google SERP Rank Checker

Returns the prospect's organic rank for one or more queries from REAL Google
search results, with location targeting via UULE.

Two backends, in priority order:
  1. ScrapingBee (custom_google=true, premium_proxy, UULE) - fast, no CAPTCHA,
     ~25 credits per query. Same approach as pre-call-audit/serp_screenshot.py.
     Requires SCRAPINGBEE_API_KEY env var.
  2. Playwright fallback - free but can hit Google CAPTCHAs.

Usage:
    python google_serp_rank.py \
        --business "Comfort Keepers" \
        --domain "comfortkeepers.com" \
        --city "Tampa FL" \
        --queries "home care Tampa FL|home care near Tampa"

Output: JSON to stdout
    {
      "city": "Tampa FL",
      "backend": "scrapingbee" | "playwright",
      "queries": [
        {"query": "home care Tampa FL", "rank": 4, "results": [...]},
        {"query": "home care near Tampa", "rank": null, "results": [...]}
      ],
      "error": null
    }
"""

import argparse
import base64
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

import requests


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# Ensure the sibling name_matcher.py can be imported when this script
# runs as a subprocess.
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)
SHARED_COOKIE_FILE = os.path.join(
    SCRIPT_DIR, "..", "..", "pre-call-audit", "scripts", ".google_cookies.json"
)
COOKIE_FILE = os.path.normpath(SHARED_COOKIE_FILE)


# ----------------------------- UULE -----------------------------

US_STATE_ABBREVS = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas",
    "CA": "California", "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}


def canonicalize_city(city):
    """Convert 'Tampa FL' or 'Tampa, FL' to 'Tampa,Florida,United States'."""
    s = city.replace(",", " ").strip()
    parts = s.rsplit(None, 1)
    if len(parts) == 2:
        city_name, state_code = parts
        state_full = US_STATE_ABBREVS.get(state_code.upper())
        if state_full:
            return f"{city_name},{state_full},United States"
    return city


def generate_uule(city):
    canonical = canonicalize_city(city)
    secret = b"\x08\x02\x10\x02\x22"
    city_bytes = canonical.encode("utf-8")
    length_byte = bytes([len(city_bytes)])
    payload = secret + length_byte + city_bytes
    return f"w+{base64.b64encode(payload).decode('utf-8')}"


def get_scrapingbee_key():
    key = os.environ.get("SCRAPINGBEE_API_KEY", "")
    if key:
        return key
    try:
        result = subprocess.run(
            ["powershell", "-Command",
             "[System.Environment]::GetEnvironmentVariable('SCRAPINGBEE_API_KEY', 'User')"],
            capture_output=True, text=True, timeout=5,
        )
        return result.stdout.strip()
    except Exception:
        return ""


# ----------------------------- name matching -----------------------------

# Delegate to the shared deathcare/senior-care normalized matcher so
# variants like "Visiting Angels" vs "Visiting Angels of Tampa Bay"
# resolve correctly in both the local-pack matcher and the Google Ads
# matcher.
import name_matcher  # noqa: E402  (sibling module on sys.path)
import map_identity  # noqa: E402  (which map card is the prospect)
import measured  # noqa: E402  (a result is theirs only on their own website)
import corrected_results  # noqa: E402  (the regular results, corrected: Welton 2026-12-16)


STOPWORDS = {"&", "and", "the", "of", "inc", "llc", "co", "corp", "company"}


def name_matches(text, business_name):
    """SERP entry / ad name matcher. Symmetric: accepts either order."""
    return name_matcher.name_matches(text, business_name)


# ----------------------------- ScrapingBee path -----------------------------


# A real render_js Google SERP is hundreds of KB. ScrapingBee returns HTTP 200
# with an empty or URL-echo stub body during an outage, so status alone cannot
# detect a failed fetch.
#
# Why this guard exists: on the 2026-07-24 tag-2615 batch, 219 of 500 fetches
# (44%) came back as stubs. The parsers extracted nothing and the result
# rendered as "Not found" / "not in the 3-Pack" -- indistinguishable from a
# genuine ranking absence, and read aloud to a prospect standing at the booth.
# A failed fetch must RAISE so the caller records an explicit error.
#
# Keep in sync with quick-intel-ranking/scripts/serp_helpers.py, which owns the
# original of this guard. These skills are deliberately self-contained (each
# deploys to its own clean-slice Streamlit repo), so the copy is intentional --
# test_serp_guard_parity.py asserts the copies agree.
MIN_SERP_BYTES = 100_000


def _validate_serp_body(html):
    """Return an error string if this body is not a usable SERP, else None."""
    if not html or not html.strip():
        return "empty body (0 bytes)"
    if len(html) < MIN_SERP_BYTES:
        return f"stub body ({len(html)} bytes < {MIN_SERP_BYTES})"
    return None


def fetch_serp_scrapingbee(query, city, api_key, timeout=120):
    """Fetch a Google SERP via ScrapingBee custom_google. Returns markdown body.

    Raises RuntimeError if the response is not a usable SERP, so the caller
    records an explicit error rather than treating an empty page as "no
    rankings found".
    """
    uule = generate_uule(city)
    is_near_me = "near me" in query.lower()
    search_url = (
        f"https://www.google.com/search?"
        f"q={urllib.parse.quote_plus(query)}&gl=us&hl=en&pws=0&nfpr=1&uule={uule}"
    )
    if is_near_me:
        search_url += f"&near={urllib.parse.quote_plus(city)}"

    params = {
        "api_key": api_key,
        "url": search_url,
        "custom_google": "true",
        "premium_proxy": "true",
        "country_code": "us",
        "return_page_source": "false",
        "render_js": "true",
        "wait": "2500",
    }

    r = requests.get(
        "https://app.scrapingbee.com/api/v1/",
        params=params,
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"ScrapingBee HTTP {r.status_code}: {r.text[:200]}")
    bad = _validate_serp_body(r.text)
    if bad is not None:
        raise RuntimeError(f"ScrapingBee returned an unusable SERP: {bad}")
    return r.text


# Patterns to skip (knowledge panel, PAA, related searches, etc.)
SKIP_TITLE_PATTERNS = (
    "people also ask", "people also search", "related searches",
    "more businesses", "businesses", "places", "see results about",
    "more results", "discussions and forums", "see more",
)


def _humanize_domain(domain):
    """Convert 'home-instead.com' -> 'Home Instead'. Imperfect for compound
    words but always cleaner than an ad headline."""
    if not domain:
        return ""
    domain = re.sub(r"^https?://", "", domain).strip()
    domain = re.sub(r"^www\.", "", domain)
    host = domain.split("/")[0].split(" ")[0]
    parts = host.split(".")
    sld = parts[-2] if len(parts) >= 2 else parts[0]
    pieces = [p for p in re.split(r"[-_]", sld) if p]
    return " ".join(p.capitalize() for p in pieces)


def parse_ads_from_html(html):
    """
    Extract Google Ads (sponsored results) from a SERP HTML page.

    The advertiser's actual *business name* in modern Google Ads is NOT in the
    headline (which is sales copy like "In Home Health | Browse Rates and
    Availability"). It's in a separate sitename span -- typically class
    VuuXrf or qzEoUe -- or in the <cite> element showing the display URL.

    Resolution order per ad:
      1. Sitename span (VuuXrf / qzEoUe) - cleanest
      2. <cite> domain humanized - reliable fallback
      3. Heading text (first segment before |) - last resort

    Returns a list of {"name": advertiser display name} dicts, deduped.
    """
    advertisers = []

    tads_start = re.search(r'<div[^>]+id="tads"', html, flags=re.IGNORECASE)
    if not tads_start:
        tads_start = re.search(
            r'<div[^>]+id="bottomads"', html, flags=re.IGNORECASE
        )
        if not tads_start:
            return advertisers

    rso_match = re.search(
        r'<div[^>]+id="rso"', html[tads_start.start():], flags=re.IGNORECASE
    )
    if rso_match:
        end = tads_start.start() + rso_match.start()
    else:
        # No rso fallback: cap at 30KB so we don't bleed into AI Overview
        # or other unrelated SERP sections on small/rural-market pages.
        end = tads_start.start() + 30000
    block = html[tads_start.start():end]

    heading_pattern = re.compile(
        r'<div[^>]+role="heading"[^>]*>(.*?)</div>',
        re.IGNORECASE | re.DOTALL,
    )
    sitename_pattern = re.compile(
        r'<(?:span|div)[^>]+class="[^"]*\b(?:VuuXrf|qzEoUe|tjvcx)\b[^"]*"[^>]*>([^<]+)</(?:span|div)>',
        re.IGNORECASE,
    )
    cite_pattern = re.compile(
        r'<cite[^>]*>(.*?)</cite>', re.IGNORECASE | re.DOTALL
    )

    SKIP_LABELS = {
        # Google UI elements that sometimes get parsed as ad headings
        "ai overview", "share", "more", "see more", "see results",
        "more results", "results", "feedback", "translate", "tools",
        "search", "all", "news", "videos", "images", "shopping",
        "maps", "books", "flights", "finance",
        "people also ask", "people also search for", "related searches",
        "discussions and forums", "see more on",
        # Section headers
        "places", "businesses", "more businesses", "all businesses",
        # Ad-related labels (not advertisers)
        "sponsored", "ad", "ads", "ad center", "my ad center",
    }

    # Action verbs that indicate the text is an ad headline / ad copy
    # ("Find In Home Caregivers Near You") not an advertiser business name.
    ACTION_VERB_PREFIXES = {
        "find", "get", "discover", "search", "browse", "compare", "shop",
        "buy", "view", "see", "explore", "try", "looking", "want", "need",
        "looking", "hire", "book", "schedule", "request", "call", "click",
        "visit", "join", "save", "start",
    }

    # Vertical / generic vocabulary -- if a parsed name contains ONLY these
    # words and no proper noun, it's an ad headline, not a business.
    GENERIC_VERTICAL_WORDS = {
        "in", "home", "homes", "care", "cares", "service", "services",
        "senior", "seniors", "elder", "elderly", "adult", "family",
        "providers", "provider", "caregiver", "caregivers", "agency",
        "agencies", "company", "companies", "the", "and", "for", "of",
        "with", "your", "you", "to", "best", "top", "trusted", "quality",
        "professional", "expert", "private", "duty", "personal",
        "assistant", "assistance", "help", "support", "near", "me",
        "us", "about", "from", "by", "on", "at", "all", "any",
        "health", "healthcare", "nursing", "medical", "respite", "live",
        # Marketing / ad copy words
        "rates", "rate", "options", "option", "pricing", "prices", "price",
        "costs", "cost", "plans", "plan", "packages", "package", "free",
        "affordable", "cheap", "discount", "discounts", "deal", "deals",
        "quote", "quotes", "estimate", "estimates", "today", "now",
        "available", "availability", "information", "info", "details",
        "compare", "comparison", "reviews", "ratings", "offers", "offer",
        "solutions", "solution",
        # Generic adjectives commonly used in ad headlines
        "local", "nearby", "area", "nationwide", "national", "licensed",
        "insured", "certified", "bonded", "experienced", "reliable",
        "safe", "caring", "dedicated", "compassionate", "hourly",
        "overnight", "daily", "weekly", "monthly", "247", "24",
    }

    def is_generic_ad_text(text):
        if not text:
            return True
        nl = text.lower().strip()
        first_word = nl.split()[0] if nl else ""
        if first_word in ACTION_VERB_PREFIXES:
            return True
        words = re.findall(r"[a-z]+", nl)
        if not words:
            return True
        non_generic = [
            w for w in words
            if w not in GENERIC_VERTICAL_WORDS and len(w) >= 3
        ]
        return len(non_generic) == 0

    def decode(s):
        return (
            (s or "")
            .replace("&amp;", "&")
            .replace("&#39;", "'")
            .replace("&quot;", '"')
            .replace("&#x27;", "'")
        )

    def clean(s):
        s = re.sub(r"<[^>]+>", " ", s or "")
        return re.sub(r"\s+", " ", decode(s)).strip()

    seen = set()
    headings = list(heading_pattern.finditer(block))

    for hm in headings:
        # Window: 3000 chars before heading (sitename usually appears above)
        # to 200 chars after (covers same-line markup variants)
        win_start = max(0, hm.start() - 3000)
        win_end = min(len(block), hm.end() + 200)
        ad_window = block[win_start:win_end]
        heading_rel = hm.start() - win_start

        name = ""
        display_domain = ""

        # Always grab the closest cite element for domain matching, even
        # when we end up using a sitename for the display name.
        cite_matches = list(cite_pattern.finditer(ad_window))
        if cite_matches:
            best_cite = None
            for m in cite_matches:
                if m.end() <= heading_rel + 80:
                    best_cite = m
            if best_cite is None:
                best_cite = cite_matches[0]
            cite_text = clean(best_cite.group(1))
            # cite text often looks like "homeinstead.com › services"
            d = re.split(r"[\s\u203a/]", cite_text, maxsplit=1)[0]
            d = d.lower()
            if d.startswith("www."):
                d = d[4:]
            if "." in d and len(d) < 80:
                display_domain = d

        # 1) Sitename span -- pick the closest one before the heading
        sn_matches = list(sitename_pattern.finditer(ad_window))
        if sn_matches:
            best = None
            for m in sn_matches:
                if m.end() <= heading_rel + 80:
                    best = m
            if best is None:
                best = sn_matches[0]
            cand = clean(best.group(1))
            # Skip if it's just a URL/domain or marketing fragment
            if cand and not cand.startswith(("http", "www.")) and 2 < len(cand) < 80:
                name = cand

        # 2) Cite element domain humanized as the name
        if not name and display_domain:
            name = _humanize_domain(display_domain)

        # 3) Last resort: take the heading and trim sales copy
        if not name:
            heading_html = hm.group(1)
            inner = re.search(
                r'<span[^>]+class="[^"]*OSrXXb[^"]*"[^>]*>([^<]+)</span>',
                heading_html, re.IGNORECASE,
            )
            raw = inner.group(1) if inner else heading_html
            cand = clean(raw)
            # Take first segment before " | " or " - "
            cand = re.split(r"\s+\|\s+|\s+-\s+", cand, maxsplit=1)[0].strip()
            name = cand

        if not name or len(name) > 100:
            continue
        if name.lower() in SKIP_LABELS:
            continue
        if name.startswith('"') or name.endswith("."):
            continue
        if is_generic_ad_text(name):
            # Filters "Find In Home Senior Caregivers", "In Home Care Services",
            # "In-Home Elderly Care Providers", etc. -- ad copy, not business names.
            continue
        if name.lower() in seen:
            continue
        seen.add(name.lower())
        # An advertiser with NO display domain is not an ad.
        #
        # Measured 2026-08-18 on two independently sourced SERPs of the same
        # query (DataForSEO and ScrapingBee), both containing ZERO occurrences
        # of "Sponsored" and zero paid results: this function returned the
        # three LOCAL PACK businesses as advertisers, each with domain="".
        # Downstream that becomes "competitors_running_ads", so a booth PDF
        # named three real competitors as advertisers when nobody was
        # advertising. A fabricated, named finding shown to a prospect.
        #
        # Every genuine Google ad renders a display URL, so requiring one
        # removes the phantoms. It can only ever UNDER-report (an ad whose
        # cite extraction fails is dropped), which is the correct direction:
        # skipping beats guessing on a sales-facing claim.
        if not display_domain:
            continue
        advertisers.append({"name": name, "domain": display_domain})

    return advertisers


# The same map traces the pre-call reader counts (serp_screenshot.extract_three_pack_data: div.ixix9e, div.VkpGBb,
# div.cXedhc, directions and place links), read from the saved HTML. Ported from Where Are You's
# serp_helpers._no_cards (Welton 2026-10-21).
_MAP_TRACES = re.compile(r'class="[^"]*\b(?:ixix9e|VkpGBb|cXedhc)\b|/maps/dir/|/maps/place/', re.IGNORECASE)
_RESULTS_PAGE = re.compile(r'id="(?:search|rso)"', re.IGNORECASE)


def _no_cards(html, containers=0):
    """No map card was read. pack_present False (no map shown) only when the page was read and carries no map
    trace at all; None (could not check) when the page was not read or a map is on it that no card came from."""
    out = {"rank": None, "in_3_pack": False, "maybe_rank": None, "top_3": [], "card_ids": []}
    if not (_RESULTS_PAGE.search(html or "") and "<h3" in (html or "")):
        return dict(out, pack_present=None, pack_read="could not check: the results page was not read")
    traces = len(_MAP_TRACES.findall(html or ""))
    if traces:
        return dict(out, pack_present=None, pack_read=(
            "could not check: map on the page (%d map element(s), %d card container(s)) but no card could be read"
            % (traces, containers)))
    return dict(out, pack_present=False, pack_read="no map shown: the results page was read and has no map pack, "
                                                  "map card or map link")


def parse_local_pack_from_html(html, business_name):
    """
    Extract Google 3-Pack (Local Map Pack) listings from a SERP HTML page.

    Mirrors the selectors used in pre-call-audit/serp_screenshot.py:
      - Local pack container: div.ixix9e (with text-header fallback)
      - Business cards: div.VkpGBb (preferred) or div.cXedhc (fallback)
      - Card heading: div[role="heading"] or span.OSrXXb

    Returns:
        {"rank": 1-based position or None, "in_3_pack": bool, "top_3": [names],
         "pack_present": True / False / None, "pack_read": why}

    pack_present is THREE-WAY (Welton 2026-10-21, the pre-call and Where Are You rule):
      True   map cards were read
      False  no map shown: the page was read and carries no map pack, card or map link
      None   could not check: the page was not read, or map traces are on it but no card
             could be read (a layout we do not know). Until 10-21 both empty cases read
             the same, and confirm_empty_pack could print "Google shows no map pack" over
             a map we simply failed to read.
    """
    # Find all VkpGBb cards anywhere in the HTML. They only appear inside the
    # local pack container, so we don't need to scope to a parent first.
    card_pattern = re.compile(
        r'<div[^>]*class="[^"]*\bVkpGBb\b[^"]*"[^>]*>',
        re.IGNORECASE,
    )
    starts = [m.start() for m in card_pattern.finditer(html)]
    if not starts:
        # Fallback to cXedhc if VkpGBb is missing
        card_pattern = re.compile(
            r'<div[^>]*class="[^"]*\bcXedhc\b[^"]*"[^>]*>',
            re.IGNORECASE,
        )
        starts = [m.start() for m in card_pattern.finditer(html)]
        if not starts:
            return _no_cards(html)

    # Slice each card from its own start to the next card start (or +5KB cap
    # for the last one). This gives a workable HTML chunk per card.
    boundaries = starts + [len(html)]
    cards = []
    for i in range(len(starts)):
        end = min(boundaries[i + 1], starts[i] + 8000)
        block = html[starts[i]:end]

        # Skip sponsored cards inside the local pack
        if re.search(r"sponsored", block[:2000], re.IGNORECASE):
            # Only skip if the word appears prominently (not just any mention)
            if re.search(r">\s*sponsored\s*<", block[:2000], re.IGNORECASE):
                continue

        # Extract the business name from div[role="heading"] OR span.OSrXXb
        name = ""
        heading_match = re.search(
            r'<div[^>]+role="heading"[^>]*>(.*?)</div>',
            block, re.IGNORECASE | re.DOTALL,
        )
        if heading_match:
            raw = re.sub(r"<[^>]+>", " ", heading_match.group(1))
            name = re.sub(r"\s+", " ", raw).strip()
        if not name:
            span_match = re.search(
                r'<span[^>]+class="[^"]*\bOSrXXb\b[^"]*"[^>]*>([^<]+)</span>',
                block, re.IGNORECASE,
            )
            if span_match:
                name = re.sub(r"\s+", " ", span_match.group(1)).strip()

        if not name:
            continue
        # Decode common entities
        name = (
            name.replace("&amp;", "&")
                .replace("&#39;", "'")
                .replace("&quot;", '"')
                .replace("&#x27;", "'")
        )
        if len(name) > 120:
            continue
        cards.append(name)

    if not cards:                     # card containers, but none read (or all sponsored)
        return _no_cards(html, len(starts))
    # Local pack is at most 3 cards. The page HTML carries no place id, so
    # map_identity judges by pre-call's name rules only (Welton 2026-10-20).
    return dict(map_identity.judge_pack([(n, None) for n in cards], business_name, ()),
                pack_present=True, pack_read="read %d map card(s)" % len(cards[:3]))


def parse_organic_rank_from_html(html, business_name, domain):
    """
    Parse Google SERP HTML for organic results and find the first match for
    business_name or domain. Returns (rank, results_list).

    Strategy: regex-extract <h3> headings (organic title text) and the
    surrounding link block. Skip 3-Pack / knowledge panel / PAA blocks.
    """
    domain = measured._site(domain)      # the listing website may carry a page path (W8)
    results = []

    # Strip script/style for cleaner text
    text = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.IGNORECASE | re.DOTALL)

    # Each organic result has an <h3> with title and a parent <a> with href
    # Pattern: <a href="..."><br/.../h3>Title</h3>...
    pattern = re.compile(
        r'<a[^>]+href="(https?://[^"]+)"[^>]*>.*?<h3[^>]*>(.*?)</h3>',
        re.IGNORECASE | re.DOTALL,
    )

    seen_urls = set()
    rank = None
    position = 0

    for m in pattern.finditer(text):
        url = m.group(1)
        title_html = m.group(2)
        title = re.sub(r"<[^>]+>", " ", title_html)
        title = re.sub(r"\s+", " ", title).strip()

        # Filter: skip Google's own internal links
        if "google.com" in url and "/url?" not in url:
            continue
        # Skip duplicates
        if url in seen_urls:
            continue
        # Skip non-organic patterns
        lower = title.lower()
        if any(p in lower for p in SKIP_TITLE_PATTERNS):
            continue
        if not title:
            continue
        seen_urls.add(url)

        position += 1
        host = ""
        try:
            host = urllib.parse.urlparse(url).netloc.lower().replace("www.", "")
        except Exception:
            pass

        results.append({
            "position": position,
            "title": title,
            "url": url,
            "domain": host,
        })

        all_text = f"{title} {url}".lower()
        matched = False
        if domain and domain in host:
            matched = True
        elif name_matches(all_text, business_name):
            matched = True

        if matched and rank is None:
            rank = position

        if position >= 10:
            break

    return rank, results


# --------------------------- Google API path -------------------------------
#
# ScrapingBee's `custom_google` on /api/v1/ broke 2026-08-17: HTTP 500s, and
# billed 5.5KB URL-echo stubs returned as HTTP 200. The parameter is no longer
# documented anywhere. The documented replacement is /api/v1/google, which
# returns STRUCTURED JSON rather than SERP HTML, so the parse_*_from_html
# functions cannot read it.
#
# These adapters produce the SAME shapes those parsers produced, so everything
# downstream (health_check, pdf_generator) is untouched:
#   organic -> (rank, [{position,title,url,domain}])
#   local   -> {rank, in_3_pack, top_3}
#   ads     -> [{name, domain}]
#
# Geo targeting is by latitude/longitude. The endpoint REJECTS uule outright
# (allowed extra_params keys are filter, fpstate, locale, nfpr, safe,
# safe_search, tbm, tbs, udm). Verified 2026-08-18: Tampa and Portland returned
# entirely disjoint local packs on the same neutral query.
GOOGLE_API_URL = "https://app.scrapingbee.com/api/v1/google"


def fetch_serp_google_api(query, city, api_key, timeout=120, latlng=None):
    """Fetch one SERP as structured JSON. Returns the parsed dict.

    Raises RuntimeError rather than returning a partial result, so the caller
    records an explicit error. Two failure modes are fatal on purpose:

      1. Geocoding failed. Without coordinates the endpoint falls back to
         country-level results, which would then be attributed to a city we
         never targeted: an unmeasured city rendered as a measurement.
      2. No organic_results key at all. Structural failure, the JSON analogue
         of the URL-echo stub.
    """
    # latlng: search from that point (the prospect's own address, Welton 2026-10-22) instead of the town's centre.
    coords = tuple(latlng) if latlng else town_coords(city)
    if not coords:
        raise RuntimeError(
            "geocode failed for %r; refusing to run an untargeted search "
            "and report it as a city result" % (city,))
    # The map, the ads and the town line come from this page; its regular results are replaced by the corrected list,
    # bought at the same moment from the same point (corrected_results.py, Welton 2026-12-16).
    corrected = corrected_results.start(query, coords, api_key)
    return corrected_results.apply(_bee_page(query, coords, api_key, timeout), corrected)


def _bee_page(query, coords, api_key, timeout):
    """One page from ScrapingBee, or RuntimeError saying why."""
    params = {
        "api_key": api_key,
        "search": query,
        "country_code": "us",
        "latitude": coords[0],
        "longitude": coords[1],
        "add_html": "true",          # Google's own page beside the list: the only place its "Sponsored" label is (drop_paid)
    }
    r = requests.get(GOOGLE_API_URL, params=params, timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(
            "ScrapingBee google API HTTP %s: %s" % (r.status_code, r.text[:200]))
    try:
        d = r.json()
    except Exception as e:
        raise RuntimeError("ScrapingBee google API returned non-JSON: %s" % e)
    if not isinstance(d, dict) or "organic_results" not in d:
        raise RuntimeError("ScrapingBee google API response carries no "
                           "organic_results key (structural failure)")
    # An EMPTY page one is a failed search, never "not found" (Welton,
    # 2026-10-20). The key being present is not enough: the April sheets
    # printed empty pages as misses, and the same searches re-run on 10-20
    # all came back full (ops/receipts/20261020T102751_booth-serp-recorded.txt).
    # Tests: test_booth_empty_is_couldnt_check.py.
    if not d.get("organic_results"):
        raise RuntimeError("search came back with an empty page one")
    return drop_paid(d)


def drop_paid(d):
    """ScrapingBee's page without the map cards Google sold, and paid_checked saying whether that could be told.

    Its list gives a sold card a map position like any other: "cemetery Glendale CA", 2026-12-16, put the Forest Lawn Museum
    ad #1 and printed Grand View Memorial Park #3 where it is #2 (ops/receipts/20261216T105220_grand-view-map-looks.txt).
    Google's page prints "Sponsored" right before the sold card's name, so that is what is read. A card whose name is not
    on the page at all cannot be told either way: paid_checked is False. The page itself is not kept (1 MB)."""
    text = re.sub(r"<(script|style)\b.*?</\1>", "", d.pop("html", None) or "", flags=re.S | re.I)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())
    cards = d.get("local_results") or []
    names = [" ".join((c.get("title") or "").split()) for c in cards]
    d["paid_checked"] = bool(text) and all(n and n in text for n in names)
    sold = set()
    for m in re.finditer(r"\bSponsored (?!results?\b)", text):
        after = text[m.end():m.end() + 200]
        hit = max((n for n in names if n and after.startswith(n)), key=len, default=None)     # "Forest Lawn" vs "... Museum"
        if hit:
            sold.add(hit)
    if sold:
        left, gone = [], set()
        for c, n in zip(cards, names):
            if n in sold and n not in gone:          # the first card of that name; the same firm's real card below it stays
                gone.add(n)
                continue
            left.append(dict(c, position=len(left) + 1))
        d["local_results"] = left
    return d


SCAN_S = 75          # one search, both suppliers: 8 seconds, then ScrapingBee's usual 50 to 60. A few searches stall at both
                     # suppliers for minutes (2026-12-16): they read couldn't check rather than hold the rep
BACKUP_S = 8         # DataForSEO answers in 3 to 7 seconds when it will; after this the ScrapingBee page is started too


def fetch_booth(query, city, api_key, latlng=None):
    """One booth search: DataForSEO first, ScrapingBee when DataForSEO refuses it or has not answered in BACKUP_S (Welton
    2026-12-16). DataForSEO is still asked until one of them answers, and the first answer is used: some searches it refuses
    for minutes at a time (82 of 82 tries, "home health agency Broken Arrow OK", 2026-12-16). Both failing raises: couldn't
    check, never "not found".

    A ScrapingBee page never proves its regular results, so a miss on it is couldn't check (corrected_results.proven). Its
    map counts only when Google's "Sponsored" labels could be read (drop_paid); otherwise the map is couldn't check."""
    coords = tuple(latlng) if latlng else town_coords(city)
    if not coords:
        raise RuntimeError("geocode failed for %r; refusing to run an untargeted search "
                           "and report it as a city result" % (city,))
    end = time.monotonic() + SCAN_S
    news, got, lock = threading.Event(), {}, threading.Lock()

    def run(name, buy):
        try:
            got[name] = buy()
        except Exception as e:                                           # noqa: BLE001  any failure is couldn't check
            got[name] = e
        news.set()

    def bee():
        with lock:
            if got.get("bee_started"):
                return
            got["bee_started"] = True
        threading.Thread(target=run, daemon=True, args=(
            "bee", lambda: _bee_page(query, coords, api_key, max(5, end - time.monotonic())))).start()

    threading.Thread(target=run, daemon=True, args=("dfs", lambda: corrected_results.page(
        query, coords[0], coords[1], api_key, SCAN_S, refused=bee,
        stop=lambda: isinstance(got.get("bee"), dict)))).start()
    backup_at = time.monotonic() + BACKUP_S
    while time.monotonic() < end:
        wait = end if got.get("bee_started") else min(end, backup_at)
        if not news.wait(max(0, wait - time.monotonic())):
            bee()
            continue
        news.clear()
        dfs, page = got.get("dfs"), got.get("bee")
        if isinstance(dfs, dict):
            return dfs
        if isinstance(dfs, Exception):
            bee()
        if isinstance(page, dict):
            return dict(page, repaired=0, page_from="ScrapingBee",
                        local_results=page.get("local_results") if page.get("paid_checked") else [],
                        not_corrected=str(dfs or "DataForSEO had not answered")[:160])
        if isinstance(dfs, Exception) and isinstance(page, Exception):
            raise RuntimeError("both suppliers failed: %s; %s" % (dfs, page))
    raise RuntimeError("no supplier answered in %d seconds" % SCAN_S)


# What a scan's searches go through. The Email 6 runner puts its own page keeper here (email6/serp_read_keeper.py): the
# email cards rest on the town line, which only the ScrapingBee page prints.
search_page = fetch_booth


def _host(v):
    return (v or "").lower().replace("www.", "").strip()


def organic_from_api(d, business_name, domain, phones=(), fetch=None, street=""):
    """Mirror of parse_organic_rank_from_html, against JSON. On a shared franchise website the phone on the ranking
    page decides whose it is: the phone or street of their own listing on that page, never the page's web address
    (measured.franchise_rank, Welton 2026-11-04)."""
    rank = None
    results = []
    for r in (d.get("organic_results") or []):
        pos = r.get("position")
        if pos is not None and pos > 10:
            continue
        title = r.get("title") or ""
        url = r.get("url") or ""
        # HIDDEN LINKS (Welton 2026-10-31): Google now wraps many results in a redirect ("/goto?url=..."), and the
        # answer then carries no domain. The address Google PRINTS on the result (displayed_url) is the real site;
        # with no web address printed there ("4.4K+ followers") the site is unknown: hidden, never a miss
        # (measured.organic_unread turns a miss on such a page into couldn't check).
        host, hidden = measured.result_site(r)
        results.append({"position": pos, "title": title,
                        "url": url, "domain": host, **({"hidden": True} if hidden else {})})
        # Theirs only when it is on their own website; a directory page that names them is somebody
        # else's result (the pre-call rule of 2026-10-16, scripts/measured.py on_their_site).
        matched = (not hidden) and measured.page_verdict(host or url, domain) == measured.THEM
        if matched and rank is None:
            rank = pos
    if measured.company_wide(domain):
        rank = measured.franchise_rank(results, domain, phones, fetch=fetch, street=street)
    return rank, results


def local_pack_from_api(d, business_name, own_cids=()):
    """Mirror of parse_local_pack_from_html, against JSON. Top 3 only.

    Which card is the prospect is decided by map_identity: a card is theirs
    when its place id (cid) is their own listing's, never by the name alone
    (Welton 2026-10-20: Forest Lawn's own "Forest Lawn" card read as a rival).
    """
    cards = [((x.get("title") or "").strip(), x.get("cid"))
             for x in (d.get("local_results") or [])]
    return map_identity.judge_pack([c for c in cards if c[0]], business_name, own_cids)


def confirm_empty_pack(query, city, api_key, doc, business_name, own_cids=()):
    """Second opinion on an empty local pack. Returns (local_pack, note).

    An empty pack from one backend is not evidence that Google serves no map
    pack for that search. Measured 2026-08-20, both backends on 27 real
    vertical/market queries: they agreed a pack was PRESENT 24 times and never
    once agreed it was absent, while disagreeing 3 times. So an unconfirmed
    empty is far more likely to be a measurement problem than a fact about the
    prospect's market, and it must not print as one.

    THE BAR for saying "Google shows no map pack for this search":

        meta_data.location populated    the endpoint states WHERE it searched.
                                        Null on the one measured JSON drop,
                                        populated on all 26 other rows.
        AND a second path agrees empty  an independent backend sees none too.

    Anything less is UNCONFIRMED and says so.

    RECONCILING TWO RULINGS. The endpoint ruling was to re-check only when the
    pack is empty AND location is null. Taken with the bar above, that would
    make "confirmed" unreachable, because confirmation needs a second path
    exactly when location IS populated. So the re-check runs on any empty
    pack. That is not the blanket dual-fetch the ruling was avoiding: empty
    packs were 1 of 27 rows measured, so it costs about one extra fetch per
    twenty-five, and only on rows that would otherwise print a claim we cannot
    support.
    """
    lp = local_pack_from_api(doc, business_name, own_cids)
    if lp.get("top_3"):
        return lp, "populated"
    location = (doc.get("meta_data") or {}).get("location")
    try:
        html = fetch_serp_scrapingbee(query, city, api_key)
    except Exception as e:
        lp["confirmed_empty"] = False
        lp["pack_note"] = "second path unavailable: %s" % str(e)[:80]
        return lp, lp["pack_note"]
    second = parse_local_pack_from_html(html, business_name)
    if second.get("top_3"):
        # The pack exists and the first backend missed it. Recover it rather
        # than report an absence that is not there.
        second["confirmed_empty"] = False
        second["pack_note"] = "recovered from the second path"
        return second, second["pack_note"]
    # The second path confirms "no map" only when it READ the page and found no
    # map on it (pack_present False). A page it could not read, or one with a map
    # it could not read a card from, confirms nothing (Welton 2026-10-21).
    if second.get("pack_present") is not False:
        lp["confirmed_empty"] = False
        lp["pack_note"] = "second path %s" % second.get("pack_read", "could not check")
        return lp, lp["pack_note"]
    lp["confirmed_empty"] = bool(location)
    lp["pack_note"] = ("both paths agree, location %r" % location if location
                       else "both paths empty but the endpoint did not "
                            "confirm where it searched")
    return lp, lp["pack_note"]


def door_pack(doc, business_name, own_cids=()):
    """The map pack searched from the prospect's own address. An empty pack there is not confirmed either way: the
    second opinion (confirm_empty_pack) searches by town name, which is not this point (Welton 2026-10-22)."""
    lp = local_pack_from_api(doc, business_name, own_cids)
    if not lp.get("top_3"):
        lp["confirmed_empty"] = False
        lp["pack_note"] = "no second path from this point"
    return lp


def ads_from_api(d):
    """Mirror of parse_ads_from_html, against JSON. Top and bottom ad blocks."""
    out = []
    seen = set()
    for block in ("top_ads", "bottom_ads"):
        for a in (d.get(block) or []):
            name = (a.get("title") or "").strip()
            dom = _host(a.get("domain") or a.get("visual_url"))
            key = (name.lower(), dom)
            if (name or dom) and key not in seen:
                seen.add(key)
                out.append({"name": name, "domain": dom, "url": a.get("url") or ""})
    return out


def run_google_api(business, domain, city, queries, api_key, own_cids=(), latlng=None, phones=(), street=""):
    out = {
        "business": business,
        "domain": domain,
        "city": city,
        "backend": "google_api",
        "queries": [],
        "error": None,
    }
    for q in queries:
        try:
            d = search_page(q, city, api_key, latlng=latlng)
            rank, results = organic_from_api(d, business, domain, phones, street=street)
            out["queries"].append({
                "query": q,
                "rank": rank,
                "results": results,
                # No website to compare: nothing on the page can be called theirs. A miss counts only on a corrected list.
                **measured.organic_unread(rank, results, domain, list_confirmed=corrected_results.proven(d),
                                          business=business, place="%s %s" % (q, city)),
                "list_confirmed": corrected_results.proven(d),
                **({"not_corrected": d["not_corrected"]} if d.get("not_corrected") else {}),
                "ads": ads_from_api(d),
                # An empty pack gets a second opinion before anything is
                # said about it. See confirm_empty_pack.
                # A booth page (page_from) gets none: the second path cannot tell a sold card from a map position
                # (fetch_booth, 2026-12-16), so an empty map there is unconfirmed.
                "local_pack": (door_pack(d, business, own_cids) if latlng or d.get("page_from") else confirm_empty_pack(
                    q, city, api_key, d, business, own_cids)[0]),
                # Google's own view of where it searched from. Recorded so a
                # mis-targeted run is auditable after the fact.
                "resolved_location": (d.get("meta_data") or {}).get("location"),
                "page_from": d.get("page_from"),
            })
        except Exception as e:
            out["queries"].append({
                "query": q,
                "rank": None,
                "results": [],
                "ads": [],
                "local_pack": {"rank": None, "in_3_pack": False, "top_3": []},
                "error": str(e)[:200],
            })
    return out



def run_scrapingbee(business, domain, city, queries, api_key):
    out = {
        "business": business,
        "domain": domain,
        "city": city,
        "backend": "scrapingbee",
        "queries": [],
        "error": None,
    }
    for q in queries:
        try:
            html = fetch_serp_scrapingbee(q, city, api_key)
            rank, results = parse_organic_rank_from_html(html, business, domain)
            ads = parse_ads_from_html(html)
            local_pack = parse_local_pack_from_html(html, business)
            out["queries"].append({
                "query": q,
                "rank": rank,
                "results": results,
                "ads": ads,
                **measured.organic_unread(rank, results, domain),
                "local_pack": local_pack,
            })
        except Exception as e:
            out["queries"].append({
                "query": q,
                "rank": None,
                "results": [],
                "ads": [],
                "local_pack": {"rank": None, "in_3_pack": False, "top_3": []},
                "error": str(e)[:200],
            })
    return out


# ----------------------------- Playwright fallback -----------------------------


PLAYWRIGHT_STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
window.chrome = { runtime: {} };
"""

CONSENT_SELECTORS = [
    "button#L2AGLb", "button[id='W0wltc']",
    "[aria-label='Accept all']", "[aria-label='Reject all']",
]


# A TOWN IS NOT ITS COUNTY (Welton, 2026-10-14). Nominatim's FIRST answer for
# "Franklin, Virginia" is Franklin County (by Rocky Mount), 165 miles from the
# City of Franklin; likewise Decatur GA (201 mi), Seminole FL, Sonoma CA,
# Warren OH, Chester PA and more. A town lookup orders its answers: towns
# first, then townships, then (only when there is no town) a landmark in it,
# such as a station or a lake (Lake Worth FL, Spring Valley Lake CA have no
# town-level answer at all); never a county, a state or a country. Nominatim's
# own order is kept within each tier. Byte-identical in every lookup that
# carries it; enforced by ops/test_town_not_county.py.
_TOWN_KINDS = ("city", "town", "village", "hamlet", "municipality", "borough",
               "suburb", "quarter", "neighbourhood", "census", "statistical")
_REGION_KINDS = ("county", "state", "country", "region", "province", "state_district")


def _town_answers(results):
    def kind(d):
        return str(d.get("addresstype") or d.get("type") or "").lower()
    kept = ([d for d in results if kind(d) in _TOWN_KINDS]
            + [d for d in results if kind(d) == "township"]
            + [d for d in results if kind(d) not in _TOWN_KINDS + ("township",) + _REGION_KINDS])
    if results and not kept:
        print("  WARNING: only a county or other region came back; refusing it")
    return kept


def geocode_city_osm(city, note=None):
    # THE STATE IS SPELLED OUT, AND THE ANSWER MUST BE IN IT (Welton,
    # 2026-10-13), the rule from where-are-you serp_helpers.
    # geocode_city_osm_detail. Nominatim reads a bare two-letter code as a
    # street word: "Orange CT" came back as Orange Court, Plant City FL.
    # Byte-identical in all five booth tools; enforced by
    # tradeshow-healthcheck-homecare/scripts/test_geocode_state_guard.py.
    # `note` (a dict, town_lookup.py) keeps what Nominatim said: the HTTP status and the reply, or the error. Without
    # it this runs exactly as before (Welton 2026-10-30: the lookup threw away whatever it was told).
    s = city.replace(",", " ").strip()
    parts = s.rsplit(None, 1)
    state_full = US_STATE_ABBREVS.get(parts[1].upper()) if len(parts) == 2 else None
    canonical = f"{parts[0]}, {state_full}" if state_full else s
    encoded = urllib.parse.quote(canonical)
    url = (
        f"https://nominatim.openstreetmap.org/search?"
        f"q={encoded}&format=json&limit=5&countrycodes=us&addressdetails=1"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "HealthCheckSERP/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if note is None:
                data = json.loads(resp.read().decode())
            else:
                note.update(service="openstreetmap nominatim", asked=canonical, status=getattr(resp, "status", None))
                text = resp.read().decode()
                note["reply"] = text[:600]
                data = json.loads(text)
            if state_full:
                data = [d for d in data
                        if ((d.get("address") or {}).get("state") or "").lower()
                        == state_full.lower()]
                if not data:
                    print(f"WARNING: no in-state geocode for {city!r}; refusing out-of-state answers")
            data = _town_answers(data)
            if data:
                return float(data[0]["lat"]), float(data[0]["lon"])
    except Exception as e:
        if note is not None:
            note.update(service="openstreetmap nominatim", asked=canonical, status=getattr(e, "code", None),
                        error="%s: %s" % (type(e).__name__, e))
            try:
                note["reply"] = e.read().decode(errors="replace")[:600]
            except Exception:
                pass
    return None


def town_coords(city, note=None):
    # The town a search is run from (Welton 2026-10-30): town_place.resolve,
    # remembered, then Google Places, then geocode_city_osm above exactly as
    # before. geocode_city_osm is looked up by name when it is needed, so a
    # test that stands in for it still reaches it. `note` gets the record.
    import town_place
    town, state = town_place.split_town(city)
    at, rec = town_place.resolve(town, state, osm=lambda text, n: geocode_city_osm(text, note=n))
    if note is not None:
        note.update(rec)
    return at


def run_playwright(business, domain, city, queries):
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

    out = {
        "business": business,
        "domain": domain,
        "city": city,
        "backend": "playwright",
        "queries": [],
        "error": None,
    }

    coords = geocode_city_osm(city)
    uule = generate_uule(city)

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(
                channel="chrome",
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-extensions",
                ],
            )
        except Exception as e:
            out["error"] = f"chrome launch failed: {e}"
            return out

        ctx_opts = {
            "viewport": {"width": 1280, "height": 900},
            "locale": "en-US",
            "timezone_id": "America/New_York",
        }
        if coords:
            ctx_opts["geolocation"] = {"latitude": coords[0], "longitude": coords[1]}
            ctx_opts["permissions"] = ["geolocation"]
        if os.path.exists(COOKIE_FILE):
            ctx_opts["storage_state"] = COOKIE_FILE

        context = browser.new_context(**ctx_opts)
        page = context.new_page()
        page.add_init_script(PLAYWRIGHT_STEALTH_JS)

        try:
            page.goto("https://www.google.com", wait_until="domcontentloaded", timeout=10000)
            for sel in CONSENT_SELECTORS:
                try:
                    btn = page.query_selector(sel)
                    if btn and btn.is_visible():
                        btn.click()
                        page.wait_for_timeout(400)
                        break
                except Exception:
                    continue
        except Exception:
            pass

        for q in queries:
            is_near_me = "near me" in q.lower()
            search_url = (
                f"https://www.google.com/search?"
                f"q={urllib.parse.quote_plus(q)}&gl=us&hl=en&pws=0&nfpr=1&uule={uule}"
            )
            if is_near_me:
                search_url += f"&near={urllib.parse.quote_plus(city)}"

            try:
                page.goto(search_url, wait_until="domcontentloaded", timeout=20000)
            except PlaywrightTimeout:
                pass
            try:
                page.wait_for_selector("div#search, div#rso", timeout=10000)
            except PlaywrightTimeout:
                pass
            page.wait_for_timeout(800)

            content = page.content()
            if any(s in content.lower() for s in
                   ("unusual traffic", "not a robot", "recaptcha")):
                out["queries"].append({"query": q, "error": "google_captcha", "rank": None})
                continue

            html = content
            rank, results = parse_organic_rank_from_html(html, business, domain)
            ads = parse_ads_from_html(html)
            local_pack = parse_local_pack_from_html(html, business)
            out["queries"].append({
                "query": q, "rank": rank, "results": results, "ads": ads,
                **measured.organic_unread(rank, results, domain),
                "local_pack": local_pack,
            })

        try:
            context.storage_state(path=COOKIE_FILE)
        except Exception:
            pass
        try:
            browser.close()
        except Exception:
            pass

    return out


# ----------------------------- entrypoint -----------------------------


def run(business, domain, city, queries, own_cids=(), latlng=None, phones=(), street=""):
    api_key = get_scrapingbee_key()
    if latlng:
        # From a given point only the coordinate search can be asked; the fallbacks search by town name, which would
        # be a different point printed as this one. No key or a failure here is couldn't check, never a town answer.
        if not api_key:
            raise RuntimeError("no search key: cannot search from a given point")
        return run_google_api(business, domain, city, queries, api_key, own_cids, latlng, phones, street)
    if api_key:
        # /api/v1/google is the DOCUMENTED endpoint and the one that works.
        # custom_google (run_scrapingbee) broke 2026-08-17 and is no longer in
        # ScrapingBee's docs. It stays as a fallback only until support
        # confirms its status, then it should be deleted.
        try:
            return run_google_api(business, domain, city, queries, api_key, own_cids, phones=phones, street=street)
        except Exception as e:
            print("Google API path failed: %s" % e, file=sys.stderr)
        try:
            return run_scrapingbee(business, domain, city, queries, api_key)
        except Exception as e:
            print("Legacy custom_google failed: %s" % e, file=sys.stderr)
    return run_playwright(business, domain, city, queries)


def main():
    parser = argparse.ArgumentParser(description="Google SERP rank checker")
    parser.add_argument("--business", required=True)
    parser.add_argument("--domain", default="")
    parser.add_argument("--city", required=True, help="e.g. 'Tampa FL'")
    parser.add_argument("--queries", required=True,
                        help="Pipe-separated list of queries")
    parser.add_argument("--latlng", default="",
                        help="Search from this point ('lat,lng', the prospect's own address) instead of the town's centre")
    parser.add_argument("--phones", default="",
                        help="Comma-separated phone(s) on the prospect's own Google listing (a shared franchise site)")
    parser.add_argument("--street", default="",
                        help="The street address on the prospect's own Google listing (a shared franchise site)")
    parser.add_argument("--cids", default="",
                        help="Comma-separated place ids (cid) of the prospect's own Google listing")
    args = parser.parse_args()

    queries = [q.strip() for q in args.queries.split("|") if q.strip()]
    result = run(args.business, args.domain, args.city, queries,
                 [c for c in args.cids.split(",") if c.strip()],
                 tuple(float(x) for x in args.latlng.split(",")) if args.latlng.strip() else None,
                 [p for p in args.phones.split(",") if p.strip()], args.street)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
