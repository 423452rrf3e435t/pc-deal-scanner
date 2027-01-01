import base64
import csv
import html
import math
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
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
STOP_REQUEST = ROOT / "data" / "stop.request"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3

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
    r"RTX\s?6000\s?ADA", r"RTX\s?5000\s?ADA", r"RTX\s?4500\s?ADA",
    r"RTX\s?4000\s?ADA", r"RTX\s?2000\s?ADA",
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
    r"RX\s?9070\s?XT", r"RX\s?9070", r"RX\s?9060\s?XT",
    r"RX\s?7900\s?XTX", r"RX\s?7900\s?XT", r"RX\s?7800\s?XT",
    r"RX\s?7700\s?XT", r"RX\s?7600\s?XT", r"RX\s?7600",
    r"RX\s?6950\s?XT", r"RX\s?6900\s?XT", r"RX\s?6800\s?XT", r"RX\s?6800",
    r"RX\s?6750\s?XT", r"RX\s?6700\s?XT", r"RX\s?6600\s?XT", r"RX\s?6600",
    r"RX\s?6500\s?XT", r"RX\s?5700\s?XT",
    r"RX\s?5600\s?XT", r"RX\s?5500\s?XT", r"RX\s?6950", r"RX\s?6850\s?XT",
    r"RX\s?6650\s?XT", r"RX\s?6400", r"RX\s?6300", r"RX\s?580", r"RX\s?570",
    r"RX\s?560", r"RX\s?550",
    r"Quadro\s+RTX\s?\d{4,5}", r"Tesla\s+(?:A100|V100|T4|P100)",
    r"NVIDIA\s+(?:H100|H200|A100|A40|A30|A10|A16|L40S?)",
    r"Radeon\s+Pro\s+W\d{4,5}",     r"Intel\s+Arc\s+[AB]\d{3,4}",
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
    r"Corsair\s+(?:RM|HX|AX|SF|CX)\s?\d{3,4}[A-Z0-9-]*",
    r"Seasonic\s+(?:FOCUS|PRIME|VERTEX)\s+[A-Z0-9+-]+",
    r"be\s+quiet!?\s+(?:PURE|STRAIGHT|DARK)\s+POWER\s+\d+[A-Z0-9-]*",
    r"Noctua\s+NH-[A-Z]\d{2}[A-Z0-9-]*",
    r"(?:Arctic\s+)?Liquid\s+Freezer\s+(?:III|II)\s+\d{3}",
    r"DeepCool\s+AK\d{3,4}",
    r"Fractal\s+(?:Design\s+)?(?:North|Meshify\s+[A-Z0-9]+|Define\s+[A-Z0-9]+)",
    r"Corsair\s+\d{4,5}D(?:\s+Airflow)?",
    r"NZXT\s+H[357]\d{1,2}(?:\s+Flow)?",
    r"Lian\s+Li\s+O11\s+(?:Dynamic|Air)",
    r"(?:ROG\s+STRIX|TUF\s+GAMING|MAG|MPG|MEG)\s+[ABXZ]\d{3,4}[A-Z0-9-]*(?:\s+[A-Z0-9-]+)?",
    r"[ABXZ]\d{3,4}\s+AORUS\s+[A-Z0-9-]+(?:\s+ELITE)?",
]
_COMPILED_MODELS = [re.compile(pattern, re.I) for pattern in _MODEL_PATTERNS]


def norm_model(text):
    """Return a model key only when a specific, comparable model is recognized."""
    text = (text or "").replace("_", " ")
    alias = re.search(
        r"\b(?:GEFORCE|NVIDIA)\s+(?!RTX\b)(\d{3,4})(?:\s*(TI(?:\s*SUPER)?|SUPER))?\b",
        text,
        re.I,
    )
    if alias:
        suffix = re.sub(r"\s+", " ", alias.group(2) or "").strip()
        text = text[:alias.start()] + f"RTX {alias.group(1)} {suffix}" + text[alias.end():]
    elif re.search(r"\b(?:GPU|GRAPHICS\s+CARD|VIDEOKARTE|KARTA\s+GRAFICZNA)\b", text, re.I):
        memory_alias = re.search(r"\b(30[0-9]{2}|40[0-9]{2}|50[0-9]{2})\s+24\s?GB\b", text, re.I)
        if memory_alias:
            text = text[:memory_alias.start()] + f"RTX {memory_alias.group(1)}" + text[memory_alias.end():]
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
        r"\b(ECC\s+)?DDR([345])(?:\s+ECC)?\b.{0,30}?\b(4|8|16|24|32|48|64|96|128|192|256|512)\s?GB\b"
        r"(?:.{0,15}?\b(\d{4,5})\s?MHz\b)?(?:.{0,15}?\b(RDIMM|LRDIMM|UDIMM|REGISTERED|REG)\b)?",
        text,
        re.I,
    )
    if memory:
        ecc = "ECC " if memory.group(1) or re.search(r"\bECC\b", memory.group(0), re.I) else ""
        speed = f" {memory.group(4)}MHZ" if memory.group(4) else ""
        module_type = memory.group(5)
        module_type = f" {module_type}" if module_type else ""
        if module_type.upper() in {"REG", "REGISTERED"}:
            module_type = " RDIMM"
        return f"{ecc}DDR{memory.group(2)} {memory.group(3)}GB{speed}{module_type}".upper()
    return ""


_CATEGORY_PATTERNS = (
    ("Complete PC", re.compile(r"\b(?:GAMING\s+PC|DESKTOP\s+PC|COMPLETE\s+PC|DESKTOP\s+COMPUTER|SPĒĻU\s+DATORS|STOLNI RAČUNALNIK)\b", re.I)),
    ("Workstation", re.compile(r"\b(?:WORKSTATION|DARBA\s+STACIJA)\b", re.I)),
    ("Motherboard", re.compile(r"\b(?:SERVER\s+(?:BOARD|MOTHERBOARD|MAINBOARD)|MOTHERBOARD\s+FOR\s+(?:EPYC|XEON))\b", re.I)),
    ("GPU", re.compile(r"\b(?:(?:RTX|GTX)\s?(?:A\s?)?\d{3,4}|RX\s?\d{3,4}|RADEON|GEFORCE|ARC\s+[A-Z]\d{3,4}|(?:NVIDIA\s+)?(?:H100|H200|A100|A40|A30|A10|A16|L40S?)|TESLA\s+(?:A100|V100|T4|P100)|QUADRO)\b", re.I)),
    ("CPU", re.compile(r"\b(?:RYZEN|CORE\s+(?:I[3579]|ULTRA)|EPYC|XEON|THREADRIPPER|CPU|PROCESSOR)\b", re.I)),
    ("RAM", re.compile(r"\b(?:DDR[345]|ECC\s+RAM|RDIMM|LRDIMM|UDIMM|MEMORY\s+MODULE|RAM\s+KIT|PAM[IĘ]Ć\s+RAM|OPERAT[IĪ]V[ĀA]\s+ATMI[IŅ]A)\b", re.I)),
    ("Motherboard", re.compile(r"\b(?:MOTHERBOARD|MAINBOARD|MOTHER\s+BOARD|PŁYTA\s+GŁÓWNA|PLACA\s+BASE|MĀTESPLATE|EMAPLAAT)\b", re.I)),
    ("Storage", re.compile(r"\b(?:SSD|NVME|HDD|HARD\s+DRIVE|M\.2|SATA|Cietais\s+disks|KÕVAKETAS)\b", re.I)),
    ("Power supply", re.compile(r"\b(?:PSU|POWER\s+SUPPLY|POWER\s+UNIT|ZASILACZ|BAROŠANAS\s+BLOKS)\b", re.I)),
    ("Cooler", re.compile(r"\b(?:CPU\s+COOLER|AIO|WATER\s+COOLING|COOLER|RADIATOR|DZES[EĒ]T[AĀ]JS|CHŁODZENIE)\b", re.I)),
    ("Case", re.compile(r"\b(?:PC\s+CASE|COMPUTER\s+CASE|CHASSIS|ENCLOSURE|OBUDOWA|KORPUSS)\b", re.I)),
    ("Server system", re.compile(r"\b(?:SERVER|RACKMOUNT|RACK\s+SERVER|SERVER\s+RACK)\b", re.I)),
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
        r"\b(?:incomplete|missing parts|missing (?:gpu|graphics card|video card|cpu|processor|ram|memory|"
        r"power supply|psu|cooler|motherboard|accessories)|for repair|without accessories|no accessories|"
        r"trūksta|nepilnas komplektas|brak części|niekompletny|no gpu|gpu not included|"
        r"without gpu|without cpu|bez videokartes|bez procesora|brak karty graficznej|"
        r"brak procesora)\b",
        text,
    ):
        return "Incomplete"
    if re.search(r"\b(?:brand new|new item|new condition|naujas|nauja|jauns|jauna|nowy|nowa)\b", text):
        return "New"
    if re.search(r"\b(?:used|second.hand|pre.owned|naudotas|naudota|lietotas|lietota|lietots|używany|używana)\b", text):
        return "Used"
    return "Unknown"


