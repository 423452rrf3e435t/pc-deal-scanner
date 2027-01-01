import base64
import csv
import html
import math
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
from pcdeal import __version__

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
    r"Ryzen\s?7\s?5700X", r"Ryzen\s?5\s?5600X", r"Ryzen\s?5\s?5600G",
    r"Ryzen\s?5\s?5600", r"Ryzen\s?7\s?3700X",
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
    r"Samsung\s+(?:990\s+PRO|990\s+EVO(?:\s+Plus)?|980\s+PRO|970\s+EVO\s+Plus|870\s+EVO|870\s+QVO|860\s+EVO)",
    r"WD\s+BLACK\s+(?:SN850X|SN850|SN770|SN750|SN7100)",
    r"WD\s+(?:Blue\s+)?SN(?:580|570|550)",
    r"Crucial\s+(?:T700|T500|P5\s+Plus|P3\s+Plus|P3|MX500)",
    r"Kingston\s+(?:KC3000|NV2|A400)",
    r"Seagate\s+(?:IronWolf|Barracuda|Exos)\s?[A-Z0-9-]*",
    r"(?:ROG\s+STRIX|TUF\s+GAMING|MAG|MPG|MEG)\s+[ABXZ]\d{3,4}[A-Z0-9-]*(?:\s+[A-Z0-9-]+)?",
    r"[ABXZ]\d{3,4}\s+AORUS\s+[A-Z0-9-]+(?:\s+ELITE)?",
]
_COMPILED_MODELS = [re.compile(pattern, re.I) for pattern in _MODEL_PATTERNS]


def norm_model(text):
    """Return a model key only when a specific, comparable model is recognized."""
    text = (text or "").replace("_", " ")
    for pattern in _COMPILED_MODELS:
        match = pattern.search(text)
        if match:
            model = re.sub(r"\s+", " ", match.group(0)).upper()
            if re.match(
                r"^(?:SAMSUNG|WD(?:\s+BLACK)?|CRUCIAL|KINGSTON|SEAGATE)\b",
                model,
            ):
                capacity = re.search(r"\b(256\s?GB|512\s?GB|1\s?TB|2\s?TB|4\s?TB|8\s?TB)\b", text, re.I)
                if capacity:
                    model += " " + re.sub(r"\s+", "", capacity.group(1)).upper()
            return model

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


_CATEGORY_PATTERNS = (
    ("Server hardware", re.compile(r"\b(?:SERVER|RACK|EPYC|XEON)\b", re.I)),
    ("Complete PC", re.compile(r"\b(?:GAMING\s+PC|DESKTOP\s+PC|COMPLETE\s+PC|WORKSTATION|DESKTOP\s+COMPUTER)\b", re.I)),
    ("GPU", re.compile(r"\b(?:(?:RTX|GTX)\s?\d{3,4}|RX\s?\d{3,4}|RADEON|GEFORCE|ARC\s+[A-Z]\d{3,4})\b", re.I)),
    ("CPU", re.compile(r"\b(?:RYZEN|CORE\s+(?:I[3579]|ULTRA)|EPYC|XEON|THREADRIPPER|CPU|PROCESSOR)\b", re.I)),
    ("RAM", re.compile(r"\b(?:DDR[45]|ECC\s+RAM|MEMORY\s+MODULE|RAM\s+KIT)\b", re.I)),
    ("Motherboard", re.compile(r"\b(?:MOTHERBOARD|MAINBOARD|MOTHER\s+BOARD|PŁYTA\s+GŁÓWNA|PLACA\s+BASE)\b", re.I)),
    ("Storage", re.compile(r"\b(?:SSD|NVME|HDD|HARD\s+DRIVE|M\.2|SATA)\b", re.I)),
    ("Power supply", re.compile(r"\b(?:PSU|POWER\s+SUPPLY|POWER\s+UNIT|ZASILACZ)\b", re.I)),
    ("Cooler", re.compile(r"\b(?:CPU\s+COOLER|AIO|WATER\s+COOLING|COOLER|RADIATOR)\b", re.I)),
    ("Case", re.compile(r"\b(?:PC\s+CASE|COMPUTER\s+CASE|CHASSIS|ENCLOSURE)\b", re.I)),
    ("Server hardware", re.compile(r"\bECC\b", re.I)),
)


