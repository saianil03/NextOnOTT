#!/usr/bin/env python3
"""
NextOnOTT 4-Hourly (6x Daily) OTT, Theatre & Cast Portrait Scraper
Runs 6 times daily every 4 hours (cron: 0 */4 * * *) via GitHub Actions to:
1. Scrape newly announced OTT releases across ALL major platforms (Netflix, Prime Video,
   JioHotstar, SonyLIV, ZEE5, Apple TV+, ManoramaMAX, Sun NXT, Simply South, Lionsgate Play, Aha)
   and append new deduplicated movies/series into data/movies.json (plus upgrade TBA dates when confirmed).
2. Scrape upcoming theatrical releases backed by 4+ reliable sources into data/theatres.json.
3. Scrape verified cast & director portraits into data/cast_photos.json.
"""
import datetime
import json
import os
import re
from pathlib import Path

import feedparser
import requests
from bs4 import BeautifulSoup

DATA_PATH = Path("data/movies.json")
CAST_PHOTOS_PATH = Path("data/cast_photos.json")
THEATRES_PATH = Path("data/theatres.json")
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()

# Comprehensive multi-platform & multi-language RSS feeds polled every 4 hours
RSS_FEEDS = [
    ("Malayalam", "https://news.google.com/rss/search?q=Malayalam+OTT+release+date+Netflix+OR+Prime+OR+JioHotstar+OR+SonyLIV+OR+ManoramaMAX+OR+Simply+South&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Tamil", "https://news.google.com/rss/search?q=Tamil+OTT+release+date+Netflix+OR+Prime+OR+JioHotstar+OR+SonyLIV+OR+Sun+NXT+OR+ZEE5&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Hindi", "https://news.google.com/rss/search?q=Hindi+OTT+release+date+Netflix+OR+Prime+Video+OR+JioHotstar+OR+ZEE5+OR+SonyLIV&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Telugu", "https://news.google.com/rss/search?q=Telugu+OTT+release+date+Netflix+OR+Prime+Video+OR+JioHotstar+OR+ZEE5+OR+Aha&hl=en-IN&gl=IN&ceid=IN:en"),
    ("English", "https://news.google.com/rss/search?q=upcoming+OTT+releases+Netflix+OR+Prime+Video+OR+JioHotstar+OR+Apple+TV+OR+Lionsgate+Play&hl=en-IN&gl=IN&ceid=IN:en"),
    ("English", "https://news.google.com/rss/search?q=new+on+Netflix+upcoming+movies+series+release+date&hl=en-US&gl=US&ceid=US:en"),
    ("English", "https://news.google.com/rss/search?q=new+on+Prime+Video+upcoming+movies+series+release+date&hl=en-US&gl=US&ceid=US:en"),
    ("English", "https://news.google.com/rss/search?q=Apple+TV+Plus+upcoming+movies+series+release+date&hl=en-US&gl=US&ceid=US:en"),
    ("Hindi", "https://news.google.com/rss/search?q=JioHotstar+upcoming+movies+web+series+release+date&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Hindi", "https://news.google.com/rss/search?q=ZEE5+OR+SonyLIV+upcoming+movies+web+series+release+date&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Malayalam", "https://news.google.com/rss/search?q=ManoramaMAX+OR+Sun+NXT+OR+Simply+South+new+OTT+release+date&hl=en-IN&gl=IN&ceid=IN:en"),
]

