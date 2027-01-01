import re, time, sqlite3, csv, html, json, logging, base64
from pathlib import Path
from urllib.parse import quote_plus, urlparse, parse_qs, unquote
from datetime import datetime, timezone
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "listings.sqlite3"
OUT = ROOT / "output" / "latest.html"
LOG = ROOT / "output" / "scanner.log"

# Keep these deliberately broad. Model normalization makes comparable groups.
MODEL_PATTERNS = [
    r"RTX\s?5090", r"RTX\s?5080", r"RTX\s?5070\s?Ti", r"RTX\s?5070", r"RTX\s?5060\s?Ti", r"RTX\s?5060",
    r"RTX\s?4090", r"RTX\s?4080\s?Super", r"RTX\s?4080", r"RTX\s?4070\s?Ti\s?Super", r"RTX\s?4070\s?Ti", r"RTX\s?4070\s?Super", r"RTX\s?4070", r"RTX\s?4060\s?Ti", r"RTX\s?4060",
    r"RTX\s?3090\s?Ti", r"RTX\s?3090", r"RTX\s?3080\s?Ti", r"RTX\s?3080", r"RTX\s?3070\s?Ti", r"RTX\s?3070", r"RTX\s?3060\s?Ti", r"RTX\s?3060",
    r"RX\s?7900\s?XTX", r"RX\s?7900\s?XT", r"RX\s?7800\s?XT", r"RX\s?7700\s?XT", r"RX\s?7600",
    r"Ryzen\s?9\s?9950X3D", r"Ryzen\s?9\s?9950X", r"Ryzen\s?7\s?9800X3D", r"Ryzen\s?7\s?7800X3D", r"Ryzen\s?7\s?5800X3D",
    r"Ryzen\s?9\s?7950X", r"Ryzen\s?9\s?7900X", r"Ryzen\s?9\s?5950X", r"Ryzen\s?9\s?5900X",
    r"Ryzen\s?7\s?9700X", r"Ryzen\s?7\s?7700X", r"Ryzen\s?7\s?7700", r"Ryzen\s?7\s?5700X3D", r"Ryzen\s?7\s?5700X", r"Ryzen\s?7\s?3700X",
    r"Ryzen\s?5\s?9600X", r"Ryzen\s?5\s?7600X", r"Ryzen\s?5\s?7600", r"Ryzen\s?5\s?7500F", r"Ryzen\s?5\s?5600X", r"Ryzen\s?5\s?5600",
    r"Core\s?i9[- ]?14900K", r"Core\s?i7[- ]?14700K", r"Core\s?i7[- ]?13700K", r"Core\s?i5[- ]?14600K", r"Core\s?i7[- ]?12700K",
    r"EPYC\s?9654", r"EPYC\s?Rome", r"Xeon\s?Gold", r"Threadripper",
    r"DDR5", r"DDR4", r"ECC\s?DDR5", r"RTX\s?A6000", r"RTX\s?A5000"
]
PATTERNS = [(re.compile(p, re.I), p.upper().replace(r"\s?", " ").replace(r"\s", " ")) for p in MODEL_PATTERNS]

def norm_model(text):
    t = text.replace("_", " ")
    for rx, label in PATTERNS:
        m = rx.search(t)
        if m:
            return re.sub(r"\s+", " ", m.group(0)).upper().replace("CORE ", "")
    # For complete PCs / generic parts keep a useful title key, but don't compare unlike products.
    return ""

def parse_price(text):
    # Avoid interpreting specs such as 12GB/750W as prices. Require currency symbol/code.
    patterns = [
        (r"€\s?([\d][\d\s.,]*)", "EUR"), (r"([\d][\d\s.,]*)\s?€", "EUR"),
        (r"([\d][\d\s.,]*)\s?(?:PLN|zł)", "PLN"), (r"zł\s?([\d][\d\s.,]*)", "PLN"),
        (r"([\d][\d\s.,]*)\s?(?:EUR)", "EUR"), (r"\$\s?([\d][\d\s.,]*)", "USD")
    ]
    for pat, cur in patterns:
        m = re.search(pat, text, re.I)
        if m:
            raw = m.group(1).replace(" ", "")
            # Locale normalization: 1.299,99 -> 1299.99; 1,299.99 -> 1299.99
            if "," in raw and "." in raw:
                raw = raw.replace(".", "").replace(",", ".") if raw.rfind(",") > raw.rfind(".") else raw.replace(",", "")
            elif "," in raw:
                parts = raw.split(",")
                raw = "".join(parts) if len(parts[-1]) == 3 else ".".join(parts)
            elif "." in raw:
                parts = raw.split(".")
                if len(parts[-1]) == 3: raw = "".join(parts)
            try:
                val = float(raw)
                if 5 <= val <= 100000: return round(val, 2), cur
            except ValueError:
                pass
    return None, None


