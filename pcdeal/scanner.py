import base64
import csv
import html
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from urllib.parse import parse_qs, quote_plus, unquote, urlparse, urlunparse

import requests
import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "listings.sqlite3"
OUT = ROOT / "output" / "latest.html"
LOG = ROOT / "output" / "scanner.log"

VERDICTS = (
    "EXCELLENT DEAL",
    "GOOD DEAL",
    "FAIR PRICE",
    "OVERPRICED",
    "SUSPICIOUS",
    "NEEDS VERIFICATION",
)
MARKETPLACES = {
    "skelbiu.lt": "Lithuania",
    "vinted.lt": "Lithuania",
    "ss.lv": "Latvia",
    "osta.ee": "Estonia",
    "olx.pl": "Poland",
}
EXCHANGE_RATES_EUR = {"EUR": 1.0, "PLN": 0.232, "USD": 0.92}
MIN_COMPARABLES = 3

_MODEL_PATTERNS = [
    # Keep model variants ordered from most to least specific.
    r"RTX\s?5090", r"RTX\s?5080", r"RTX\s?5070\s?Ti", r"RTX\s?5070",
    r"RTX\s?5060\s?Ti", r"RTX\s?5060", r"RTX\s?4090", r"RTX\s?4080\s?Super",
    r"RTX\s?4080", r"RTX\s?4070\s?Ti\s?Super", r"RTX\s?4070\s?Ti",
    r"RTX\s?4070\s?Super", r"RTX\s?4070", r"RTX\s?4060\s?Ti", r"RTX\s?4060",
    r"RTX\s?3090\s?Ti", r"RTX\s?3090", r"RTX\s?3080\s?Ti", r"RTX\s?3080",
    r"RTX\s?3070\s?Ti", r"RTX\s?3070", r"RTX\s?3060\s?Ti", r"RTX\s?3060",
    r"RTX\s?2080\s?Ti", r"RTX\s?2080\s?Super", r"RTX\s?2080",
    r"RTX\s?2070\s?Super", r"RTX\s?2070", r"RTX\s?2060\s?Super", r"RTX\s?2060",
    r"GTX\s?1660\s?Ti", r"GTX\s?1660\s?Super", r"GTX\s?1660", r"GTX\s?1650\s?Super", r"GTX\s?1650",
    r"RTX\s?A6000", r"RTX\s?A5000", r"RTX\s?A4000",
    r"RX\s?7900\s?XTX", r"RX\s?7900\s?XT", r"RX\s?7800\s?XT",
    r"RX\s?7700\s?XT", r"RX\s?7600\s?XT", r"RX\s?7600",
    r"RX\s?6950\s?XT", r"RX\s?6900\s?XT", r"RX\s?6800\s?XT", r"RX\s?6800",
    r"RX\s?6750\s?XT", r"RX\s?6700\s?XT", r"RX\s?6600\s?XT", r"RX\s?6600",
    r"RX\s?6500\s?XT", r"RX\s?5700\s?XT",
    r"RX\s?5600\s?XT", r"RX\s?5500\s?XT", r"RX\s?6950", r"RX\s?6850\s?XT",
    r"RX\s?6650\s?XT", r"RX\s?6400", r"RX\s?6300", r"RX\s?580", r"RX\s?570",
    r"RX\s?560", r"RX\s?550",
    r"Ryzen\s?Threadripper\s?PRO?\s?\d{4}WX",
    r"Ryzen\s?9\s?9950X3D", r"Ryzen\s?9\s?9950X", r"Ryzen\s?9\s?9900X",
    r"Ryzen\s?7\s?9800X3D", r"Ryzen\s?7\s?9700X", r"Ryzen\s?5\s?9600X",
    r"Ryzen\s?9\s?7950X3D", r"Ryzen\s?9\s?7950X", r"Ryzen\s?9\s?7900X3D",
    r"Ryzen\s?9\s?7900X", r"Ryzen\s?9\s?7900", r"Ryzen\s?7\s?7800X3D",
    r"Ryzen\s?7\s?7700X", r"Ryzen\s?7\s?7700", r"Ryzen\s?5\s?7600X",
    r"Ryzen\s?5\s?7600", r"Ryzen\s?5\s?7500F", r"Ryzen\s?9\s?5950X",
    r"Ryzen\s?9\s?5900X", r"Ryzen\s?7\s?5800X3D", r"Ryzen\s?7\s?5700X3D",
    r"Ryzen\s?7\s?5700X", r"Ryzen\s?5\s?5600X", r"Ryzen\s?5\s?5600",
    r"Ryzen\s?7\s?3700X",
    r"Core\s?Ultra\s?9\s?285K", r"Core\s?Ultra\s?7\s?265K",
    r"Core\s?i9[- ]?14900K[F]?", r"Core\s?i7[- ]?14700K[F]?",
    r"Core\s?i9[- ]?13900K[F]?", r"Core\s?i7[- ]?13700K[F]?",
    r"Core\s?i5[- ]?14600K[F]?", r"Core\s?i7[- ]?12700K[F]?",
    r"EPYC\s?9654", r"EPYC\s?9754", r"EPYC\s?9554", r"EPYC\s?9454",
    r"EPYC\s?7\d{2,3}[A-Z]?", r"Xeon\s?Gold\s?\d{4}[A-Z]?",
    r"Xeon\s?Silver\s?\d{4}[A-Z]?", r"Xeon\s?Platinum\s?\d{4}[A-Z]?",
    r"Xeon\s?Bronze\s?\d{4}[A-Z]?", r"Xeon\s?E-\d{4}[A-Z]?",
    # Exact SKU families cover mainstream CPUs beyond the curated recent models above.
    r"Core\s?Ultra\s?[579]\s?\d{3}[A-Z]{0,3}",
    r"Core\s?i[3579][- ]?\d{4,5}[A-Z]{0,3}",
    r"Ryzen\s?[3579]\s?\d{4}[A-Z]{0,3}",
    r"Threadripper\s?(?:PRO\s?)?\d{4}[A-Z]{0,3}",
    r"EPYC\s?[79]\d{3}[A-Z]?",
    r"Xeon\s?W-?\d{4,5}[A-Z]?",
]
_COMPILED_MODELS = [re.compile(pattern, re.I) for pattern in _MODEL_PATTERNS]