def identify_category(text):
    text = text or ""
    for category, pattern in _CATEGORY_PATTERNS:
        if pattern.search(text):
            return category
    return "Other"


def _condition(text):
    text = (text or "").lower()
    if re.search(
        r"\b(?:damaged|broken|faulty|defective|for parts|parts only|does not work|not working|"
        r"sugedęs|sugedusi|neveikia|bojāts|bojāta|uszkodzony|uszkodzona|na części)\b",
        text,
    ):
        return "Damaged"
    if re.search(
        r"\b(?:incomplete|missing parts|for repair|without accessories|no accessories|"
        r"trūksta|nepilnas komplektas|brak części|niekompletny)\b",
        text,
    ):
        return "Incomplete"
    if re.search(r"\b(?:brand new|new item|new condition|naujas|nauja|jauns|jauna|nowy|nowa)\b", text):
        return "New"
    if re.search(r"\b(?:used|second.hand|pre.owned|naudotas|naudota|lietotas|lietota|lietots|używany|używana)\b", text):
        return "Used"
    return "Unknown"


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
        amount = float(amount)
        rate = float(rates[currency.upper()])
        converted = amount * rate
        return round(converted, 2) if amount > 0 and rate > 0 and math.isfinite(converted) else None
    except (KeyError, TypeError, ValueError, OverflowError):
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
        if parsed.port not in {None, 80, 443}:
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
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path = parsed.path.rstrip("/")
    return urlunparse(("https", host, path, "", "", ""))


def deduplicate_items(items):
    """Merge duplicate search hits by canonical marketplace listing URL."""
    unique = {}
    for candidate in items:
        if not isinstance(candidate, dict):
            continue
        url = _canonical_listing_url(candidate.get("url", ""))
        if not url:
            continue
        if url not in unique:
            unique[url] = dict(candidate, url=url)
            continue
        existing = unique[url]
        for key, value in candidate.items():
            if value not in (None, "", "Unknown") and existing.get(key) in (None, "", "Unknown"):
                existing[key] = value
    return list(unique.values())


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
    title = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
    challenge_text = (title + " " + soup.get_text(" ", strip=True)[:3000]).lower()
    if any(marker in challenge_text for marker in (
        "captcha",
        "unusual traffic",
        "verify you are human",
        "robot check",
        "automated requests",
    )):
        raise RuntimeError("Bing returned an anti-bot challenge instead of search results")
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
        if item.get("price") is None:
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
            condition_slug = condition_value.lower()
            if "damagedcondition" in condition_slug:
                condition_value = "damaged"
            elif "usedcondition" in condition_slug:
                condition_value = "used"
            elif "newcondition" in condition_slug:
                condition_value = "new"
            elif "refurbishedcondition" in condition_slug:
                condition_value = "used"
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
    item["category"] = identify_category(item.get("title", "") + " " + item.get("snippet", ""))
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
            if (
                model
                and normalized is not None
                and normalized > 0
                and condition in {"New", "Used"}
            ):
                benchmarks[(model, condition)] = normalized
    return benchmarks


def verdicts(items, cfg=None):
    """Rate only exact-model, same-condition EUR comparisons with adequate evidence."""
    cfg = cfg or {}
    items[:] = deduplicate_items(items)
    for item in items:
        product_text = item.get("title", "") + " " + item.get("snippet", "")
        item["model"] = item.get("model") or norm_model(product_text)
        item["category"] = item.get("category") or identify_category(product_text)
        if item.get("condition") in (None, "", "Unknown"):
            item["condition"] = _condition(product_text)
    groups = {}
    for item in items:
        model = item.get("model")
        condition = item.get("condition", "Unknown")
        price = item.get("price_eur")
        if (
            model
            and condition in {"New", "Used"}
            and isinstance(price, (int, float))
            and math.isfinite(price)
            and price > 0
        ):
            groups.setdefault((model, condition), []).append(item)

    benchmarks = load_benchmarks(cfg)
    for item in items:
        item.pop("reference_eur", None)
        model = item.get("model")
        condition = item.get("condition", "Unknown")
        price = item.get("price_eur")
        if condition in {"Damaged", "Incomplete"}:
            item["verdict"] = "NEEDS VERIFICATION"
            item["comparison_note"] = f"{condition.lower()} product; verify all defects and included parts"
            continue
        if (
            not model
            or condition not in {"New", "Used"}
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price <= 0
        ):
            item["verdict"] = "NEEDS VERIFICATION"
            continue

        peers = [
            peer for peer in groups.get((model, condition), [])
            if peer.get("url") != item.get("url") and peer.get("price_eur") is not None
            and (
                peer.get("age_days") is None
                or peer["age_days"] <= int(cfg.get("max_listing_age_days", 90))
            )
        ]
        reference = benchmarks.get((model, condition))
        if not isinstance(reference, (int, float)) or not math.isfinite(reference) or reference <= 0:
            reference = None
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