def unwrap_bing_url(href):
    """Resolve Bing's /ck/a tracking URLs to the actual destination."""
    try:
        u = urlparse(href)
        if "bing.com" not in (u.hostname or "").lower():
            return href
        params = parse_qs(u.query)
        target = (params.get("u") or params.get("url") or [""])[0]
        target = unquote(target)
        if target.startswith("a1"):
            token = target[2:]
            token += "=" * (-len(token) % 4)
            decoded = base64.urlsafe_b64decode(token.encode()).decode("utf-8", "ignore")
            if decoded.startswith(("http://", "https://")):
                return decoded
        if target.startswith(("http://", "https://")):
            return target
    except Exception:
        pass
    return href

def is_item_url(url):
    """Allow only known marketplace listing URL patterns; reject search engines."""
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        path = p.path.lower()
        if not host or any(x in path for x in ["/search", "/catalog", "/category", "/kategorija"]):
            return False
        if host == "skelbiu.lt" or host.endswith(".skelbiu.lt"):
            return bool(re.search(r"/skelbimai/[^/]+-\d+\\.html?$", path))
        if host == "vinted.lt" or host.endswith(".vinted.lt"):
            return bool(re.search(r"/items/\d+", path))
        if host == "ss.lv" or host.endswith(".ss.lv"):
            return "/msg/" in path
        if host == "olx.pl" or host.endswith(".olx.pl"):
            return "/d/oferta/" in path
        if host == "osta.ee" or host.endswith(".osta.ee"):
            return bool(re.search(r"\d{6,}", path))
        return False
    except Exception:
        return False

def search_bing(query, cfg):
    """Search Bing and unwrap its redirect URLs before validating listing links."""
    url = "https://www.bing.com/search?q=" + quote_plus(query) + "&count=" + str(cfg.get("max_results_per_query", 20))
    headers = {
        "User-Agent": cfg.get("user_agent", "Mozilla/5.0"),
        "Accept-Language": "en-US,en;q=0.9"
    }
    r = requests.get(url, headers=headers, timeout=cfg.get("request_timeout_seconds", 20))
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    found, seen = [], set()
    for li in soup.select("li.b_algo"):
        a = li.select_one("h2 a")
        if not a or not a.get("href"):
            continue
        link = unwrap_bing_url(a["href"])
        # Some Bing results include nested tracking redirects; unwrap once more.
        link = unwrap_bing_url(link)
        if not link.startswith(("http://", "https://")) or not is_item_url(link):
            continue
        if link in seen:
            continue
        seen.add(link)
        title = a.get_text(" ", strip=True)
        snippet_el = li.select_one(".b_caption p") or li.select_one("p")
        snippet = snippet_el.get_text(" ", strip=True) if snippet_el else ""
        full = title + " " + snippet
        price, cur = parse_price(full)
        found.append({"url": link, "title": title, "snippet": snippet, "price": price, "currency": cur})
    return found