def norm_model(text):
    """Return a model key only when a specific, comparable model is recognized."""
    text = (text or "").replace("_", " ")
    for pattern in _COMPILED_MODELS:
        match = pattern.search(text)
        if match:
            return re.sub(r"\s+", " ", match.group(0)).upper()

    memory = re.search(
        r"\b(ECC\s+)?DDR([45])(?:\s+ECC)?\b.{0,30}?\b(16|32|48|64|96|128|256)\s?GB\b"
        r"(?:.{0,15}?\b(\d{4,5})\s?MHz\b)?",
        text,
        re.I,
    )
    if memory:
        ecc = "ECC " if memory.group(1) or re.search(r"\bECC\b", memory.group(0), re.I) else ""
        speed = f" {memory.group(4)}MHZ" if memory.group(4) else ""
        return f"{ecc}DDR{memory.group(2)} {memory.group(3)}GB{speed}".upper()
    return ""


def _number(raw):
    raw = re.sub(r"[\s\u00a0]", "", raw)
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".") if raw.rfind(",") > raw.rfind(".") else raw.replace(",", "")
    elif "," in raw:
        parts = raw.split(",")
        raw = "".join(parts) if len(parts[-1]) == 3 else ".".join(parts)
    elif "." in raw:
        parts = raw.split(".")
        if len(parts[-1]) == 3:
            raw = "".join(parts)
    try:
        amount = float(raw)
        return amount if 5 <= amount <= 100000 else None
    except ValueError:
        return None


def parse_price(text):
    """Extract the first explicitly currency-marked amount; return amount and currency."""
    patterns = [
        (r"€\s*([\d][\d\s.,\u00a0]*)", "EUR"),
        (r"([\d][\d\s.,\u00a0]*)\s*€", "EUR"),
        (r"(?:PLN|zł)\s*([\d][\d\s.,\u00a0]*)", "PLN"),
        (r"([\d][\d\s.,\u00a0]*)\s*(?:PLN|zł)", "PLN"),
        (r"([\d][\d\s.,\u00a0]*)\s*EUR\b", "EUR"),
        (r"\$\s*([\d][\d\s.,\u00a0]*)", "USD"),
    ]
    for expression, currency in patterns:
        match = re.search(expression, text or "", re.I)
        if match:
            amount = _number(match.group(1))
            if amount is not None:
                return round(amount, 2), currency
    return None, None