def _migrate_listing_urls(connection):
    rows = connection.execute("SELECT url FROM listings").fetchall()
    history_fields = (
        "seen_at,price_eur,currency,original_price,original_currency,change_eur,change_direction"
    )
    for (old_url,) in rows:
        canonical = _canonical_listing_url(old_url)
        if not canonical or canonical == old_url:
            continue
        existing = connection.execute(
            "SELECT first_seen,last_seen FROM listings WHERE url=?",
            (canonical,),
        ).fetchone()
        if not existing:
            connection.execute("UPDATE listings SET url=? WHERE url=?", (canonical, old_url))
            connection.execute("UPDATE price_history SET url=? WHERE url=?", (canonical, old_url))
            continue

        old_times = connection.execute(
            "SELECT first_seen,last_seen FROM listings WHERE url=?",
            (old_url,),
        ).fetchone()
        if old_times:
            connection.execute(
                "UPDATE listings SET first_seen=?,last_seen=? WHERE url=?",
                (min(existing[0], old_times[0]), max(existing[1], old_times[1]), canonical),
            )
        history = connection.execute(
            f"SELECT {history_fields} FROM price_history WHERE url=? ORDER BY seen_at,id",
            (old_url,),
        ).fetchall()
        connection.executemany(
            """INSERT INTO price_history(url,seen_at,price_eur,currency,original_price,original_currency,
                                         change_eur,change_direction)
               VALUES(?,?,?,?,?,?,?,?)""",
            [(canonical, *entry) for entry in history],
        )
        connection.execute("DELETE FROM price_history WHERE url=?", (old_url,))
        connection.execute("DELETE FROM listings WHERE url=?", (old_url,))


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
                category TEXT,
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
            ("category", "TEXT"),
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
                change_eur REAL,
                change_direction TEXT,
                FOREIGN KEY(url) REFERENCES listings(url)
            )
        """)
        history_columns = {row[1] for row in connection.execute("PRAGMA table_info(price_history)")}
        for name, declaration in (
            ("change_eur", "REAL"),
            ("change_direction", "TEXT"),
        ):
            if name not in history_columns:
                connection.execute(f"ALTER TABLE price_history ADD COLUMN {name} {declaration}")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_price_history_url ON price_history(url, seen_at)")
        _migrate_listing_urls(connection)


def _record_log(level, message):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {level} {message}\n")
    except OSError as error:
        print(f"Warning: Could not write scanner log: {error}")


def save(items, stamp=None):
    for item in items:
        canonical_url = _canonical_listing_url(item.get("url", ""))
        if not canonical_url:
            raise ValueError("Cannot save a listing without a valid direct marketplace URL")
        item["url"] = canonical_url
    setup_db()
    stamp = stamp or datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(sqlite3.connect(DB)) as connection, connection:
        for item in items:
            previous = connection.execute(
                "SELECT price_eur FROM price_history WHERE url=? AND price_eur IS NOT NULL ORDER BY seen_at DESC, id DESC LIMIT 1",
                (item["url"],),
            ).fetchone()
            current_price = item.get("price_eur")
            previous_price = previous[0] if previous else None
            if previous_price is None or current_price is None:
                change = None
                direction = "First observed" if previous_price is None else "Price unavailable"
            else:
                change = round(current_price - previous_price, 2)
                direction = "Unchanged" if change == 0 else "Down" if change < 0 else "Up"
            item["previous_price_eur"] = previous_price
            item["price_change_eur"] = change
            item["price_change_direction"] = direction
            connection.execute("""
                INSERT INTO listings(url,title,model,price,currency,price_eur,condition,category,source,snippet,
                                     first_seen,last_seen,verdict,age_days)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(url) DO UPDATE SET
                    title=excluded.title, model=excluded.model, price=excluded.price,
                    currency=excluded.currency, price_eur=excluded.price_eur,
                    condition=excluded.condition, category=excluded.category, source=excluded.source,
                    snippet=excluded.snippet, last_seen=excluded.last_seen,
                    verdict=excluded.verdict, age_days=excluded.age_days
            """, (
                item["url"], item.get("title"), item.get("model"), item.get("original_price"),
                item.get("original_currency"), item.get("price_eur"), item.get("condition"),
                item.get("category"), item.get("source"), item.get("snippet", "")[:2000], stamp, stamp,
                item.get("verdict"), item.get("age_days"),
            ))
            connection.execute("""
                INSERT INTO price_history(url,seen_at,price_eur,currency,original_price,original_currency,
                                          change_eur,change_direction)
                VALUES(?,?,?,?,?,?,?,?)
            """, (
                item["url"], stamp, item.get("price_eur"), "EUR",
                item.get("original_price"), item.get("original_currency"), change, direction,
            ))
        for item in items:
            rows = connection.execute(
                "SELECT price_eur FROM price_history WHERE url=? AND price_eur IS NOT NULL ORDER BY seen_at DESC, id DESC LIMIT 8",
                (item["url"],),
            ).fetchall()
            item["price_history"] = [round(row[0], 2) for row in reversed(rows)]
    return stamp


def make_report(
    items,
    stamp,
    errors,
    search_failures=None,
    simulation=False,
    marketplace_status=None,
    duplicate_count=0,
):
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
        change = item.get("price_change_eur")
        direction = item.get("price_change_direction", "First observed")
        change_text = f"{direction}: €{change:+,.2f}" if change is not None else direction
        original = ""
        if item.get("original_price") is not None and item.get("original_currency") not in {None, "EUR"}:
            original = f'<small>Listed: {esc(item["original_price"])} {esc(item["original_currency"])}</small>'
        history = " → ".join(f"€{value:,.2f}" for value in item.get("price_history", []))
        if len(item.get("price_history", [])) < 2:
            history = "No history yet"
        title_search = " ".join((item.get("title", ""), model, item.get("snippet", ""))).lower()
        rows.append(
            f'<tr data-marketplace="{esc(source)}" data-condition="{esc(item.get("condition", "Unknown"))}" '
            f'data-verdict="{esc(verdict)}" data-category="{esc(item.get("category", "Other"))}" '
            f'data-price="{esc(amount if amount is not None else "")}" '
            f'data-rank="{rank.get(verdict, len(rank))}" data-age="{esc(item.get("age_days") if item.get("age_days") is not None else 999999)}" '
            f'data-search="{esc(title_search)}"><td>{listing}<small>{model}</small></td>'
            f"<td>{esc(item.get('category', 'Other'))}</td>"
            f"<td>{esc(price)}{original}</td><td>{esc(item.get('condition', 'Unknown'))}</td>"
            f'<td class="verdict {verdict_class}">{esc(verdict)}</td>'
            f"<td>{source}</td><td>{esc(change_text)}</td><td>{esc(history)}</td></tr>"
        )
    error_rows = "".join(f"<li>{esc(error)}</li>" for error in errors[:100]) or "<li>None</li>"
    good_count = sum(item.get("verdict") in {"EXCELLENT DEAL", "GOOD DEAL"} for item in items)
    changed_count = sum(item.get("price_change_direction") in {"Up", "Down"} for item in items)
    if search_failures is None:
        search_failures = len(errors)
    table_rows = "".join(rows) or '<tr><td colspan="8">No verified direct listings found during this scan.</td></tr>'
    marketplace_status = marketplace_status or {}
    source_rows = []
    for source, stats in sorted(marketplace_status.items()):
        attempted = stats.get("attempted", 0)
        succeeded = stats.get("succeeded", 0)
        candidates = stats.get("candidates", 0)
        failed = stats.get("failed", 0)
        rejected = stats.get("rejected", 0)
        if attempted and failed == attempted:
            status_text = f"Search blocked/failed ({succeeded}/{attempted} requests succeeded)"
        elif failed:
            status_text = f"Partial search failure ({succeeded}/{attempted} requests succeeded)"
        elif succeeded and candidates:
            status_text = (
                f"{succeeded}/{attempted} Bing requests succeeded; "
                f"{candidates} candidates, {stats.get('pages_reachable', 0)} listing pages reachable, "
                f"{stats.get('manual_check', 0)} need manual checking"
            )
        elif succeeded:
            status_text = f"{succeeded}/{attempted} Bing requests succeeded; no direct candidates recognized"
        else:
            status_text = "No successful search requests"
        if rejected:
            status_text += f"; {rejected} invalid links rejected"
        source_rows.append(
            f"<tr><td>{esc(source)}</td><td>{esc(stats.get('country', 'Unknown'))}</td>"
            f"<td>{succeeded}/{attempted}</td><td>{candidates}</td>"
            f"<td>{stats.get('pages_reachable', 0)}</td><td>{esc(status_text)}</td></tr>"
        )
    source_table = "".join(source_rows) or '<tr><td colspan="6">No marketplace searches configured.</td></tr>'
    marketplace_options = sorted({item.get("marketplace") or item.get("source") or "Unknown" for item in items})
    condition_options = sorted({item.get("condition") or "Unknown" for item in items})
    verdict_options = sorted({item.get("verdict") or "NEEDS VERIFICATION" for item in items}, key=lambda value: rank.get(value, len(rank)))
    category_options = sorted({item.get("category") or "Other" for item in items})
    options = lambda values: "".join(f'<option value="{esc(value)}">{esc(value)}</option>' for value in values)
    simulation_banner = (
        '<div class="note simulation">SIMULATED DATA — offline test fixtures, not live marketplace listings.</div>'
        if simulation else ""
    )
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>PC Deal Scanner {__version__}</title><style>
:root{{color-scheme:dark;font:14px "Segoe UI",Arial,sans-serif;background:#10151d;color:#e8edf5}}
body{{margin:28px}}h1{{font-size:26px;margin-bottom:4px}}.muted,small{{color:#9ba9bb}}
.cards{{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}}.card{{background:#1a2431;border:1px solid #293443;border-radius:9px;padding:13px 17px;min-width:145px}}
.filters{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:18px 0}}
.filters input,.filters select{{background:#1a2431;color:#e8edf5;border:1px solid #39495c;border-radius:6px;padding:9px}}
.filters input{{min-width:220px}}.filters select{{max-width:220px}}
.card b{{display:block;font-size:20px;margin-top:5px}}table{{border-collapse:collapse;width:100%;margin-top:16px;background:#141c26}}
th,td{{padding:12px;border-bottom:1px solid #293443;text-align:left;vertical-align:top}}th{{color:#aab8ca;position:sticky;top:0;background:#1a2431}}
tr[hidden]{{display:none}}
a{{color:#8fc7ff}}small{{display:block;margin-top:5px;max-width:480px;overflow-wrap:anywhere}}
.verdict{{font-weight:700;white-space:nowrap}}.verdict.excellent,.verdict.good{{color:#59d98e}}
.verdict.fair{{color:#72c8ff}}.verdict.overpriced{{color:#d7c77b}}
.verdict.suspicious{{color:#ff8585}}.verdict.unknown{{color:#b4bdcb}}
.note{{background:#1a2431;border-radius:8px;padding:14px;margin:12px 0}}@media(max-width:850px){{body{{margin:10px}}table{{font-size:12px;display:block;overflow-x:auto}}th,td{{padding:7px}}}}
</style></head><body>
<h1>PC Deal Scanner <span class="muted">v{__version__}</span></h1><p class="muted">Scanned {esc(stamp)} UTC · Searches Lithuania first, then Latvia, Estonia and Poland</p>
{simulation_banner}
<div class="cards"><div class="card">Total listings<b>{len(items)}</b></div>
<div class="card">Good / excellent deals<b>{good_count}</b></div>
<div class="card">Duplicates removed<b>{duplicate_count}</b></div>
<div class="card">Price changes<b>{changed_count}</b></div>
<div class="card">Search failures<b>{search_failures}</b></div></div>
<div class="note">Prices are normalized to EUR. Deal ratings require the exact same model and condition, with at least {MIN_COMPARABLES} independent comparables across two marketplaces or a condition-specific user benchmark. Check the listing, seller, shipping and availability before purchase.</div>
<h2>Marketplace search status</h2>
<table><thead><tr><th>Source</th><th>Country</th><th>Bing requests</th><th>Candidates</th><th>Reachable listing pages</th><th>Search and page status</th></tr></thead><tbody>{source_table}</tbody></table>
<div class="filters">
<input id="textFilter" type="search" placeholder="Search title or model" aria-label="Search title or model">
<select id="marketFilter" aria-label="Filter by marketplace"><option value="">All marketplaces</option>{options(marketplace_options)}</select>
<select id="categoryFilter" aria-label="Filter by hardware category"><option value="">All categories</option>{options(category_options)}</select>
<select id="conditionFilter" aria-label="Filter by condition"><option value="">All conditions</option>{options(condition_options)}</select>
<select id="verdictFilter" aria-label="Filter by deal rating"><option value="">All ratings</option>{options(verdict_options)}</select>
<select id="sortOrder" aria-label="Sort listings"><option value="best">Best rated</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option><option value="newest">Recently listed</option></select>
<span id="visibleCount" class="muted"></span></div>
<table id="listingTable"><thead><tr><th>Listing</th><th>Category</th><th>Price (EUR)</th><th>Condition</th><th>Deal rating</th><th>Marketplace</th><th>Price change</th><th>Price history</th></tr></thead>
<tbody>{table_rows}</tbody></table>
<h3>Scan errors and incomplete checks</h3><ul>{error_rows}</ul>
<p class="muted">Listings are discovered from public web-search results. A reachable listing is not an endorsement; incomplete or blocked page details require manual verification.</p>
<script>
(() => {{
  const body = document.querySelector("#listingTable tbody");
  const filters = ["textFilter", "marketFilter", "categoryFilter", "conditionFilter", "verdictFilter", "sortOrder"]
    .map(id => document.getElementById(id));
  const [text, market, category, condition, verdict, sort] = filters;
  const rows = Array.from(body.querySelectorAll("tr[data-rank]"));
  function update() {{
    const visible = rows.filter(row => {{
      const matchesText = !text.value || row.dataset.search.includes(text.value.toLowerCase());
      const matchesMarket = !market.value || row.dataset.marketplace === market.value;
      const matchesCategory = !category.value || row.dataset.category === category.value;
      const matchesCondition = !condition.value || row.dataset.condition === condition.value;
      const matchesVerdict = !verdict.value || row.dataset.verdict === verdict.value;
      row.hidden = !(matchesText && matchesMarket && matchesCategory && matchesCondition && matchesVerdict);
      return !row.hidden;
    }});
    visible.sort((a, b) => {{
      const priceA = Number(a.dataset.price) || Number.POSITIVE_INFINITY;
      const priceB = Number(b.dataset.price) || Number.POSITIVE_INFINITY;
      if (sort.value === "price-low") return priceA - priceB;
      if (sort.value === "price-high") return priceB - priceA;
      if (sort.value === "newest") return Number(a.dataset.age) - Number(b.dataset.age);
      return Number(a.dataset.rank) - Number(b.dataset.rank) || priceA - priceB;
    }});
    visible.forEach(row => body.appendChild(row));
    document.getElementById("visibleCount").textContent = `${{visible.length}} shown`;
  }}
  filters.forEach(control => control.addEventListener("input", update));
  filters.forEach(control => control.addEventListener("change", update));
  update();
}})();
</script>
</body></html>"""
    OUT.write_text(document, encoding="utf-8")
    return OUT