def page_details(item, cfg):
    # Read only public listing pages. Failure does not discard search result.
    try:
        r = requests.get(item["url"], headers={"User-Agent": cfg.get("user_agent", "Mozilla/5.0")}, timeout=cfg.get("request_timeout_seconds", 20))
        if r.status_code >= 400: return item
        soup = BeautifulSoup(r.text, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else item["title"]
        text = soup.get_text(" ", strip=True)[:12000]
        if title and len(title) > len(item["title"]): item["title"] = title[:250]
        if not item.get("price"):
            p, c = parse_price(text[:6000])
            if p: item["price"], item["currency"] = p, c
        item["snippet"] = (item.get("snippet", "") + " " + text[:700]).strip()
        low = text.lower()
        item["condition"] = "New" if any(x in low for x in ["new", "brand new", "naujas", "jauns", "nowy"]) else "Used"
        if any(x in low for x in ["sold", "removed", "not available", "parduotas", "pārdots"]):
            item["availability"] = "Possibly sold/removed"
        else: item["availability"] = "Check seller page"
    except Exception:
        item["condition"] = "Unknown"
        item["availability"] = "Page could not be checked"
    item["model"] = norm_model(item["title"] + " " + item.get("snippet", ""))
    item["source"] = urlparse(item["url"]).netloc.replace("www.", "")
    return item

def load_benchmarks():
    out = {}
    path = ROOT / "benchmarks.csv"
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(line for line in f if not line.lstrip().startswith("#")):
                try: out[(row["model"].strip().upper(), row["currency"].strip().upper())] = float(row["reference_price"])
                except Exception: pass
    return out

def verdicts(items, cfg):
    benchmarks = load_benchmarks()
    groups = {}
    for x in items:
        if x.get("model") and x.get("price") and x.get("currency"):
            groups.setdefault((x["model"], x["currency"]), []).append(x["price"])
    for x in items:
        x["verdict"] = "Needs comparison"
        model, price, cur = x.get("model"), x.get("price"), x.get("currency")
        if not price or not cur: x["verdict"] = "Price unverified"; continue
        ref = benchmarks.get((model or "", cur))
        source = "your benchmark"
        if ref is None and model and len(groups.get((model, cur), [])) >= 3:
            vals = sorted(groups[(model, cur)])
            ref = vals[len(vals)//2]
            source = "scan median"
        if ref is None: continue
        ratio = price / ref if ref else 1
        x["reference"] = round(ref, 2)
        x["reference_source"] = source
        if ratio <= .75: x["verdict"] = "Good deal"
        elif ratio <= .90: x["verdict"] = "Worth checking"
        elif ratio <= 1.10: x["verdict"] = "Fair price"
        else: x["verdict"] = "Expensive"
    return items

def save(items):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with sqlite3.connect(DB) as c:
        for x in items:
            c.execute("""INSERT INTO listings(url,title,model,price,currency,condition,source,snippet,first_seen,last_seen,verdict)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(url) DO UPDATE SET title=excluded.title, model=excluded.model, price=excluded.price,
            currency=excluded.currency, condition=excluded.condition, source=excluded.source,
            snippet=excluded.snippet, last_seen=excluded.last_seen, verdict=excluded.verdict""",
            (x["url"], x.get("title"), x.get("model"), x.get("price"), x.get("currency"), x.get("condition"),
             x.get("source"), x.get("snippet","")[:1000], now, now, x.get("verdict")))
    return now

def make_report(items, stamp, errors):
    def esc(s): return html.escape(str(s or ""))
    rows = []
    rank = {"Good deal":0, "Worth checking":1, "Fair price":2, "Expensive":3, "Needs comparison":4, "Price unverified":5}
    for x in sorted(items, key=lambda a:(rank.get(a.get("verdict"),9), a.get("price") or 1e12)):
        price = f'{x["price"]:,.2f} {x["currency"]}' if x.get("price") else "Unknown"
        ref = f'{x.get("reference")} {x.get("currency")} ({x.get("reference_source")})' if x.get("reference") else "—"
        rows.append(f"""<tr><td><a href="{esc(x['url'])}" target="_blank" rel="noopener">{esc(x.get('title'))}</a><small>{esc(x.get('model'))} · {esc(x.get('source'))}</small></td>
        <td>{esc(price)}</td><td>{esc(x.get('condition','Unknown'))}</td><td class="v {esc(x.get('verdict'))}">{esc(x.get('verdict'))}</td><td>{esc(ref)}</td><td>{esc(x.get('availability','Check listing'))}</td></tr>""")
    err_html = "".join(f"<li>{esc(e)}</li>" for e in errors)
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
    <title>PC Deal Scanner</title><style>
    body{{font:14px Segoe UI,Arial;background:#10151d;color:#e8edf5;margin:28px}}h1{{font-size:25px}}.muted,small{{color:#9ba9bb}}table{{border-collapse:collapse;width:100%;margin-top:18px}}th,td{{padding:12px;border-bottom:1px solid #293443;text-align:left;vertical-align:top}}th{{color:#9ba9bb}}a{{color:#8fc7ff}}small{{display:block;margin-top:5px}}.v{{font-weight:700}}.Good\\ deal{{color:#59d98e}}.Worth\\ checking{{color:#f3cb68}}.Expensive{{color:#ff8585}}.box{{padding:14px;background:#1a2431;border-radius:8px;margin:12px 0}}@media(max-width:850px){{body{{margin:10px}}table{{font-size:12px}}th,td{{padding:7px}}}}
    </style></head><body><h1>PC Deal Scanner</h1><p class="muted">Scanned {esc(stamp)} · {len(items)} unique listings · Stored locally</p>
    <div class="box">A “Good deal” requires a user benchmark or at least 3 same-model listings in the same currency. Otherwise the scanner refuses to guess.</div>
    <table><thead><tr><th>Listing</th><th>Price</th><th>Condition</th><th>Verdict</th><th>Compared with</th><th>Availability</th></tr></thead><tbody>{''.join(rows) or '<tr><td colspan="6">No direct listings found. Try again later or adjust config.yaml.</td></tr>'}</tbody></table>
    <h3>Search errors</h3><ul>{err_html or '<li>None</li>'}</ul><p class="muted">Verify seller, exact model, condition, shipping and availability before paying.</p></body></html>"""
    OUT.write_text(doc, encoding="utf-8")

def run_once():
    import yaml
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    setup_db()
    all_items, errors, seen = [], [], set()
    for i, query in enumerate(cfg.get("search_queries", []), 1):
        try:
            print(f"[{i}/{len(cfg['search_queries'])}] Searching: {query}")
            results = search_bing(query, cfg)
            for x in results:
                if x["url"] in seen: continue
                seen.add(x["url"])
                all_items.append(page_details(x, cfg))
                time.sleep(0.35)
        except Exception as e:
            errors.append(f"{query}: {type(e).__name__}: {e}")
            print("  Search failed:", e)
        time.sleep(0.6)
    all_items = verdicts(all_items, cfg)
    stamp = save(all_items)
    make_report(all_items, stamp, errors)
    good = sum(x.get("verdict") == "Good deal" for x in all_items)
    print(f"\nFinished: {len(all_items)} listings, {good} good-deal flags.")
    print(f"Report: {OUT}")
    return all_items

def watch():
    import yaml
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    mins = max(5, int(cfg.get("scan_interval_minutes", 30)))
    while True:
        try: run_once()
        except KeyboardInterrupt: break
        except Exception as e: print("Scan error:", e)
        print(f"Next scan in {mins} minutes. Press Ctrl+C to stop.")
        time.sleep(mins * 60)