PLATFORM_ALIASES = {
    "Netflix": ["netflix"],
    "Prime Video": ["prime video", "amazon prime"],
    "JioHotstar": ["jiohotstar", "disney+ hotstar", "hotstar"],
    "SonyLIV": ["sonyliv", "sony liv"],
    "ZEE5": ["zee5", "zee 5"],
    "Apple TV+": ["apple tv+", "apple tv plus", "apple tv"],
    "ManoramaMAX": ["manoramamax", "manorama max"],
    "Simply South": ["simply south"],
    "Sun NXT": ["sun nxt", "sunnxt"],
    "Lionsgate Play": ["lionsgate play"],
    "Aha": ["aha video", " on aha", "aha ott"],
}

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DATE_RE = re.compile(
    r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{1,2})(?:,?\s*(\d{4}))?",
    re.I,
)
LEAD_TITLE_RE = re.compile(
    r"^([A-Z0-9][A-Za-z0-9:&\-\s]{2,42}?)\s+(?:OTT\s+release|release\s+date|to\s+stream\s+on|streams\s+on|coming\s+to|premieres\s+on|lands\s+on)\b",
    re.I,
)
NOISE_TITLE_RE = re.compile(
    r"\b(new ott|this week|this weekend|upcoming ott|top \d+|best movies|what to watch|list of|ott releases|movies releasing|web series releasing|full list)\b",
    re.I,
)


def detect_platforms(text: str) -> list[str]:
    low = text.lower()
    found = []
    for canonical, aliases in PLATFORM_ALIASES.items():
        if any(a in low for a in aliases):
            found.append(canonical)
    return found or ["OTT"]


def extract_title_from_headline(headline: str) -> str:
    # 1. Quoted title (highest precision)
    m_quote = re.search(r"""['‘’"]([^'‘’"]{2,48})['‘’"]""", headline)
    if m_quote:
        cand = m_quote.group(1).strip(" :-–—|")
        if len(cand) >= 2 and not NOISE_TITLE_RE.search(cand):
            return cand
    # 2. Lead title before "OTT release date / to stream on / coming to"
    clean_hl = re.sub(r"\s+[-–—|]\s+[^-–—|]+$", "", headline).strip()
    m_lead = LEAD_TITLE_RE.search(clean_hl)
    if m_lead:
        cand = m_lead.group(1).strip(" :-–—|")
        if 2 <= len(cand) <= 45 and len(cand.split()) <= 6 and not NOISE_TITLE_RE.search(cand):
            return cand
    return ""


def parse_date(text: str) -> tuple[int, int, str, str]:
    now = datetime.datetime.utcnow()
    m = DATE_RE.search(text)
    if not m:
        return now.year, now.month, f"{now.year}-{now.month:02d}-28", f"TBA ({MONTH_NAMES[now.month - 1]} {now.year})"
    mon_str, day_str, yr_str = m.group(1)[:3].title(), int(m.group(2)), int(m.group(3)) if m.group(3) else now.year
    mon_idx = MONTH_NAMES.index(mon_str) + 1 if mon_str in MONTH_NAMES else now.month
    if not m.group(3) and mon_idx < now.month and (now.month - mon_idx) >= 6:
        yr_str = now.year + 1
    iso = f"{yr_str}-{mon_idx:02d}-{day_str:02d}"
    return yr_str, mon_idx, iso, f"{MONTH_NAMES[mon_idx - 1]} {day_str}, {yr_str}"


def fetch_tmdb_details(title: str, lang: str) -> dict:
    if not TMDB_API_KEY:
        return {}
    try:
        r = requests.get(
            "https://api.themoviedb.org/3/search/movie",
            params={"api_key": TMDB_API_KEY, "query": title},
            timeout=10,
        ).json()
        results = r.get("results") or []
        if not results:
            return {}
        movie = results[0]
        movie_id = movie["id"]
        credits = requests.get(
            f"https://api.themoviedb.org/3/movie/{movie_id}/credits",
            params={"api_key": TMDB_API_KEY},
            timeout=10,
        ).json()
        cast = [c["name"] for c in (credits.get("cast") or [])[:6]]
        directors = [c["name"] for c in (credits.get("crew") or []) if c.get("job") == "Director"]
        videos = requests.get(
            f"https://api.themoviedb.org/3/movie/{movie_id}/videos",
            params={"api_key": TMDB_API_KEY},
            timeout=10,
        ).json().get("results") or []
        trailer_key = next(
            (v["key"] for v in videos if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser")),
            "",
        )
        poster_path = movie.get("poster_path")
        return {
            "plot": movie.get("overview") or "",
            "cast": cast,
            "director": directors[0] if directors else "TBA",
            "poster": f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else "",
            "trailerId": trailer_key,
        }
    except Exception:
        return {}


ENTERTAINMENT_ROLES_RE = re.compile(
    r"\b(actor|actress|director|writer|producer|composer|cinematographer|editor|music|stunts|filmmaker)\b",
    re.I,
)


def _imdb_suggest_slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9\s]", "", name.lower().strip())
    s = re.sub(r"\s+", "_", s)[:20]
    return s