_MANUFACTURERS = (
    "ASUS", "MSI", "GIGABYTE", "AORUS", "EVGA", "ZOTAC", "PALIT", "PNY",
    "SAPPHIRE", "POWERCOLOR", "XFX", "ASROCK", "INTEL", "AMD", "SAMSUNG",
    "KINGSTON", "CRUCIAL", "CORSAIR", "G.SKILL", "SEAGATE", "TOSHIBA",
    "WESTERN DIGITAL", "WD",
)


def identify_manufacturer(text):
    text = (text or "").upper()
    return next((brand for brand in _MANUFACTURERS if re.search(
        rf"(?<![A-Z0-9]){re.escape(brand)}(?![A-Z0-9])", text
    )), "")


def identify_completeness(text):
    text = (text or "").lower()
    if re.search(
        r"\b(?:missing parts|missing (?:gpu|graphics card|video card|cpu|processor|ram|memory|"
        r"power supply|psu|cooler|motherboard|accessories)|without accessories|no accessories|for parts|parts only|"
        r"brak części|niekompletny|trūkst|nepilns|no gpu|gpu not included|without gpu|"
        r"without cpu|bez videokartes|bez procesora|brak karty graficznej|brak procesora)\b",
        text,
    ):
        return "Incomplete"
    if re.search(r"\b(?:complete set|full set|all accessories included|pilns komplekts|pilna komplektācija|komplektā viss)\b", text):
        return "Complete"
    return "Unknown"


def _system_model_key(value):
    if not isinstance(value, str):
        return ""
    normalized = re.sub(r"[^A-Z0-9]+", " ", value.upper()).strip()
    if not re.search(r"[A-Z]", normalized) or not re.search(r"\d", normalized):
        return ""
    return normalized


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
            return bool(re.fullmatch(r"/msg/(?:lv|ru)/(?:[^/]+/){2,5}[a-z0-9-]{4,}\.html", path))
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
                category = (row.get("category") or identify_category(model)).strip()
                benchmarks[(category, model, condition)] = normalized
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
        if item.get("category") in {"Complete PC", "Workstation", "Server system"}:
            system_model = _system_model_key(item.get("system_model_exact"))
            item["system_model_exact"] = system_model or None
            item["comparison_eligible"] = bool(system_model)
            if system_model:
                item["model"] = f"SYSTEM {system_model}"
        else:
            item["comparison_eligible"] = True

    def finish(item, verdict, note, source="", peer_count=0):
        item["verdict"] = verdict
        item["comparison_note"] = note
        item["reference_source"] = source or None
        item["deal_score"] = {
            "EXCELLENT DEAL": 95,
            "GOOD DEAL": 80,
            "FAIR PRICE": 55,
            "OVERPRICED": 25,
            "SUSPICIOUS": 0,
            "NEEDS VERIFICATION": None,
        }[verdict]
        evidence, risks = [], []
        if item.get("model") and item.get("comparison_eligible"):
            evidence.append("Exact comparable model identified")
        else:
            risks.append("Exact whole-product model not established")
        if item.get("condition") in {"New", "Used"}:
            evidence.append(f"Condition classified as {item['condition'].lower()}")
        else:
            risks.append("Condition is unknown or not comparable")
        if isinstance(item.get("price_eur"), (int, float)) and item["price_eur"] > 0:
            evidence.append("Price and currency normalized to EUR")
        else:
            risks.append("Price is missing or invalid")
        availability = (item.get("availability") or "").casefold()
        if "unavailable" in availability or "not found" in availability or "expired" in availability:
            risks.append("Listing appears unavailable")
        elif any(marker in availability for marker in ("verified", "reachable", "unchanged")):
            evidence.append("Listing detail page was reachable")
        else:
            risks.append("Listing detail page was not verified")
        if source:
            evidence.append(source)
        if item.get("age_days") is not None and item["age_days"] <= int(cfg.get("max_listing_age_days", 90)):
            evidence.append("Listing age is within the configured freshness limit")
        elif item.get("age_days") is None:
            risks.append("Listing age is unknown")
        if item.get("completeness") == "Incomplete" or item.get("condition") in {"Damaged", "Incomplete"}:
            risks.append("Product is damaged or incomplete")
        if item.get("delivery") in (None, "", "Not stated on page"):
            risks.append("Delivery cost or terms are not confirmed")
        if verdict == "SUSPICIOUS":
            risks.append("Price is far below the reference; verify before purchase")
        item["confidence_reason"] = "; ".join(evidence + risks)
        has_reference = bool(source)
        details_verified = any(marker in availability for marker in ("verified", "reachable", "unchanged"))
        model_known = bool(item.get("model") and item.get("comparison_eligible"))
        condition_known = item.get("condition") in {"New", "Used"}
        price_known = isinstance(item.get("price_eur"), (int, float)) and item["price_eur"] > 0
        recent = item.get("age_days") is not None and item["age_days"] <= 30
        if model_known and condition_known and price_known and details_verified and has_reference and recent and peer_count >= 3:
            item["confidence"] = "High"
        elif model_known and condition_known and price_known and has_reference:
            item["confidence"] = "Medium"
        else:
            item["confidence"] = "Low"
        item["risk_flags"] = risks

    groups = {}
    for item in items:
        model = item.get("model")
        category = item.get("category", "Other")
        condition = item.get("condition", "Unknown")
        price = item.get("price_eur")
        if (
            model
            and item.get("comparison_eligible")
            and item.get("completeness") != "Incomplete"
            and condition in {"New", "Used"}
            and isinstance(price, (int, float))
            and math.isfinite(price)
            and price > 0
            and "unavailable" not in (item.get("availability") or "").casefold()
        ):
            groups.setdefault((category, model, condition), []).append(item)

    benchmarks = load_benchmarks(cfg)
    for item in items:
        item.pop("reference_eur", None)
        model = item.get("model")
        category = item.get("category", "Other")
        condition = item.get("condition", "Unknown")
        price = item.get("price_eur")
        if condition in {"Damaged", "Incomplete"} or item.get("completeness") == "Incomplete":
            finish(
                item,
                "NEEDS VERIFICATION",
                "Product is damaged or incomplete; verify defects and included parts",
            )
            continue
        if not item.get("comparison_eligible"):
            finish(
                item,
                "NEEDS VERIFICATION",
                "Complete systems require an exact system model and configuration; component matches are not comparable.",
            )
            continue
        availability = (item.get("availability") or "").casefold()
        if any(marker in availability for marker in ("unavailable", "not found", "expired")):
            finish(item, "NEEDS VERIFICATION", "Listing appears unavailable; confirm its status before purchase.")
            continue
        if (
            not model
            or condition not in {"New", "Used"}
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price <= 0
        ):
            finish(item, "NEEDS VERIFICATION", "Exact model, comparable condition, or valid price is missing.")
            continue

        peers = [
            peer for peer in groups.get((category, model, condition), [])
            if peer.get("url") != item.get("url") and peer.get("price_eur") is not None
            and (
                peer.get("age_days") is None
                or peer["age_days"] <= int(cfg.get("max_listing_age_days", 90))
            )
        ]
        reference = benchmarks.get((category, model, condition))
        if reference is None:
            reference = benchmarks.get((model, condition))
        if not isinstance(reference, (int, float)) or not math.isfinite(reference) or reference <= 0:
            reference = None
        source = "user benchmark"
        peer_count = 0
        if reference is None:
            marketplaces = {peer.get("marketplace") or peer.get("source") for peer in peers}
            marketplaces.discard(None)
            if len(peers) < int(cfg.get("min_comparables", MIN_COMPARABLES)) or len(marketplaces) < 2:
                finish(
                    item,
                    "NEEDS VERIFICATION",
                    "Insufficient exact-model, same-category, same-condition marketplace comparables.",
                )
                continue
            reference = median(peer["price_eur"] for peer in peers)
            peer_count = len(peers)
            source = f"{len(peers)} comparables across {len(marketplaces)} marketplaces"

        age_days = item.get("age_days")
        if age_days is not None and age_days > int(cfg.get("max_listing_age_days", 90)):
            finish(item, "NEEDS VERIFICATION", "Listing is stale; verify availability before comparing.")
            continue
        ratio = price / reference if reference else 0
        item["reference_eur"] = round(reference, 2)
        if ratio < 0.5:
            verdict = "SUSPICIOUS"
        elif ratio <= 0.65:
            verdict = "EXCELLENT DEAL"
        elif ratio <= 0.80:
            verdict = "GOOD DEAL"
        elif ratio <= 1.10:
            verdict = "FAIR PRICE"
        else:
            verdict = "OVERPRICED"
        distance = (1 - ratio) * 100
        if distance >= 0:
            note = f"€{price:,.2f} is {distance:.0f}% below the €{reference:,.2f} {source}."
        else:
            note = f"€{price:,.2f} is {abs(distance):.0f}% above the €{reference:,.2f} {source}."
        finish(item, verdict, note, source, peer_count)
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