def to_eur(amount, currency, cfg=None):
    if amount is None or not currency:
        return None
    rates = dict(EXCHANGE_RATES_EUR)
    rates.update((cfg or {}).get("currencies", {}))
    try:
        rate = float(rates[currency.upper()])
        return round(float(amount) * rate, 2) if rate > 0 else None
    except (KeyError, TypeError, ValueError):
        return None


def unwrap_bing_url(href):
    """Decode Bing click-through links without treating the search host as a listing."""
    if not isinstance(href, str) or len(href) > 16384:
        return ""
    current = href.strip()
    for _ in range(3):
        try:
            parsed = urlparse(current)
        except ValueError:
            return ""
        host = (parsed.hostname or "").lower()
        if host not in {"bing.com", "www.bing.com"}:
            return current
        params = parse_qs(parsed.query)
        target = (params.get("u") or params.get("url") or [""])[0]
        target = unquote(target)
        if target.startswith("a1"):
            token = target[2:]
            try:
                token += "=" * (-len(token) % 4)
                decoded = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
            except (ValueError, UnicodeError):
                return ""
            if not decoded.startswith(("http://", "https://")):
                return ""
            current = decoded
        elif target.startswith(("http://", "https://")):
            current = target
        else:
            return ""
    return current


def _marketplace_for_host(host):
    host = host.lower().removeprefix("www.")
    return MARKETPLACES.get(host)