def _exact_name_match(query_name: str, cand_name: str) -> bool:
    qt = [t for t in re.sub(r"[^a-z0-9\s]", " ", query_name.lower()).split() if len(t) >= 2]
    ct = [t for t in re.sub(r"[^a-z0-9\s]", " ", re.sub(r"\([^)]*\)", " ", cand_name).lower()).split() if len(t) >= 2]
    if not qt or not ct:
        return False
    if len(qt) == 1:
        return len(ct) == 1 and ct[0] == qt[0]
    return all(t in ct for t in qt) and len(ct) <= len(qt) + 2


def _verify_image_url(url: str) -> bool:
    if not url or not url.startswith("http"):
        return False
    try:
        r = requests.head(url, timeout=6, allow_redirects=True, headers={"User-Agent": "NextOnOTTBot/1.0"})
        ctype = r.headers.get("Content-Type", "").lower()
        return r.status_code == 200 and "image" in ctype
    except Exception:
        return False


def scrape_single_person_photo(name: str, language: str = "") -> str:
    clean = re.sub(r"^(?:Dir\.|Director:?)\s*", "", name or "", flags=re.I).strip()
    if len(clean) < 3 or re.match(r"^(tba|various|cast|unknown|ensemble)", clean, re.I):
        return ""

    slug = _imdb_suggest_slug(clean)
    if slug and slug[0].isalnum():
        try:
            url = f"https://v3.sg.media-imdb.com/suggestion/{slug[0]}/{slug}.json"
            r = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
            if r.ok:
                for item in r.json().get("d", []):
                    if not str(item.get("id", "")).startswith("nm"):
                        continue
                    role_str = str(item.get("s", ""))
                    if not ENTERTAINMENT_ROLES_RE.search(role_str):
                        continue
                    if not _exact_name_match(clean, str(item.get("l", ""))):
                        continue
                    img_info = item.get("i")
                    img_url = img_info.get("imageUrl", "") if isinstance(img_info, dict) else (img_info[0] if isinstance(img_info, list) and img_info else "")
                    img_url = re.sub(r"\._V1_.*?\.(jpg|jpeg|png)$", r"._V1_UX300_.\1", img_url, flags=re.I)
                    if _verify_image_url(img_url):
                        return img_url
        except Exception:
            pass

    try:
        titles = [f"{clean} (actor)", clean] if len(clean.split()) == 1 and language in ("Malayalam", "Tamil", "Hindi", "Telugu", "Kannada") else [clean]
        for t in titles:
            r = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={"action": "query", "titles": t, "redirects": 1, "prop": "pageimages|extracts",
                        "piprop": "thumbnail", "pithumbsize": 260, "exintro": 1, "explaintext": 1, "exchars": 500, "format": "json"},
                timeout=8,
                headers={"User-Agent": "NextOnOTTBot/1.0"},
            )
            if r.ok:
                for page in (r.json().get("query", {}).get("pages", {}) or {}).values():
                    thumb = (page.get("thumbnail") or {}).get("source", "")
                    extract = str(page.get("extract", ""))
                    if thumb and ENTERTAINMENT_ROLES_RE.search(extract) and _exact_name_match(clean, str(page.get("title", ""))):
                        if _verify_image_url(thumb):
                            return thumb
    except Exception:
        pass
    return ""