def _connect_db(path=None):
    connection = sqlite3.connect(path or DB, timeout=15)
    connection.execute("PRAGMA busy_timeout=15000")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def setup_db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect_db()) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS listings (
                    url TEXT PRIMARY KEY,
                    title TEXT,
                    model TEXT,
                    system_model_exact TEXT,
                    manual_entry INTEGER NOT NULL DEFAULT 0,
                    price REAL,
                    currency TEXT,
                    price_eur REAL,
                    condition TEXT,
                    category TEXT,
                    manufacturer TEXT,
                    country TEXT,
                    location TEXT,
                    listing_date TEXT,
                    description TEXT,
                    image_url TEXT,
                    delivery TEXT,
                    completeness TEXT,
                    availability TEXT,
                    last_detail_checked_at TEXT,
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
                ("system_model_exact", "TEXT"),
                ("manual_entry", "INTEGER NOT NULL DEFAULT 0"),
                ("price_eur", "REAL"),
                ("age_days", "INTEGER"),
                ("category", "TEXT"),
                ("manufacturer", "TEXT"),
                ("country", "TEXT"),
                ("location", "TEXT"),
                ("listing_date", "TEXT"),
                ("description", "TEXT"),
                ("image_url", "TEXT"),
                ("delivery", "TEXT"),
                ("completeness", "TEXT"),
                ("availability", "TEXT"),
                ("last_detail_checked_at", "TEXT"),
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
            connection.execute("CREATE INDEX IF NOT EXISTS idx_listings_last_seen ON listings(last_seen)")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_listings_source_refresh ON listings(source,last_detail_checked_at)"
            )
            connection.execute("""
                CREATE TABLE IF NOT EXISTS listing_events (
                    id INTEGER PRIMARY KEY,
                    url TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    old_value TEXT,
                    new_value TEXT,
                    FOREIGN KEY(url) REFERENCES listings(url)
                )
            """)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_listing_events_url ON listing_events(url,observed_at)"
            )
            connection.execute("""
                CREATE TABLE IF NOT EXISTS notification_history (
                    url TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    notified_at TEXT NOT NULL,
                    price_eur REAL,
                    PRIMARY KEY(url,verdict)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS crawl_queue (
                    id INTEGER PRIMARY KEY,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    url TEXT NOT NULL,
                    query TEXT,
                    page INTEGER,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT NOT NULL,
                    queued_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_error TEXT,
                    UNIQUE(source, kind, url)
                )
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS idx_crawl_queue_due
                ON crawl_queue(status, next_attempt_at, source, kind)
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS crawl_cache (
                    url TEXT PRIMARY KEY,
                    etag TEXT,
                    last_modified TEXT,
                    checked_at TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS source_state (
                    source TEXT PRIMARY KEY,
                    last_attempt_at TEXT,
                    last_request_at TEXT,
                    last_success_at TEXT,
                    status TEXT NOT NULL,
                    last_error TEXT,
                    review_url TEXT,
                    cooldown_until TEXT
                )
            """)
            source_columns = {row[1] for row in connection.execute("PRAGMA table_info(source_state)")}
            if "last_request_at" not in source_columns:
                connection.execute("ALTER TABLE source_state ADD COLUMN last_request_at TEXT")
            if "review_url" not in source_columns:
                connection.execute("ALTER TABLE source_state ADD COLUMN review_url TEXT")
            if "cooldown_until" not in source_columns:
                connection.execute("ALTER TABLE source_state ADD COLUMN cooldown_until TEXT")
            connection.execute("UPDATE crawl_queue SET status='pending' WHERE status='in_progress'")
            _migrate_listing_urls(connection)
            connection.execute("PRAGMA user_version=4")