def is_item_url(url):
    """Accept only known direct listing URL shapes on the five supported marketplaces."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password:
            return False
        domain = host.removeprefix("www.")
        if domain not in MARKETPLACES or host not in {domain, "www." + domain}:
            return False
        path = unquote(parsed.path).lower().rstrip("/")
        if not path or re.search(r"/(?:search|catalog|category|categories|list|all)(?:/|$)", path):
            return False
        if domain == "skelbiu.lt":
            return bool(re.fullmatch(r"/skelbimai/[^/]+-\d{5,}\.html", path))
        if domain == "vinted.lt":
            return bool(re.fullmatch(r"/items/\d{6,}(?:-[^/]+)?", path))
        if domain == "ss.lv":
            return bool(re.fullmatch(r"/msg/(?:[^/]+/){2,5}[^/]+-\d{5,}\.html", path))
        if domain == "olx.pl":
            return bool(re.fullmatch(r"/d/oferta/[^/]+-id[a-z0-9]+\.html", path))
        if domain == "osta.ee":
            return bool(
                re.fullmatch(r"/(?:item/)?[^/]*\d{6,}(?:\.html)?", path)
                and len(path.strip("/")) > 6
            )
    except (TypeError, ValueError):
        return False
    return False


def _canonical_listing_url(url):
    url = unwrap_bing_url(url)
    if not is_item_url(url):
        return ""
    parsed = urlparse(url)
    return urlunparse(("https", parsed.netloc.lower(), parsed.path, "", "", ""))


def search_bing(query, cfg):
    """Discover results, returning only validated direct listing URLs."""
    query_text = query.get("query", "") if isinstance(query, dict) else str(query)
    url = "https://www.bing.com/search?q=" + quote_plus(query_text)
    url += "&count=" + str(int(cfg.get("max_results_per_query", 20)))
    response = requests.get(
        url,
        headers={
            "User-Agent": cfg.get("user_agent", "Mozilla/5.0"),
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=cfg.get("request_timeout_seconds", 20),
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    found, seen = [], set()
    for result in soup.select("li.b_algo"):
        anchor = result.select_one("h2 a")
        if not anchor or not anchor.get("href"):
            continue
        listing_url = _canonical_listing_url(anchor["href"])
        if not listing_url or listing_url in seen:
            continue
        seen.add(listing_url)
        title = anchor.get_text(" ", strip=True)
        snippet_element = result.select_one(".b_caption p") or result.select_one("p")
        snippet = snippet_element.get_text(" ", strip=True) if snippet_element else ""
        amount, currency = parse_price(title + " " + snippet)
        found.append({
            "url": listing_url,
            "title": title,
            "snippet": snippet,
            "price": amount,
            "currency": currency,
            "source": urlparse(listing_url).hostname.removeprefix("www."),
        })
    return found


def _condition(text):
    text = (text or "").lower()
    if re.search(r"\b(?:brand new|new item|new condition|naujas|nauja|jauns|jauna|nowy|nowa)\b", text):
        return "New"
    if re.search(r"\b(?:used|second.hand|pre.owned|naudotas|naudota|lietotas|lietota|lietots|lietota|używany|używana)\b", text):
        return "Used"
    return "Unknown"


def _age_days(soup, text):
    for tag in soup.select("time[datetime]"):
        value = tag.get("datetime", "")
        try:
            posted = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if posted.tzinfo is None:
                posted = posted.replace(tzinfo=timezone.utc)
            return max(0, (datetime.now(timezone.utc) - posted.astimezone(timezone.utc)).days)
        except ValueError:
            continue
    relative = re.search(r"\b(\d{1,3})\s+(?:days?|d\.|dien(?:a|as|ų)|dni)\s+(?:ago|old|prieš|temu)\b", text or "", re.I)
    return int(relative.group(1)) if relative else None


def page_details(item, cfg):
    """Enrich a validated result; return None only when the listing is demonstrably gone."""
    if not is_item_url(item.get("url", "")):
        return None
    try:
        response = requests.get(
            item["url"],
            headers={"User-Agent": cfg.get("user_agent", "Mozilla/5.0")},
            timeout=cfg.get("request_timeout_seconds", 20),
        )
        if response.status_code in {404, 410}:
            return None
        final_url = getattr(response, "url", item["url"])
        if final_url and not is_item_url(final_url):
            return None
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        heading = soup.find("h1")
        title_tag = soup.title
        title = (
            heading.get_text(" ", strip=True) if heading
            else title_tag.get_text(" ", strip=True) if title_tag
            else item.get("title", "")
        )
        text = soup.get_text(" ", strip=True)[:16000]
        search_snippet = item.get("snippet", "")
        description_tag = soup.select_one('meta[property="og:description"], meta[name="description"]')
        metadata_description = description_tag.get("content", "") if description_tag else ""
        item["title"] = title[:250] if title else item.get("title", "")
        if not item.get("price"):
            price_tag = soup.select_one(
                '[itemprop="price"], meta[property="product:price:amount"], meta[property="og:price:amount"]'
            )
            currency_tag = soup.select_one(
                '[itemprop="priceCurrency"], meta[property="product:price:currency"], meta[property="og:price:currency"]'
            )
            price_text = ""
            if price_tag:
                price_text = price_tag.get("content") or price_tag.get_text(" ", strip=True)
            if currency_tag:
                currency_text = currency_tag.get("content") or currency_tag.get_text(" ", strip=True)
                price_text = f"{price_text} {currency_text}"
            amount, currency = parse_price(price_text)
            if amount is not None:
                item["price"], item["currency"] = amount, currency
        item["snippet"] = (search_snippet + " " + metadata_description).strip()
        condition_element = soup.find(attrs={"itemprop": re.compile(r"itemCondition", re.I)})
        condition_value = ""
        if condition_element:
            condition_value = condition_element.get("content") or condition_element.get_text(" ", strip=True)
            if "usedcondition" in condition_value.lower():
                condition_value = "used"
            elif "newcondition" in condition_value.lower():
                condition_value = "new"
        detected_condition = _condition(item["title"] + " " + search_snippet + " " + condition_value)
        item["condition"] = (
            detected_condition if detected_condition != "Unknown"
            else item.get("condition", "Unknown")
        )
        item["age_days"] = _age_days(soup, text)
        if re.search(r"\b(?:sold|removed|not available|parduotas|parduota|pārdots|pārdota|sprzedane|zakończone)\b", text, re.I):
            return None
        item["availability"] = "Listing page reachable"
    except requests.RequestException as error:
        item["condition"] = item.get("condition", "Unknown")
        item["availability"] = f"Page could not be verified ({type(error).__name__})"
    item["model"] = norm_model(item.get("title", "") + " " + item.get("snippet", ""))
    host = urlparse(item["url"]).hostname or ""
    item["source"] = host.removeprefix("www.")
    item["marketplace"] = item["source"]
    item["country"] = _marketplace_for_host(host)
    return item


def load_benchmarks(cfg=None):
    benchmarks = {}
    path = ROOT / "benchmarks.csv"
    if not path.exists():
        return benchmarks
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(line for line in stream if not line.lstrip().startswith("#"))
        for row in reader:
            model = (row.get("model") or "").strip().upper()
            currency = (row.get("currency") or "EUR").strip().upper()
            try:
                amount = float(row["reference_price"])
                normalized = to_eur(amount, currency, cfg)
                condition = (row.get("condition") or "").strip().title()
            except (KeyError, TypeError, ValueError):
                continue
            if model and normalized is not None and condition in {"New", "Used"}:
                benchmarks[(model, condition)] = normalized
    return benchmarks


def verdicts(items, cfg=None):
    """Rate only exact-model, same-condition EUR comparisons with adequate evidence."""
    cfg = cfg or {}
    groups = {}
    for item in items:
        model = item.get("model")
        condition = item.get("condition", "Unknown")
        if model and condition in {"New", "Used"} and item.get("price_eur") is not None:
            groups.setdefault((model, condition), []).append(item)

    benchmarks = load_benchmarks(cfg)
    for item in items:
        item.pop("reference_eur", None)
        model = item.get("model")
        condition = item.get("condition", "Unknown")
        price = item.get("price_eur")
        if not model or condition not in {"New", "Used"} or price is None:
            item["verdict"] = "NEEDS VERIFICATION"
            continue

        peers = [
            peer for peer in groups.get((model, condition), [])
            if peer.get("url") != item.get("url") and peer.get("price_eur") is not None
        ]
        reference = benchmarks.get((model, condition))
        source = "user benchmark"
        if reference is None:
            marketplaces = {peer.get("marketplace") or peer.get("source") for peer in peers}
            marketplaces.discard(None)
            if len(peers) < int(cfg.get("min_comparables", MIN_COMPARABLES)) or len(marketplaces) < 2:
                item["verdict"] = "NEEDS VERIFICATION"
                item["comparison_note"] = "Insufficient exact-model, same-condition marketplace comparables"
                continue
            reference = median(peer["price_eur"] for peer in peers)
            source = f"{len(peers)} comparables across {len(marketplaces)} marketplaces"

        age_days = item.get("age_days")
        if age_days is not None and age_days > int(cfg.get("max_listing_age_days", 90)):
            item["verdict"] = "NEEDS VERIFICATION"
            item["comparison_note"] = "Listing is stale; verify availability"
            continue
        ratio = price / reference if reference else 0
        item["reference_eur"] = round(reference, 2)
        item["reference_source"] = source
        if ratio < 0.5:
            item["verdict"] = "SUSPICIOUS"
        elif ratio <= 0.65:
            item["verdict"] = "EXCELLENT DEAL"
        elif ratio <= 0.80:
            item["verdict"] = "GOOD DEAL"
        elif ratio <= 1.10:
            item["verdict"] = "FAIR PRICE"
        else:
            item["verdict"] = "OVERPRICED"
    return items


def setup_db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB)) as connection, connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS listings (
                url TEXT PRIMARY KEY,
                title TEXT,
                model TEXT,
                price REAL,
                currency TEXT,
                price_eur REAL,
                condition TEXT,
                source TEXT,
                snippet TEXT,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                verdict TEXT,
                age_days INTEGER
            )
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(listings)")}
        for name, declaration in (
            ("price_eur", "REAL"),
            ("age_days", "INTEGER"),
        ):
            if name not in columns:
                connection.execute(f"ALTER TABLE listings ADD COLUMN {name} {declaration}")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY,
                url TEXT NOT NULL,
                seen_at TEXT NOT NULL,
                price_eur REAL,
                currency TEXT,
                original_price REAL,
                original_currency TEXT,
                FOREIGN KEY(url) REFERENCES listings(url)
            )
        """)
        connection.execute("CREATE INDEX IF NOT EXISTS idx_price_history_url ON price_history(url, seen_at)")