def _load_config():
    config_path = ROOT / "config.yaml"
    with config_path.open(encoding="utf-8") as stream:
        result = yaml.safe_load(stream) or {}
    if not isinstance(result, dict):
        raise ValueError("config.yaml must contain a YAML mapping")
    _validate_config(result)
    return result


def _validate_config(config):
    queries = config.get("search_queries", [])
    if not isinstance(queries, list):
        raise ValueError("search_queries must be a list")
    for index, query in enumerate(queries, 1):
        text = query.get("query") if isinstance(query, dict) else query
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"search_queries[{index}] must be a non-empty query string")
        if isinstance(query, dict):
            for key in ("marketplace", "country"):
                value = query.get(key)
                if value is not None and not isinstance(value, str):
                    raise ValueError(f"search_queries[{index}].{key} must be a string")

    bounds = {
        "max_results_per_query": (1, 50, True),
        "request_timeout_seconds": (1, 120, False),
        "listing_delay_seconds": (0, 30, False),
        "query_delay_seconds": (0, 30, False),
        "min_comparables": (1, 100, True),
        "max_listing_age_days": (0, 3650, True),
        "scan_interval_minutes": (1, 1440, True),
    }
    defaults = {
        "max_results_per_query": 20,
        "request_timeout_seconds": 20,
        "listing_delay_seconds": 0,
        "query_delay_seconds": 0,
        "min_comparables": MIN_COMPARABLES,
        "max_listing_age_days": 90,
        "scan_interval_minutes": 30,
    }
    for key, (minimum, maximum, integer) in bounds.items():
        value = config.get(key, defaults[key])
        try:
            number = int(value) if integer else float(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"{key} must be a number between {minimum} and {maximum}") from error
        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise ValueError(f"{key} must be between {minimum} and {maximum}")

    currencies = config.get("currencies", {})
    if not isinstance(currencies, dict):
        raise ValueError("currencies must be a mapping of currency codes to EUR rates")
    for currency, rate in currencies.items():
        if not isinstance(currency, str):
            raise ValueError("currency codes must be strings")
        try:
            number = float(rate)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"exchange rate for {currency} must be a positive number") from error
        if not math.isfinite(number) or number <= 0:
            raise ValueError(f"exchange rate for {currency} must be a positive finite number")