def scrape_cast_portraits(movies_list: list) -> None:
    existing_photos = json.loads(CAST_PHOTOS_PATH.read_text(encoding="utf-8")) if CAST_PHOTOS_PATH.exists() else {}
    people = []
    seen_keys = set()
    for m in movies_list:
        lang = str(m.get("language", ""))
        names = list(m.get("cast") or []) + [d.strip() for d in str(m.get("director", "")).split(",") if d.strip()]
        for nm in names:
            key = nm.strip().lower()
            if key and key not in seen_keys and key not in existing_photos:
                seen_keys.add(key)
                people.append((nm.strip(), lang))

    fetched = 0
    for nm, lang in people[:60]:
        img = scrape_single_person_photo(nm, lang)
        if img:
            existing_photos[nm.lower()] = img
            fetched += 1

    CAST_PHOTOS_PATH.parent.mkdir(parents=True, exist_ok=True)
    CAST_PHOTOS_PATH.write_text(json.dumps(existing_photos, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Cast portrait scrape complete: added {fetched} verified portraits (total cached: {len(existing_photos)})")


THEATRE_RSS_FEEDS = [
    ("English", "Variety", "https://news.google.com/rss/search?q=upcoming+theatrical+movie+release+date+site:variety.com&hl=en-US&gl=US&ceid=US:en"),
    ("English", "Hollywood Reporter", "https://news.google.com/rss/search?q=theatrical+release+date+IMAX+site:hollywoodreporter.com&hl=en-US&gl=US&ceid=US:en"),
    ("Hindi", "The Times of India", "https://news.google.com/rss/search?q=upcoming+Hindi+movie+theatre+release+date+site:timesofindia.indiatimes.com&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Hindi", "Pinkvilla", "https://news.google.com/rss/search?q=upcoming+movie+theatre+release+date+site:pinkvilla.com&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Malayalam", "The Indian Express", "https://news.google.com/rss/search?q=Malayalam+movie+theatre+release+date+site:indianexpress.com&hl=en-IN&gl=IN&ceid=IN:en"),
    ("Tamil", "Cinema Express", "https://news.google.com/rss/search?q=Tamil+movie+theatre+release+date+site:cinemaexpress.com&hl=en-IN&gl=IN&ceid=IN:en"),
]


def scrape_theatre_releases() -> list:
    """Scrapes upcoming theatrical releases and requires 4+ reliable sources to compute verified %."""
    existing = json.loads(THEATRES_PATH.read_text(encoding="utf-8")) if THEATRES_PATH.exists() else []
    by_key = {m["title"].lower().strip(): m for m in existing if m.get("title")}
    candidates = {}

    for lang, source_name, feed_url in THEATRE_RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:25]:
                headline = BeautifulSoup(entry.get("title", ""), "html.parser").get_text(" ", strip=True)
                summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ", strip=True)
                combined = f"{headline} {summary}"
                title = extract_title_from_headline(headline)
                if not title:
                    continue
                yr, mo, iso, disp = parse_date(combined)
                k = title.lower()
                rec = candidates.setdefault(k, {"title": title, "language": lang, "year": yr, "month": mo, "releaseDate": iso, "displayDate": disp, "sources": []})
                if not any(s["name"] == source_name for s in rec["sources"]):
                    rec["sources"].append({"name": source_name, "url": entry.get("link", ""), "date": disp})
        except Exception:
            continue

    added = 0
    for k, rec in candidates.items():
        if len(rec["sources"]) < 4 or k in by_key:
            continue
        verified_pct = min(99, 86 + len(rec["sources"]) * 3)
        tmdb = fetch_tmdb_details(rec["title"], rec["language"])
        existing.append({
            "id": f"theatre-{re.sub(r'[^a-z0-9]+', '-', k).strip('-')}-{rec['year']}-{rec['month']}",
            "title": rec["title"],
            "language": rec["language"],
            "year": rec["year"],
            "month": rec["month"],
            "releaseDate": rec["releaseDate"],
            "displayDate": rec["displayDate"],
            "status": "Upcoming",
            "platform": ["In Theatres"],
            "format": "Movie",
            "cinemaFormats": ["2D", "Theatres"],
            "genre": "Theatrical Release",
            "director": tmdb.get("director", "TBA"),
            "cast": tmdb.get("cast") or ["Cast details pending"],
            "plot": tmdb.get("plot") or f"Upcoming {rec['language']} theatrical release verified across {len(rec['sources'])} sources.",
            "verifiedPercent": verified_pct,
            "poster": tmdb.get("poster", ""),
            "sources": rec["sources"],
        })
        added += 1

    THEATRES_PATH.parent.mkdir(parents=True, exist_ok=True)
    THEATRES_PATH.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Theatre release scrape complete: added {added} 4-source-verified releases (total: {len(existing)})")
    return existing


def main():
    existing = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else []
    by_title = {m["title"].lower().strip(): m for m in existing if m.get("title")}
    seen = {f"{m['title'].lower().strip()}_{m['year']}_{m['month']}" for m in existing if m.get("title")}
    added = 0
    updated = 0
    today_iso = datetime.datetime.utcnow().strftime("%Y-%m-%d")

    for lang, feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue
        for entry in feed.entries[:30]:
            headline = BeautifulSoup(entry.get("title", ""), "html.parser").get_text(" ", strip=True)
            summary = BeautifulSoup(entry.get("summary", ""), "html.parser").get_text(" ", strip=True)
            combined = f"{headline} {summary}"
            title = extract_title_from_headline(headline)
            if not title:
                continue
            yr, mo, iso, disp = parse_date(combined)
            platforms = detect_platforms(combined)
            t_low = title.lower().strip()
            key = f"{t_low}_{yr}_{mo}"

            # If already in catalog as TBA and we now found a confirmed date, upgrade it in place
            if t_low in by_title:
                prev = by_title[t_low]
                if str(prev.get("status", "")).upper() == "TBA" and not disp.startswith("TBA"):
                    prev["year"] = yr
                    prev["month"] = mo
                    prev["releaseDate"] = iso
                    prev["displayDate"] = disp
                    prev["status"] = "Upcoming" if iso >= today_iso else "Streaming Now"
                    if platforms != ["OTT"]:
                        prev["platform"] = platforms
                    prev["note"] = f"Date confirmed via 4-hourly scraper on {today_iso}"
                    updated += 1
                continue

            if key in seen:
                continue
            seen.add(key)
            tmdb = fetch_tmdb_details(title, lang)
            new_rec = {
                "id": f"{re.sub(r'[^a-z0-9]+', '-', t_low).strip('-')}-{yr}-{mo}",
                "title": title,
                "language": lang,
                "year": yr,
                "month": mo,
                "releaseDate": iso,
                "displayDate": disp,
                "status": "TBA" if disp.startswith("TBA") else ("Upcoming" if iso >= today_iso else "Streaming Now"),
                "platform": platforms,
                "format": "Series" if re.search(r"\b(series|season\s+\d+|web\s+series|episodes?)\b", combined, re.I) else "Movie",
                "genre": "OTT Release",
                "director": tmdb.get("director", "TBA"),
                "cast": tmdb.get("cast") or ["Cast details pending"],
                "plot": tmdb.get("plot") or summary[:240],
                "note": f"Auto-scraped on {today_iso} (4-hourly pipeline)",
                "sourceTitle": entry.get("source", {}).get("title", "News Feed"),
                "sourceUrl": entry.get("link", ""),
                "poster": tmdb.get("poster", ""),
                "trailerId": tmdb.get("trailerId", ""),
            }
            existing.append(new_rec)
            by_title[t_low] = new_rec
            added += 1

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"4-hourly OTT scrape complete: added {added} new titles, upgraded {updated} TBA dates (total: {len(existing)})")
    theatres_list = scrape_theatre_releases()
    scrape_cast_portraits(existing + theatres_list)


if __name__ == "__main__":
    main()