def _record_log(level, message):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {level} {message}\n")
    except OSError as error:
        print(f"Warning: Could not write scanner log: {error}")


def save(items, stamp=None):
    setup_db()
    stamp = stamp or datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(sqlite3.connect(DB)) as connection, connection:
        for item in items:
            connection.execute("""
                INSERT INTO listings(url,title,model,price,currency,price_eur,condition,source,snippet,
                                     first_seen,last_seen,verdict,age_days)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(url) DO UPDATE SET
                    title=excluded.title, model=excluded.model, price=excluded.price,
                    currency=excluded.currency, price_eur=excluded.price_eur,
                    condition=excluded.condition, source=excluded.source,
                    snippet=excluded.snippet, last_seen=excluded.last_seen,
                    verdict=excluded.verdict, age_days=excluded.age_days
            """, (
                item["url"], item.get("title"), item.get("model"), item.get("original_price"),
                item.get("original_currency"), item.get("price_eur"), item.get("condition"),
                item.get("source"), item.get("snippet", "")[:2000], stamp, stamp,
                item.get("verdict"), item.get("age_days"),
            ))
            connection.execute("""
                INSERT INTO price_history(url,seen_at,price_eur,currency,original_price,original_currency)
                VALUES(?,?,?,?,?,?)
            """, (
                item["url"], stamp, item.get("price_eur"), "EUR",
                item.get("original_price"), item.get("original_currency"),
            ))
        for item in items:
            rows = connection.execute(
                "SELECT price_eur FROM price_history WHERE url=? AND price_eur IS NOT NULL ORDER BY seen_at DESC LIMIT 8",
                (item["url"],),
            ).fetchall()
            item["price_history"] = [round(row[0], 2) for row in reversed(rows)]
    return stamp