def _record_log(level, message):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size >= LOG_MAX_BYTES:
            for generation in range(LOG_BACKUPS, 0, -1):
                source = LOG if generation == 1 else Path(f"{LOG}.{generation - 1}")
                destination = Path(f"{LOG}.{generation}")
                if source.exists():
                    source.replace(destination)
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
    with closing(_connect_db()) as connection, connection:
        for item in items:
            previous_availability = connection.execute(
                "SELECT availability FROM listings WHERE url=?",
                (item["url"],),
            ).fetchone()
            observed = bool(item.get("price_observed", True))
            previous = connection.execute(
                "SELECT price_eur FROM price_history WHERE url=? AND price_eur IS NOT NULL ORDER BY seen_at DESC, id DESC LIMIT 1",
                (item["url"],),
            ).fetchone()
            current_price = item.get("price_eur")
            previous_price = previous[0] if previous else None
            if not observed:
                change = None
                direction = "Not refreshed"
            elif previous_price is None or current_price is None:
                change = None
                direction = "First observed" if previous_price is None else "Price unavailable"
            else:
                change = round(current_price - previous_price, 2)
                direction = "Unchanged" if change == 0 else "Down" if change < 0 else "Up"
            item["previous_price_eur"] = previous_price
            item["price_change_eur"] = change
            item["price_change_direction"] = direction
            item["price_change_observed"] = observed and direction in {"Up", "Down"}
            connection.execute("""
                INSERT INTO listings(
                    url,title,model,system_model_exact,manual_entry,price,currency,price_eur,condition,category,manufacturer,country,
                    location,listing_date,description,image_url,delivery,completeness,availability,
                    last_detail_checked_at,source,snippet,first_seen,last_seen,verdict,age_days
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(url) DO UPDATE SET
                    title=excluded.title, model=excluded.model,
                    system_model_exact=excluded.system_model_exact, price=excluded.price,
                    manual_entry=MAX(listings.manual_entry,excluded.manual_entry),
                    currency=excluded.currency, price_eur=excluded.price_eur,
                    condition=excluded.condition, category=excluded.category, source=excluded.source,
                    manufacturer=COALESCE(excluded.manufacturer, listings.manufacturer),
                    country=COALESCE(excluded.country, listings.country),
                    location=COALESCE(excluded.location, listings.location),
                    listing_date=COALESCE(excluded.listing_date, listings.listing_date),
                    description=COALESCE(excluded.description, listings.description),
                    image_url=COALESCE(excluded.image_url, listings.image_url),
                    delivery=COALESCE(excluded.delivery, listings.delivery),
                    completeness=COALESCE(excluded.completeness, listings.completeness),
                    availability=COALESCE(excluded.availability, listings.availability),
                    last_detail_checked_at=COALESCE(excluded.last_detail_checked_at, listings.last_detail_checked_at),
                    snippet=excluded.snippet, last_seen=excluded.last_seen,
                    verdict=excluded.verdict, age_days=excluded.age_days
            """, (
                item["url"], item.get("title"), item.get("model"), item.get("system_model_exact"),
                int(bool(item.get("manual_entry"))),
                item.get("original_price"),
                item.get("original_currency"), item.get("price_eur"), item.get("condition"),
                item.get("category"), item.get("manufacturer"), item.get("country"), item.get("location"),
                item.get("listing_date"), (item.get("description") or "")[:4000], item.get("image_url"),
                item.get("delivery"), item.get("completeness"), item.get("availability"),
                item.get("detail_checked_at"), item.get("source"), item.get("snippet", "")[:2000],
                stamp, stamp, item.get("verdict"), item.get("age_days"),
            ))
            availability = item.get("availability")
            old_availability = previous_availability[0] if previous_availability else None
            if availability and availability != old_availability:
                connection.execute(
                    """INSERT INTO listing_events(url,observed_at,event_type,old_value,new_value)
                       VALUES(?,?,?,?,?)""",
                    (
                        item["url"],
                        stamp,
                        "availability_changed",
                        old_availability,
                        availability,
                    ),
                )
            if observed:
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