def run_once(config=None, search_fn=None, detail_fn=None, sleep_fn=None):
    """Run one resilient scan; injections keep offline operation deterministic in tests."""
    errors, items, seen = [], [], set()
    search_failures = 0
    duplicate_count = 0
    marketplace_status = {}
    items_by_url = {}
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
        _validate_config(cfg)
        simulation = bool(cfg.get("simulation"))
        queries = cfg.get("search_queries", [])
    except Exception as error:
        errors.append(f"Configuration or database initialization: {type(error).__name__}: {error}")
        _record_log("ERROR", errors[-1])
        print("Scan setup failed:", errors[-1])
        make_report(items, stamp, errors, search_failures, simulation, marketplace_status)
        raise RuntimeError(errors[-1]) from error

    for index, query in enumerate(queries, 1):
        query_text = query.get("query", "") if isinstance(query, dict) else str(query)
        source = query.get("marketplace", "Other") if isinstance(query, dict) else "Other"
        if not isinstance(source, str) or not source.strip():
            source = "Other"
        source_stats = marketplace_status.setdefault(source, {
            "country": query.get("country", "Unknown") if isinstance(query, dict) else "Unknown",
            "attempted": 0,
            "succeeded": 0,
            "failed": 0,
            "candidates": 0,
            "rejected": 0,
            "pages_reachable": 0,
            "manual_check": 0,
        })
        if not isinstance(source_stats["country"], str):
            source_stats["country"] = "Unknown"
        source_stats["attempted"] += 1
        print(f"[{index}/{len(queries)}] Searching: {query_text}")
        try:
            results = list(search_fn(query, cfg) or [])
            source_stats["succeeded"] += 1
            source_stats["candidates"] += len(results)
        except Exception as error:
            message = f"{query_text}: {type(error).__name__}: {error}"
            errors.append(message)
            search_failures += 1
            source_stats["failed"] += 1
            _record_log("ERROR", f"Search failed: {message}")
            print("  Search failed:", message)
            continue
        for result in results:
            if not isinstance(result, dict):
                errors.append(f"{query_text}: skipped malformed search result")
                source_stats["rejected"] += 1
                continue
            listing_url = _canonical_listing_url(result.get("url", ""))
            if not listing_url:
                errors.append(f"{query_text}: rejected invalid or unsupported listing URL")
                source_stats["rejected"] += 1
                continue
            if listing_url in seen:
                duplicate_count += 1
                existing = items_by_url.get(listing_url)
                if existing:
                    for key, value in result.items():
                        if key == "snippet" and value:
                            existing[key] = " ".join(filter(None, (existing.get(key, ""), value))).strip()
                        elif value not in (None, "", "Unknown") and existing.get(key) in (None, "", "Unknown"):
                            existing[key] = value
                    product_text = existing.get("title", "") + " " + existing.get("snippet", "")
                    existing["model"] = existing.get("model") or norm_model(product_text)
                    if existing.get("condition") == "Unknown":
                        existing["condition"] = _condition(product_text)
                    existing["category"] = identify_category(product_text)
                    if existing.get("price_eur") is None:
                        existing["original_price"] = existing.get("price")
                        existing["original_currency"] = (existing.get("currency") or "").upper() or None
                        existing["price_eur"] = to_eur(existing.get("price"), existing.get("currency"), cfg)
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
                    errors.append(f"{listing_url}: listing appears expired, removed, or unavailable")
                    source_stats["rejected"] += 1
                    continue
                if not isinstance(enriched, dict):
                    errors.append(f"{listing_url}: page details returned malformed data")
                    source_stats["rejected"] += 1
                    continue
                item = enriched
            except Exception as error:
                errors.append(f"{listing_url}: page details failed: {type(error).__name__}: {error}")
                item.setdefault("condition", "Unknown")
                item["availability"] = "Page details failed; verify listing manually"
                item["model"] = norm_model(item.get("title", "") + " " + item.get("snippet", ""))
                item["category"] = identify_category(item.get("title", "") + " " + item.get("snippet", ""))
                item["source"] = urlparse(listing_url).hostname.removeprefix("www.")
                item["marketplace"] = item["source"]
                item["country"] = _marketplace_for_host(item["source"])
            if not is_item_url(item.get("url", "")):
                errors.append(f"{listing_url}: rejected invalid listing URL")
                source_stats["rejected"] += 1
                continue
            if item.get("availability") == "Listing page reachable":
                source_stats["pages_reachable"] += 1
            else:
                source_stats["manual_check"] += 1
            item.setdefault("category", identify_category(item.get("title", "") + " " + item.get("snippet", "")))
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
            items_by_url[listing_url] = item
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
        make_report(items, stamp, errors, search_failures, simulation, marketplace_status, duplicate_count)
    except Exception as error:
        message = f"Report generation failed: {type(error).__name__}: {error}"
        print(message)
        _record_log("ERROR", message)
        raise RuntimeError(message) from error
    good = sum(item.get("verdict") in {"EXCELLENT DEAL", "GOOD DEAL"} for item in items)
    print(
        f"\nFinished: {len(items)} unique listings, {duplicate_count} duplicates removed, "
        f"{good} good/excellent deals, {search_failures} failed search requests."
    )
    print(f"Report: {OUT}")
    _record_log(
        "INFO",
        f"Scan finished: {len(items)} unique listings, {duplicate_count} duplicates, "
        f"{good} good/excellent deals, {search_failures} failed search requests",
    )
    if queries and search_failures == len(queries):
        raise RuntimeError(f"All {len(queries)} configured marketplace search requests failed; see report: {OUT}")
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
            try:
                run_once()
            except KeyboardInterrupt:
                raise
            except Exception as error:
                print(f"Scan cycle failed: {type(error).__name__}: {error}")
                _record_log("ERROR", f"Watch scan cycle failed: {type(error).__name__}: {error}")
            print(f"Next scan in {minutes} minutes. Press Ctrl+C to stop.")
            time.sleep(minutes * 60)
    except KeyboardInterrupt:
        print("\nWatch stopped.")


if __name__ == "__main__":
    run_once()