def make_report(items, stamp, errors, search_failures=None, simulation=False):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    esc = lambda value: html.escape(str(value or ""), quote=True)
    rank = {name: index for index, name in enumerate(VERDICTS)}
    ordered = sorted(items, key=lambda item: (
        rank.get(item.get("verdict"), len(rank)),
        item.get("price_eur") if item.get("price_eur") is not None else float("inf"),
    ))
    rows = []
    for item in ordered:
        url = _canonical_listing_url(item.get("url", ""))
        title = esc(item.get("title") or "Untitled listing")
        if url:
            listing = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        else:
            listing = title
        model = esc(item.get("model") or "Model not identified")
        source = esc(item.get("marketplace") or item.get("source") or "Unknown")
        verdict = item.get("verdict", "NEEDS VERIFICATION")
        verdict_class = {
            "EXCELLENT DEAL": "excellent",
            "GOOD DEAL": "good",
            "FAIR PRICE": "fair",
            "OVERPRICED": "overpriced",
            "SUSPICIOUS": "suspicious",
            "NEEDS VERIFICATION": "unknown",
        }.get(verdict, "unknown")
        amount = item.get("price_eur")
        price = f"€{amount:,.2f}" if amount is not None else "Unknown"
        original = ""
        if item.get("original_price") is not None and item.get("original_currency") not in {None, "EUR"}:
            original = f'<small>Listed: {esc(item["original_price"])} {esc(item["original_currency"])}</small>'
        history = " → ".join(f"€{value:,.2f}" for value in item.get("price_history", []))
        if len(item.get("price_history", [])) < 2:
            history = "No history yet"
        rows.append(
            f"<tr><td>{listing}<small>{model}</small></td>"
            f"<td>{esc(price)}{original}</td><td>{esc(item.get('condition', 'Unknown'))}</td>"
            f'<td class="verdict {verdict_class}">{esc(verdict)}</td>'
            f"<td>{source}</td><td>{esc(history)}</td></tr>"
        )
    error_rows = "".join(f"<li>{esc(error)}</li>" for error in errors[:100]) or "<li>None</li>"
    good_count = sum(item.get("verdict") in {"EXCELLENT DEAL", "GOOD DEAL"} for item in items)
    if search_failures is None:
        search_failures = len(errors)
    table_rows = "".join(rows) or '<tr><td colspan="6">No verified direct listings found during this scan.</td></tr>'
    simulation_banner = (
        '<div class="note simulation">SIMULATED DATA — offline test fixtures, not live marketplace listings.</div>'
        if simulation else ""
    )
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PC Deal Scanner</title><style>
:root{{color-scheme:dark;font:14px "Segoe UI",Arial,sans-serif;background:#10151d;color:#e8edf5}}
body{{margin:28px}}h1{{font-size:26px;margin-bottom:4px}}.muted,small{{color:#9ba9bb}}
.cards{{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}}.card{{background:#1a2431;border:1px solid #293443;border-radius:9px;padding:13px 17px;min-width:145px}}
.card b{{display:block;font-size:20px;margin-top:5px}}table{{border-collapse:collapse;width:100%;margin-top:16px;background:#141c26}}
th,td{{padding:12px;border-bottom:1px solid #293443;text-align:left;vertical-align:top}}th{{color:#aab8ca;position:sticky;top:0;background:#1a2431}}
a{{color:#8fc7ff}}small{{display:block;margin-top:5px;max-width:480px;overflow-wrap:anywhere}}
.verdict{{font-weight:700;white-space:nowrap}}.verdict.excellent,.verdict.good{{color:#59d98e}}
.verdict.fair{{color:#72c8ff}}.verdict.overpriced{{color:#d7c77b}}
.verdict.suspicious{{color:#ff8585}}.verdict.unknown{{color:#b4bdcb}}
.note{{background:#1a2431;border-radius:8px;padding:14px;margin:12px 0}}@media(max-width:850px){{body{{margin:10px}}table{{font-size:12px}}th,td{{padding:7px}}}}
</style></head><body>
<h1>PC Deal Scanner</h1><p class="muted">Scanned {esc(stamp)} UTC · Searches Lithuania first, then Latvia, Estonia and Poland</p>
{simulation_banner}
<div class="cards"><div class="card">Total listings<b>{len(items)}</b></div>
<div class="card">Good / excellent deals<b>{good_count}</b></div>
<div class="card">Search failures<b>{search_failures}</b></div></div>
<div class="note">Prices are normalized to EUR. Deal ratings require the exact same model and condition, with at least {MIN_COMPARABLES} independent comparables across two marketplaces or a condition-specific user benchmark. Check the listing, seller, shipping and availability before purchase.</div>
<table><thead><tr><th>Listing</th><th>Price (EUR)</th><th>Condition</th><th>Deal rating</th><th>Marketplace</th><th>Price history</th></tr></thead>
<tbody>{table_rows}</tbody></table>
<h3>Scan errors and incomplete checks</h3><ul>{error_rows}</ul>
<p class="muted">Listings are discovered from public web-search results. A reachable listing is not an endorsement; incomplete or blocked page details require manual verification.</p>
</body></html>"""
    OUT.write_text(document, encoding="utf-8")
    return OUT


def _load_config():
    config_path = ROOT / "config.yaml"
    with config_path.open(encoding="utf-8") as stream:
        result = yaml.safe_load(stream) or {}
    if not isinstance(result, dict):
        raise ValueError("config.yaml must contain a YAML mapping")
    return result


def run_once(config=None, search_fn=None, detail_fn=None, sleep_fn=None):
    """Run one resilient scan; injections keep offline operation deterministic in tests."""
    errors, items, seen = [], [], set()
    search_failures = 0
    simulation = False
    search_fn = search_fn or search_bing
    detail_fn = detail_fn or page_details
    sleep_fn = sleep_fn or time.sleep
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        setup_db()
        cfg = config if config is not None else _load_config()
        if not isinstance(cfg, dict):
            raise ValueError("Scanner configuration must be a mapping")
        simulation = bool(cfg.get("simulation"))
        queries = cfg.get("search_queries", [])
        if not isinstance(queries, list):
            raise ValueError("search_queries must be a list")
    except Exception as error:
        errors.append(f"Configuration or database initialization: {type(error).__name__}: {error}")
        _record_log("ERROR", errors[-1])
        print("Scan setup failed:", errors[-1])
        make_report(items, stamp, errors, search_failures, simulation)
        return items

    for index, query in enumerate(queries, 1):
        query_text = query.get("query", "") if isinstance(query, dict) else str(query)
        print(f"[{index}/{len(queries)}] Searching: {query_text}")
        try:
            results = list(search_fn(query, cfg) or [])
        except Exception as error:
            message = f"{query_text}: {type(error).__name__}: {error}"
            errors.append(message)
            search_failures += 1
            _record_log("ERROR", f"Search failed: {message}")
            print("  Search failed:", message)
            continue
        for result in results:
            if not isinstance(result, dict):
                errors.append(f"{query_text}: skipped malformed search result")
                continue
            listing_url = _canonical_listing_url(result.get("url", ""))
            if not listing_url or listing_url in seen:
                continue
            seen.add(listing_url)
            item = dict(result, url=listing_url)
            host = urlparse(listing_url).hostname or ""
            item.setdefault("source", host.removeprefix("www."))
            item.setdefault("marketplace", item["source"])
            item.setdefault("country", _marketplace_for_host(host))
            try:
                enriched = detail_fn(item, cfg)
                if enriched is None:
                    continue
                if not isinstance(enriched, dict):
                    errors.append(f"{listing_url}: page details returned malformed data")
                    continue
                item = enriched
            except Exception as error:
                errors.append(f"{listing_url}: page details failed: {type(error).__name__}: {error}")
                item.setdefault("condition", "Unknown")
                item["availability"] = "Page details failed; verify listing manually"
                item["model"] = norm_model(item.get("title", "") + " " + item.get("snippet", ""))
                item["source"] = urlparse(listing_url).hostname.removeprefix("www.")
                item["marketplace"] = item["source"]
                item["country"] = _marketplace_for_host(item["source"])
            if not is_item_url(item.get("url", "")):
                errors.append(f"{listing_url}: rejected invalid listing URL")
                continue
            original_price = item.get("price")
            original_currency = (item.get("currency") or "").upper()
            item["original_price"] = original_price
            item["original_currency"] = original_currency or None
            try:
                item["price_eur"] = to_eur(original_price, original_currency, cfg)
            except (TypeError, ValueError) as error:
                item["price_eur"] = None
                errors.append(f"{listing_url}: invalid exchange-rate configuration: {error}")
            if original_price is not None and item["price_eur"] is None:
                errors.append(f"{listing_url}: unsupported currency {original_currency or '(missing)'}")
            items.append(item)
            if cfg.get("listing_delay_seconds", 0):
                sleep_fn(float(cfg["listing_delay_seconds"]))
        if cfg.get("query_delay_seconds", 0):
            sleep_fn(float(cfg["query_delay_seconds"]))

    try:
        verdicts(items, cfg)
    except Exception as error:
        message = f"Deal evaluation failed: {type(error).__name__}: {error}"
        errors.append(message)
        _record_log("ERROR", message)
        for item in items:
            item["verdict"] = "NEEDS VERIFICATION"
    try:
        stamp = save(items, stamp)
    except Exception as error:
        errors.append(f"Database save failed: {type(error).__name__}: {error}")
        _record_log("ERROR", errors[-1])
    try:
        make_report(items, stamp, errors, search_failures, simulation)
    except Exception as error:
        message = f"Report generation failed: {type(error).__name__}: {error}"
        print(message)
        _record_log("ERROR", message)
        raise RuntimeError(message) from error
    good = sum(item.get("verdict") in {"EXCELLENT DEAL", "GOOD DEAL"} for item in items)
    print(f"\nFinished: {len(items)} listings, {good} good/excellent deals, {search_failures} search failures.")
    print(f"Report: {OUT}")
    _record_log("INFO", f"Scan finished: {len(items)} listings, {good} good/excellent deals, {search_failures} search failures")
    return items


def watch():
    try:
        config = _load_config()
        minutes = max(1, int(config.get("scan_interval_minutes", 30)))
    except Exception as error:
        print(f"Cannot read scan interval; using 30 minutes: {type(error).__name__}: {error}")
        minutes = 30
    try:
        while True:
            run_once()
            print(f"Next scan in {minutes} minutes. Press Ctrl+C to stop.")
            time.sleep(minutes * 60)
    except KeyboardInterrupt:
        print("\nWatch stopped.")


if __name__ == "__main__":
    run_once()