def load_recent_listings(observed_items, max_age_days=90):
    current = {item["url"]: item for item in observed_items if item.get("url")}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    setup_db()
    loaded = []
    with closing(_connect_db()) as connection:
        rows = connection.execute(
            """SELECT url,title,model,system_model_exact,manual_entry,price,currency,price_eur,condition,category,manufacturer,country,
                      location,listing_date,description,image_url,delivery,completeness,availability,
                      last_detail_checked_at,source,snippet,first_seen,last_seen,verdict,age_days
               FROM listings WHERE last_seen>=? ORDER BY last_seen DESC""",
            (cutoff,),
        ).fetchall()
        names = (
            "url", "title", "model", "system_model_exact", "manual_entry", "original_price", "original_currency", "price_eur", "condition",
            "category", "manufacturer", "country", "location", "listing_date", "description",
            "image_url", "delivery", "completeness", "availability", "detail_checked_at", "source",
            "snippet", "first_seen", "last_seen", "verdict", "age_days",
        )
        history_by_url = {}
        urls = [row[0] for row in rows]
        for offset in range(0, len(urls), 900):
            batch = urls[offset:offset + 900]
            placeholders = ",".join("?" for _ in batch)
            history_rows = connection.execute(
                f"""SELECT url,price_eur,change_eur,change_direction FROM (
                        SELECT url,price_eur,change_eur,change_direction,
                               ROW_NUMBER() OVER (PARTITION BY url ORDER BY seen_at DESC,id DESC) AS position
                        FROM price_history WHERE url IN ({placeholders})
                    ) WHERE position<=8 ORDER BY url,position""",
                batch,
            ).fetchall()
            for url, price_eur, change_eur, direction in history_rows:
                history_by_url.setdefault(url, []).append((price_eur, change_eur, direction))
        for row in rows:
            item = dict(zip(names, row))
            seen_at = None
            try:
                seen_at = datetime.fromisoformat(item["last_seen"].replace("Z", "+00:00"))
                if seen_at.tzinfo is None:
                    seen_at = seen_at.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                pass
            days_since_seen = max(0, (datetime.now(timezone.utc) - seen_at.astimezone(timezone.utc)).days) if seen_at else max_age_days + 1
            item["last_seen_days"] = days_since_seen
            if item.get("listing_date"):
                try:
                    posted = datetime.fromisoformat(item["listing_date"]).date()
                    item["age_days"] = max(0, (datetime.now(timezone.utc).date() - posted).days)
                except ValueError:
                    pass
            elif item.get("age_days") is not None:
                item["age_days"] = int(item["age_days"]) + days_since_seen
            else:
                item["age_days"] = days_since_seen
            history = list(reversed(history_by_url.get(item["url"], [])))
            item["price_history"] = [round(entry[0], 2) for entry in history if entry[0] is not None]
            latest = history[-1] if history else None
            if item["url"] in current:
                item.update(current[item["url"]])
            else:
                item["newly_discovered"] = False
                item["price_change_observed"] = False
                item["price_change_eur"] = latest[1] if latest else None
                item["price_change_direction"] = latest[2] if latest else "No history yet"
                item["verdict"] = "NEEDS VERIFICATION"
                if not item.get("availability") or not any(
                    marker in item["availability"].casefold()
                    for marker in ("unavailable", "removed", "user-provided")
                ):
                    item["availability"] = "Previously discovered; not rechecked in this scan"
            loaded.append(item)
    return loaded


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

    def sparkline(values):
        finite = [float(value) for value in values if isinstance(value, (int, float)) and math.isfinite(value)]
        if len(finite) < 2:
            return '<span class="muted">No chart yet</span>'
        low, high = min(finite), max(finite)
        spread = high - low or 1
        points = " ".join(
            f"{12 + index * 96 / (len(finite) - 1):.1f},{28 - (value - low) * 24 / spread:.1f}"
            for index, value in enumerate(finite)
        )
        color = "#59d98e" if finite[-1] < finite[0] else "#ff8585" if finite[-1] > finite[0] else "#72c8ff"
        return (
            f'<svg class="sparkline" viewBox="0 0 120 32" role="img" '
            f'aria-label="Price history from €{min(finite):,.2f} to €{max(finite):,.2f}">'
            f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2"/></svg>'
        )

    rows = []
    for item in ordered:
        url = _canonical_listing_url(item.get("url", ""))
        title = esc(item.get("title") or "Untitled listing")
        if url:
            listing = f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        else:
            listing = title
        if item.get("newly_discovered"):
            listing += '<small class="badge new">NEW</small>'
        model = esc(item.get("model") or "Model not identified")
        manufacturer = esc(item.get("manufacturer") or "Manufacturer unknown")
        source = esc(item.get("marketplace") or item.get("source") or "Unknown")
        country = esc(item.get("country") or "Unknown")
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
        history_values = item.get("price_history", [])
        history = " → ".join(f"€{value:,.2f}" for value in history_values) or "No history yet"
        confidence = item.get("confidence", "Low")
        confidence_reason = esc(item.get("confidence_reason") or "Evidence is incomplete.")
        comparison_note = esc(item.get("comparison_note") or "No reliable comparison available.")
        availability = esc(item.get("availability") or "Not verified")
        risk_flags = item.get("risk_flags") or []
        risk_markup = "".join(f"<li>{esc(flag)}</li>" for flag in risk_flags) or "<li>No additional flags recorded.</li>"
        description = esc((item.get("description") or item.get("snippet") or "")[:800])
        delivery = esc(item.get("delivery") or "Not stated")
        age = item.get("age_days") if item.get("age_days") is not None else 999999
        score = item.get("deal_score")
        title_search = " ".join((
            str(item.get("title", "")),
            str(item.get("model", "")),
            str(item.get("snippet", "")),
            str(item.get("manufacturer", "")),
        )).lower()
        details = (
            "<details><summary>Specifications &amp; evidence</summary>"
            f"<p><b>Manufacturer:</b> {manufacturer}<br>"
            f"<b>Listing date / age:</b> {esc(item.get('listing_date') or 'Unknown')} / {esc(age if age != 999999 else 'Unknown')} days<br>"
            f"<b>Delivery:</b> {delivery}<br>"
            f"<b>Comparison:</b> {comparison_note}<br>"
            f"<b>Confidence evidence:</b> {confidence_reason}</p>"
            f"<p>{description or 'No description available.'}</p>"
            f"<ul>{risk_markup}</ul></details>"
        )
        rows.append(
            f'<tr data-marketplace="{esc(source)}" data-country="{country}" data-condition="{esc(item.get("condition", "Unknown"))}" '
            f'data-verdict="{esc(verdict)}" data-category="{esc(item.get("category", "Other"))}" '
            f'data-price="{esc(amount if amount is not None else "")}" '
            f'data-score="{esc(score if score is not None else -1)}" '
            f'data-rank="{rank.get(verdict, len(rank))}" data-age="{esc(age)}" '
            f'data-search="{esc(title_search)}"><td>{listing}<small>{model}</small><small>{manufacturer}</small>{details}</td>'
            f"<td>{esc(item.get('category', 'Other'))}</td>"
            f"<td>{esc(price)}{original}</td><td>{esc(item.get('condition', 'Unknown'))}</td>"
            f'<td class="verdict {verdict_class}">{esc(verdict)}<small>Deal score: {esc(score if score is not None else "N/A")}</small></td>'
            f'<td class="confidence {esc(confidence.casefold())}">{esc(confidence)}<small>{confidence_reason}</small></td>'
            f"<td>{source}<small>{country}</small></td><td>{esc(item.get('location') or 'Unknown')}</td>"
            f"<td>{availability}</td><td>{esc(change_text)}</td>"
            f'<td>{sparkline(history_values)}<small>{esc(history)}</small></td></tr>'
        )
    error_rows = "".join(f"<li>{esc(error)}</li>" for error in errors[:100]) or "<li>None</li>"
    good_count = sum(item.get("verdict") in {"EXCELLENT DEAL", "GOOD DEAL"} for item in items)
    changed_count = sum(bool(item.get("price_change_observed")) for item in items)
    if search_failures is None:
        search_failures = len(errors)
    table_rows = "".join(rows) or '<tr><td colspan="11">No verified direct listings found during this scan.</td></tr>'
    marketplace_status = marketplace_status or {}
    source_rows = []
    for source, stats in sorted(marketplace_status.items()):
        attempted = stats.get("attempted", 0)
        succeeded = stats.get("succeeded", 0)
        candidates = stats.get("candidates", 0)
        failed = stats.get("failed", 0)
        rejected = stats.get("rejected", 0)
        disabled_reason = stats.get("disabled_reason")
        if disabled_reason:
            status_text = disabled_reason
        elif stats.get("status") == "robots_disallowed":
            status_text = "Robots policy disallowed this request; crawling stopped"
        elif stats.get("status") == "manual_attention":
            status_text = stats.get("status_text", "Human review requested; crawler paused")
        elif stats.get("status") == "blocked":
            status_text = "Source returned an access restriction; crawling stopped"
        elif attempted and failed == attempted:
            status_text = f"Search blocked/failed ({succeeded}/{attempted} direct requests succeeded)"
        elif failed:
            status_text = f"Partial failure ({succeeded}/{attempted} direct requests succeeded)"
        elif succeeded and candidates:
            status_text = (
                f"{succeeded}/{attempted} direct requests succeeded; "
                f"{candidates} listings found, {stats.get('pages_reachable', 0)} detail pages verified, "
                f"{stats.get('manual_check', 0)} need manual checking"
            )
        elif succeeded:
            status_text = f"{succeeded}/{attempted} direct requests succeeded; no listings on the pages checked"
        else:
            status_text = stats.get("status_text", "No successful direct requests")
        if rejected:
            status_text += f"; {rejected} invalid links rejected"
        review_link = ""
        review_url = stats.get("review_url")
        try:
            parsed_review_url = urlparse(review_url or "")
            expected_host = str(source).lower().removeprefix("www.")
            if (
                parsed_review_url.scheme == "https"
                and parsed_review_url.hostname
                and parsed_review_url.hostname.lower().removeprefix("www.") == expected_host
                and not parsed_review_url.username
                and not parsed_review_url.password
                and parsed_review_url.port in {None, 443}
            ):
                review_link = (
                    f'<br><a href="{esc(review_url)}" target="_blank" rel="noopener noreferrer">'
                    "Open public page for manual review</a>"
                )
        except ValueError:
            pass
        source_rows.append(
            f"<tr><td>{esc(source)}</td><td>{esc(stats.get('country', 'Unknown'))}</td>"
            f"<td>{esc(stats.get('method', 'Direct marketplace pages'))}</td>"
            f"<td>{succeeded}/{attempted}</td><td>{candidates}</td>"
            f"<td>{esc(stats.get('last_success_at') or 'None recorded')}</td>"
            f"<td>{esc(status_text)}{review_link}</td></tr>"
        )
    source_table = "".join(source_rows) or '<tr><td colspan="7">No marketplace adapters configured.</td></tr>'
    marketplace_options = sorted({item.get("marketplace") or item.get("source") or "Unknown" for item in items})
    country_options = sorted({item.get("country") or "Unknown" for item in items})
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
details{{margin-top:8px;max-width:420px}}summary{{color:#8fc7ff;cursor:pointer}}details p{{line-height:1.55;overflow-wrap:anywhere}}details ul{{padding-left:18px}}
.sparkline{{display:block;width:120px;height:32px}}.confidence{{font-weight:700}}.confidence.high{{color:#59d98e}}.confidence.medium{{color:#f2c879}}.confidence.low{{color:#b4bdcb}}
.badge{{display:inline-block;width:max-content;background:#284d3b;color:#8ce3ae;border-radius:4px;padding:3px 6px;font-weight:700}}
.verdict{{font-weight:700;white-space:nowrap}}.verdict.excellent,.verdict.good{{color:#59d98e}}
.verdict.fair{{color:#72c8ff}}.verdict.overpriced{{color:#d7c77b}}
.verdict.suspicious{{color:#ff8585}}.verdict.unknown{{color:#b4bdcb}}
.note{{background:#1a2431;border-radius:8px;padding:14px;margin:12px 0}}@media(max-width:850px){{body{{margin:10px}}table{{font-size:12px;display:block;overflow-x:auto}}th,td{{padding:7px}}}}
</style></head><body>
<h1>PC Deal Scanner <span class="muted">v{__version__}</span></h1><p class="muted">Scanned {esc(stamp)} UTC · Only sources marked active are crawled</p>
{simulation_banner}
<div class="cards"><div class="card">Total listings<b>{len(items)}</b></div>
<div class="card">Good / excellent deals<b>{good_count}</b></div>
<div class="card">New listings<b>{sum(bool(item.get("newly_discovered")) for item in items)}</b></div>
<div class="card">Price reductions<b>{sum(bool(item.get("price_change_observed") and item.get("price_change_direction") == "Down") for item in items)}</b></div>
<div class="card">Duplicates removed<b>{duplicate_count}</b></div>
<div class="card">Price changes<b>{changed_count}</b></div>
<div class="card">Failed requests<b>{search_failures}</b></div></div>
<div class="note">Deal scores are screening heuristics, not probabilities or valuations. Ratings use exact model, product category and condition, with at least {MIN_COMPARABLES} comparables across two marketplaces or a condition-specific user benchmark. Confidence describes evidence coverage. Check the listing, seller, shipping and availability before purchase.</div>
<h2>Marketplace search status</h2>
<table><thead><tr><th>Source</th><th>Country</th><th>Discovery method</th><th>Content fetches (success / attempted)</th><th>Listings found</th><th>Last successful fetch</th><th>Access and crawl status</th></tr></thead><tbody>{source_table}</tbody></table>
<div class="filters">
<input id="textFilter" type="search" placeholder="Search title or model" aria-label="Search title or model">
<input id="minPrice" type="number" min="0" step="1" placeholder="Min EUR" aria-label="Minimum price in EUR">
<input id="maxPrice" type="number" min="0" step="1" placeholder="Max EUR" aria-label="Maximum price in EUR">
<input id="minScore" type="number" min="0" max="100" step="1" placeholder="Min deal score" aria-label="Minimum deal score">
<input id="maxAge" type="number" min="0" step="1" placeholder="Max age days" aria-label="Maximum listing age in days">
<select id="marketFilter" aria-label="Filter by marketplace"><option value="">All marketplaces</option>{options(marketplace_options)}</select>
<select id="countryFilter" aria-label="Filter by country"><option value="">All countries</option>{options(country_options)}</select>
<select id="categoryFilter" aria-label="Filter by hardware category"><option value="">All categories</option>{options(category_options)}</select>
<select id="conditionFilter" aria-label="Filter by condition"><option value="">All conditions</option>{options(condition_options)}</select>
<select id="verdictFilter" aria-label="Filter by deal rating"><option value="">All ratings</option>{options(verdict_options)}</select>
<select id="sortOrder" aria-label="Sort listings"><option value="best">Best rated</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option><option value="newest">Recently listed</option></select>
<span id="visibleCount" class="muted"></span></div>
<table id="listingTable"><thead><tr><th>Listing &amp; specs</th><th>Category</th><th>Price (EUR)</th><th>Condition</th><th>Deal rating</th><th>Confidence &amp; evidence</th><th>Marketplace</th><th>Location</th><th>Availability</th><th>Price change</th><th>Price history</th></tr></thead>
<tbody>{table_rows}</tbody></table>
<h3>Scan errors and incomplete checks</h3><ul>{error_rows}</ul>
<p class="muted">Sources marked unavailable or restricted are not crawled. A reachable listing is not an endorsement; confirm its availability, condition, completeness, shipping and seller before purchase. Seller contact details are not collected.</p>
<script>
(() => {{
  const body = document.querySelector("#listingTable tbody");
  const filters = ["textFilter", "minPrice", "maxPrice", "minScore", "maxAge", "marketFilter", "countryFilter", "categoryFilter", "conditionFilter", "verdictFilter", "sortOrder"]
    .map(id => document.getElementById(id));
  const [text, minPrice, maxPrice, minScore, maxAge, market, country, category, condition, verdict, sort] = filters;
  const rows = Array.from(body.querySelectorAll("tr[data-rank]"));
  function update() {{
    const visible = rows.filter(row => {{
      const matchesText = !text.value || row.dataset.search.includes(text.value.toLowerCase());
      const amount = row.dataset.price === "" ? Number.NaN : Number(row.dataset.price);
      const matchesMin = !minPrice.value || (Number.isFinite(amount) && amount >= Number(minPrice.value));
      const matchesMax = !maxPrice.value || (Number.isFinite(amount) && amount <= Number(maxPrice.value));
      const score = Number(row.dataset.score);
      const matchesScore = !minScore.value || (Number.isFinite(score) && score >= Number(minScore.value));
      const matchesAge = !maxAge.value || Number(row.dataset.age) <= Number(maxAge.value);
      const matchesMarket = !market.value || row.dataset.marketplace === market.value;
      const matchesCountry = !country.value || row.dataset.country === country.value;
      const matchesCategory = !category.value || row.dataset.category === category.value;
      const matchesCondition = !condition.value || row.dataset.condition === condition.value;
      const matchesVerdict = !verdict.value || row.dataset.verdict === verdict.value;
      row.hidden = !(matchesText && matchesMin && matchesMax && matchesScore && matchesAge && matchesMarket && matchesCountry && matchesCategory && matchesCondition && matchesVerdict);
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

    crawl = config.get("crawl", {})
    if not isinstance(crawl, dict):
        raise ValueError("crawl must be a mapping")
    crawl_bounds = {
        "max_search_pages_per_run": (1, 200, True),
        "max_listing_details_per_run": (0, 200, True),
        "max_pages_per_query": (1, 100, True),
        "listing_refresh_hours": (1, 8760, True),
        "max_retries": (0, 5, True),
        "backoff_seconds": (1, 120, False),
        "request_timeout_seconds": (1, 120, False),
        "max_response_bytes": (10000, 25000000, True),
        "max_connections": (1, 64, True),
    }
    for key, (minimum, maximum, integer) in crawl_bounds.items():
        if key not in crawl:
            continue
        try:
            number = int(crawl[key]) if integer else float(crawl[key])
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"crawl.{key} must be between {minimum} and {maximum}") from error
        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise ValueError(f"crawl.{key} must be between {minimum} and {maximum}")
    if "enabled" in crawl and not isinstance(crawl["enabled"], bool):
        raise ValueError("crawl.enabled must be true or false")
    for key in ("user_agent",):
        if key in crawl and (not isinstance(crawl[key], str) or not crawl[key].strip()):
            raise ValueError(f"crawl.{key} must be a non-empty string")
    watchlist = crawl.get("model_watchlist", [])
    if not isinstance(watchlist, list) or any(not isinstance(value, str) or not value.strip() for value in watchlist):
        raise ValueError("crawl.model_watchlist must be a list of non-empty strings")
    category_queries = crawl.get("category_queries", {})
    if not isinstance(category_queries, dict):
        raise ValueError("crawl.category_queries must be a mapping")
    for category, terms in category_queries.items():
        if not isinstance(category, str) or not category.strip() or not isinstance(terms, list):
            raise ValueError("crawl.category_queries must map category names to lists")
        if any(not isinstance(term, str) or not term.strip() for term in terms):
            raise ValueError(f"crawl.category_queries.{category} must contain non-empty strings")

    marketplaces = config.get("marketplaces", {})
    if not isinstance(marketplaces, dict):
        raise ValueError("marketplaces must be a mapping")
    for source, settings in marketplaces.items():
        if not isinstance(source, str) or not isinstance(settings, dict):
            raise ValueError("each marketplace must map a source name to settings")
        if "enabled" in settings and not isinstance(settings["enabled"], bool):
            raise ValueError(f"marketplaces.{source}.enabled must be true or false")
        if "confirm_manual_review" in settings and not isinstance(settings["confirm_manual_review"], bool):
            raise ValueError(f"marketplaces.{source}.confirm_manual_review must be true or false")
        for key, minimum, maximum in (
            ("interval_minutes", 1, 10080),
            ("concurrency", 1, 8),
            ("max_pages_per_query", 1, 100),
        ):
            if key in settings:
                try:
                    number = int(settings[key])
                except (TypeError, ValueError, OverflowError) as error:
                    raise ValueError(f"marketplaces.{source}.{key} must be between {minimum} and {maximum}") from error
                if not minimum <= number <= maximum:
                    raise ValueError(f"marketplaces.{source}.{key} must be between {minimum} and {maximum}")
        if "min_interval_seconds" in settings:
            try:
                number = float(settings["min_interval_seconds"])
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(f"marketplaces.{source}.min_interval_seconds must be between 0.1 and 120") from error
            if not math.isfinite(number) or not 0.1 <= number <= 120:
                raise ValueError(f"marketplaces.{source}.min_interval_seconds must be between 0.1 and 120")
    notifications = config.get("desktop_notifications", {})
    if not isinstance(notifications, dict):
        raise ValueError("desktop_notifications must be a mapping")
    if "enabled" in notifications and not isinstance(notifications["enabled"], bool):
        raise ValueError("desktop_notifications.enabled must be true or false")
    if notifications.get("minimum_verdict", "EXCELLENT DEAL") not in VERDICTS:
        raise ValueError("desktop_notifications.minimum_verdict must be a recognized deal rating")
    if "max_per_scan" in notifications:
        try:
            maximum = int(notifications["max_per_scan"])
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("desktop_notifications.max_per_scan must be between 0 and 20") from error
        if not 0 <= maximum <= 20:
            raise ValueError("desktop_notifications.max_per_scan must be between 0 and 20")
    if "minimum_deal_score" in notifications:
        try:
            score = int(notifications["minimum_deal_score"])
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("desktop_notifications.minimum_deal_score must be between 0 and 100") from error
        if not 0 <= score <= 100:
            raise ValueError("desktop_notifications.minimum_deal_score must be between 0 and 100")
    if notifications.get("maximum_price_eur") is not None:
        try:
            maximum_price = float(notifications["maximum_price_eur"])
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("desktop_notifications.maximum_price_eur must be a positive number or null") from error
        if not math.isfinite(maximum_price) or maximum_price <= 0:
            raise ValueError("desktop_notifications.maximum_price_eur must be a positive number or null")
    for key in ("categories", "marketplaces"):
        values = notifications.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError(f"desktop_notifications.{key} must be a list of non-empty strings")
    if "repeat_after_hours" in notifications:
        try:
            repeat_hours = int(notifications["repeat_after_hours"])
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("desktop_notifications.repeat_after_hours must be between 1 and 8760") from error
        if not 1 <= repeat_hours <= 8760:
            raise ValueError("desktop_notifications.repeat_after_hours must be between 1 and 8760")
    verification_notifications = config.get("verification_notifications", {})
    if not isinstance(verification_notifications, dict):
        raise ValueError("verification_notifications must be a mapping")
    if "enabled" in verification_notifications and not isinstance(verification_notifications["enabled"], bool):
        raise ValueError("verification_notifications.enabled must be true or false")
    if "repeat_after_hours" in verification_notifications:
        try:
            repeat_hours = int(verification_notifications["repeat_after_hours"])
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("verification_notifications.repeat_after_hours must be between 1 and 8760") from error
        if not 1 <= repeat_hours <= 8760:
            raise ValueError("verification_notifications.repeat_after_hours must be between 1 and 8760")
    manual_file = config.get("manual_listings_file", "manual_listings.csv")
    if not isinstance(manual_file, str) or not manual_file.strip():
        raise ValueError("manual_listings_file must be a non-empty relative path")
    manual_path = Path(manual_file)
    if manual_path.is_absolute() or ".." in manual_path.parts:
        raise ValueError("manual_listings_file must stay inside the project directory")


def _read_manual_listings(config):
    filename = config.get("manual_listings_file", "manual_listings.csv")
    path = (ROOT / filename).resolve()
    if ROOT.resolve() not in path.parents:
        raise ValueError("manual_listings_file must stay inside the project directory")
    if not path.exists():
        return [], []
    if not path.is_file():
        raise ValueError("manual_listings_file must point to a CSV file")
    imported, errors = [], []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or "url" not in {name.strip().lower() for name in reader.fieldnames}:
            return [], ["Manual listings CSV is missing the required url column."]
        for line, row in enumerate(reader, 2):
            normalized = {str(key or "").strip().lower(): value for key, value in row.items()}
            url = _canonical_listing_url((normalized.get("url") or "").strip())
            if not url:
                errors.append(f"Manual listings CSV row {line}: invalid or unsupported direct listing URL.")
                continue
            title = (normalized.get("title") or "").strip()[:250]
            description = (normalized.get("description") or "").strip()[:4000]
            model_text = (normalized.get("model") or "").strip()
            product_text = " ".join((title, model_text, description))
            model = norm_model(model_text) or (model_text.upper()[:120] if model_text else norm_model(product_text))
            category = (normalized.get("category") or "").strip() or identify_category(product_text)
            explicit_condition = (normalized.get("condition") or "").strip().title()
            condition = (
                explicit_condition
                if explicit_condition in {"New", "Used", "Damaged", "Incomplete", "Unknown"}
                else _condition(" ".join((explicit_condition, product_text)))
            )
            price_text = " ".join(
                part for part in (
                    (normalized.get("price") or "").strip(),
                    (normalized.get("currency") or "").strip().upper(),
                ) if part
            )
            price, currency = parse_price(price_text)
            if price_text and price is None:
                errors.append(f"Manual listings CSV row {line}: unrecognized or invalid price.")
                continue
            parsed_url = urlparse(url)
            source = (parsed_url.hostname or "").removeprefix("www.")
            listing_date = (normalized.get("listing_date") or "").strip() or None
            age_days = None
            if listing_date:
                try:
                    date_value = datetime.fromisoformat(listing_date[:10]).date()
                    age_days = max(0, (datetime.now(timezone.utc).date() - date_value).days)
                    listing_date = date_value.isoformat()
                except ValueError:
                    errors.append(f"Manual listings CSV row {line}: listing_date must be YYYY-MM-DD.")
                    continue
            imported.append({
                "url": url,
                "title": title or model or "User-provided listing",
                "model": model,
                "category": category,
                "condition": condition,
                "price": price,
                "currency": currency,
                "price_observed": price is not None,
                "source": source,
                "marketplace": source,
                "country": _marketplace_for_host(parsed_url.hostname or "") or "Unknown",
                "location": (normalized.get("location") or "").strip()[:200],
                "listing_date": listing_date,
                "age_days": age_days,
                "description": description,
                "snippet": description[:2000],
                "delivery": (normalized.get("delivery") or "").strip()[:200] or "Not stated",
                "completeness": identify_completeness(product_text),
                "availability": "User-provided link; not fetched by the scanner.",
                "manual_entry": True,
                "system_model_exact": _system_model_key(
                    (normalized.get("system_model_exact") or "").strip()
                ) or None,
            })
    return deduplicate_items(imported), errors


def run_once(config=None, search_fn=None, detail_fn=None, sleep_fn=None, crawler_fn=None):
    """Run one resilient scan; injections keep offline operation deterministic in tests."""
    errors, items, seen = [], [], set()
    search_failures = 0
    duplicate_count = 0
    marketplace_status = {}
    items_by_url = {}
    simulation = False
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
        legacy_mode = search_fn is not None or (
            config is not None
            and "search_queries" in cfg
            and not cfg["search_queries"]
            and "crawl" not in cfg
        )
        queries = cfg.get("search_queries", []) if legacy_mode else []
        if config is not None and cfg.get("search_queries") and "crawl" not in cfg and search_fn is None:
            errors.append("Legacy Bing search_queries are not run; the local adapter crawler is now the primary discovery engine.")
    except Exception as error:
        errors.append(f"Configuration or database initialization: {type(error).__name__}: {error}")
        _record_log("ERROR", errors[-1])
        print("Scan setup failed:", errors[-1])
        make_report(items, stamp, errors, search_failures, simulation, marketplace_status)
        raise RuntimeError(errors[-1]) from error

    if not legacy_mode:
        try:
            if crawler_fn is None:
                from pcdeal.crawling import run_marketplace_crawl

                crawler_fn = run_marketplace_crawl
            result = crawler_fn(cfg, DB)
            items = list(result.items)
            errors.extend(result.errors)
            marketplace_status = result.marketplace_status
            search_failures = result.search_failures
            duplicate_count = result.duplicate_count
            with closing(_connect_db()) as connection:
                known_urls = {
                    row[0] for row in connection.execute("SELECT url FROM listings")
                }
            for item in items:
                listing_url = _canonical_listing_url(item.get("url", ""))
                if not listing_url:
                    errors.append("Crawler returned an invalid direct listing URL; item discarded.")
                    continue
                item["url"] = listing_url
                host = urlparse(listing_url).hostname or ""
                item.setdefault("source", host.removeprefix("www."))
                item.setdefault("marketplace", item["source"])
                item.setdefault("country", _marketplace_for_host(host))
                item["newly_discovered"] = listing_url not in known_urls
                original_price = item.get("price")
                original_currency = (item.get("currency") or "").upper()
                item["original_price"] = original_price
                item["original_currency"] = original_currency or None
                item["price_eur"] = to_eur(original_price, original_currency, cfg)
                if original_price is not None and item["price_eur"] is None:
                    errors.append(f"{listing_url}: unsupported or missing currency {original_currency or '(missing)'}")
            items = [item for item in items if _canonical_listing_url(item.get("url", ""))]
        except Exception as error:
            message = f"Marketplace crawl failed: {type(error).__name__}: {error}"
            errors.append(message)
            _record_log("ERROR", message)
            print(message)
            marketplace_status.setdefault("crawler", {
                "country": "Unknown", "method": "Local async crawler", "attempted": 0,
                "succeeded": 0, "failed": 1, "candidates": 0, "pages_reachable": 0,
                "manual_check": 0, "rejected": 0, "status": "error",
                "status_text": message,
            })

    if legacy_mode:
        search_fn = search_fn or search_bing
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
        manual_items, manual_errors = _read_manual_listings(cfg)
        errors.extend(manual_errors)
        if manual_items:
            with closing(_connect_db()) as connection:
                known_urls = {row[0] for row in connection.execute("SELECT url FROM listings")}
            for item in manual_items:
                item["newly_discovered"] = item["url"] not in known_urls
                item["original_price"] = item.get("price")
                item["original_currency"] = (item.get("currency") or "").upper() or None
                item["price_eur"] = to_eur(item.get("price"), item.get("currency"), cfg)
                if item.get("price") is not None and item["price_eur"] is None:
                    errors.append(f"{item['url']}: manual price currency is unsupported.")
            before_count = len(items) + len(manual_items)
            items = deduplicate_items([*items, *manual_items])
            duplicate_count += before_count - len(items)
        if cfg.get("manual_listings_file", "manual_listings.csv"):
            marketplace_status["manual-import"] = {
                "country": "User supplied",
                "method": "Local CSV; listing pages are not fetched",
                "attempted": 0,
                "succeeded": 0,
                "failed": 0,
                "candidates": len(manual_items),
                "pages_reachable": 0,
                "manual_check": len(manual_items),
                "rejected": len(manual_errors),
                "status": "manual",
                "status_text": "User-entered details only; no automated marketplace access.",
            }
    except Exception as error:
        message = f"Manual listing import failed: {type(error).__name__}: {error}"
        errors.append(message)
        _record_log("ERROR", message)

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
        items = load_recent_listings(items, int(cfg.get("max_listing_age_days", 90)))
    except Exception as error:
        message = f"Loading recent dashboard history failed: {type(error).__name__}: {error}"
        errors.append(message)
        _record_log("ERROR", message)
    if not simulation:
        try:
            from pcdeal.notifications import notify_deals

            sent = notify_deals(items, cfg, DB)
            if sent:
                _record_log("INFO", f"Sent {sent} Windows desktop deal notification(s)")
        except Exception as error:
            message = f"Desktop notification failed: {type(error).__name__}: {error}"
            errors.append(message)
            _record_log("ERROR", message)
        try:
            from pcdeal.notifications import notify_access_requests

            sent = notify_access_requests(marketplace_status, cfg, DB)
            if sent:
                _record_log("INFO", f"Sent {sent} marketplace access-review notification(s)")
        except Exception as error:
            message = f"Marketplace review notification failed: {type(error).__name__}: {error}"
            errors.append(message)
            _record_log("ERROR", message)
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
    if legacy_mode and queries and search_failures == len(queries):
        raise RuntimeError(f"All {len(queries)} configured marketplace search requests failed; see report: {OUT}")
    return items


def watch():
    try:
        config = _load_config()
        minutes = max(1, int(config.get("scan_interval_minutes", 30)))
    except Exception as error:
        print(f"Cannot read scan interval; using 30 minutes: {type(error).__name__}: {error}")
        minutes = 30

    def consume_stop_request():
        try:
            STOP_REQUEST.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError as error:
            _record_log("ERROR", f"Could not consume stop request: {error}")
            return False

    try:
        STOP_REQUEST.unlink(missing_ok=True)
    except OSError as error:
        print(f"Cannot clear an old stop request: {error}")
        _record_log("ERROR", f"Cannot clear an old stop request: {error}")
    try:
        while True:
            if consume_stop_request():
                print("Watch stopped by STOP.bat.")
                break
            try:
                run_once()
            except KeyboardInterrupt:
                raise
            except Exception as error:
                print(f"Scan cycle failed: {type(error).__name__}: {error}")
                _record_log("ERROR", f"Watch scan cycle failed: {type(error).__name__}: {error}")
            print(f"Next scan in {minutes} minutes. Use STOP.bat or Ctrl+C to stop.")
            for _ in range(minutes * 60):
                time.sleep(1)
                if consume_stop_request():
                    print("Watch stopped by STOP.bat.")
                    return
    except KeyboardInterrupt:
        print("\nWatch stopped.")


if __name__ == "__main__":
    run_once()
