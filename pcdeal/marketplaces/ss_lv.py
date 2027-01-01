import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

from pcdeal.marketplaces.base import CrawlJob, safe_host
from pcdeal.marketplaces.query_plan import build_search_terms


class SsLvAdapter:
    source = "ss.lv"
    country = "Latvia"
    method = "Public SS.lv search and listing pages"
    reference = "https://www.ss.lv/robots.txt"
    access_status = "active"

    def __init__(self, enabled=True):
        self.active = bool(enabled)
        self.reason = "Disabled by local configuration" if not self.active else ""

    def report_status(self):
        return {
            "country": self.country,
            "method": self.method,
            "status": "active" if self.active else "disabled",
            "status_text": self.reason or "Public pages are checked against robots.txt and low-rate limits.",
            "disabled_reason": self.reason or None,
            "reference": self.reference,
            "attempted": 0,
            "succeeded": 0,
            "failed": 0,
            "candidates": 0,
            "pages_reachable": 0,
            "manual_check": 0,
            "rejected": 0,
        }

    @staticmethod
    def is_search_url(url):
        if safe_host(url) != "ss.lv":
            return False
        path = urlparse(url).path.lower().rstrip("/")
        return bool(re.fullmatch(r"/lv/search-result(?:/page\d+\.html)?", path))

    @staticmethod
    def is_listing_url(url):
        if safe_host(url) != "ss.lv":
            return False
        path = urlparse(url).path.lower().rstrip("/")
        return bool(re.fullmatch(r"/msg/(?:lv|ru)/(?:[^/]+/){2,5}[a-z0-9-]{4,}\.html", path))

    @staticmethod
    def search_url(query, page=1):
        path = "/lv/search-result/" if page == 1 else f"/lv/search-result/page{page}.html"
        return "https://www.ss.lv" + path + "?" + urlencode({"q": query})

    def seed_jobs(self, config):
        if not self.active:
            return []
        return [
            CrawlJob(self.source, "search", self.search_url(term), term)
            for _category, term in build_search_terms(config)
        ]

    def parse_search(self, document, page_url):
        from pcdeal.scanner import (
            _condition,
            identify_category,
            identify_completeness,
            identify_manufacturer,
            norm_model,
            parse_price,
        )

        soup = BeautifulSoup(document, "html.parser")
        listings, by_url = [], {}
        for row in soup.select('tr[id^="tr_"]'):
            anchor = row.select_one("td.msg2 a[href*='/msg/'], a[href*='/msg/']")
            if not anchor:
                continue
            listing_url = urljoin("https://www.ss.lv", anchor.get("href", ""))
            if not self.is_listing_url(listing_url):
                continue
            listing_url = self.canonical_url(listing_url)
            title_cell = row.select_one("td.msg2")
            title = (
                anchor.get("title", "").strip()
                or anchor.get_text(" ", strip=True)
                or (title_cell.get_text(" ", strip=True) if title_cell else "")
            )
            price_cell = row.select_one("td.ads_price, td.msga2-o")
            price, currency = parse_price(price_cell.get_text(" ", strip=True) if price_cell else "")
            snippet = row.get_text(" ", strip=True)
            if listing_url in by_url:
                existing = by_url[listing_url]
                if snippet and snippet not in existing["snippet"]:
                    existing["snippet"] = " ".join((existing["snippet"], snippet))[:4000]
                if price is not None:
                    existing["price"], existing["currency"] = price, currency
                    existing["price_observed"] = True
                continue
            product_text = f"{title} {snippet}"
            item = {
                "url": listing_url,
                "title": title[:250],
                "snippet": snippet[:2000],
                "price": price,
                "currency": currency,
                "source": self.source,
                "marketplace": self.source,
                "country": self.country,
                "model": norm_model(product_text),
                "category": identify_category(product_text),
                "condition": _condition(product_text),
                "manufacturer": identify_manufacturer(product_text),
                "completeness": identify_completeness(product_text),
                "price_observed": price is not None,
                "availability": "Direct listing URL found in live search results; detail pending",
            }
            listings.append(item)
            by_url[listing_url] = item

        pages = set()
        for anchor in soup.select('a[href*="/search-result/page"]'):
            href = urljoin(page_url, anchor.get("href", ""))
            parsed = urlparse(href)
            page_match = re.search(r"/page(\d+)\.html$", parsed.path, re.I)
            if (
                page_match
                and self.is_search_url(href)
                and parse_qs(parsed.query).get("q", [""])[0]
                == parse_qs(urlparse(page_url).query).get("q", [""])[0]
            ):
                pages.add(int(page_match.group(1)))
        return listings, sorted(pages)

    @staticmethod
    def canonical_url(url):
        parsed = urlparse(url)
        return "https://ss.lv" + parsed.path.rstrip("/")

    @staticmethod
    def _labeled_value(soup, labels):
        accepted = {label.casefold().rstrip(":") for label in labels}
        for row in soup.select("tr"):
            cells = row.find_all(["td", "th"], recursive=False)
            if len(cells) < 2:
                continue
            label = cells[0].get_text(" ", strip=True).casefold().rstrip(":")
            if label in accepted:
                return cells[1].get_text(" ", strip=True)
        return ""

    @staticmethod
    def _listing_date(value):
        match = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", value or "")
        if not match:
            return None
        try:
            return datetime(
                int(match.group(3)), int(match.group(2)), int(match.group(1)),
                tzinfo=timezone.utc,
            ).date().isoformat()
        except ValueError:
            return None

    def parse_detail(self, document, candidate):
        from pcdeal.scanner import (
            _condition,
            identify_category,
            identify_completeness,
            identify_manufacturer,
            norm_model,
            parse_price,
        )

        soup = BeautifulSoup(document, "html.parser")
        title_tag = soup.find("title")
        title = candidate.get("title") or (title_tag.get_text(" ", strip=True) if title_tag else "")
        description_node = soup.select_one("#msg_div_msg")
        meta_description = soup.select_one('meta[name="description"], meta[property="og:description"]')
        description = (
            description_node.get_text(" ", strip=True)
            if description_node
            else meta_description.get("content", "") if meta_description else ""
        )
        price_node = soup.select_one("td.ads_price")
        price, currency = parse_price(price_node.get_text(" ", strip=True) if price_node else "")
        if price is not None:
            candidate["price"], candidate["currency"] = price, currency
            candidate["price_observed"] = True
        date_text = self._labeled_value(soup, {"Datums", "Date"})
        listing_date = self._listing_date(date_text)
        age_days = None
        if listing_date:
            posted = datetime.fromisoformat(listing_date).replace(tzinfo=timezone.utc)
            age_days = max(0, (datetime.now(timezone.utc).date() - posted.date()).days)
        location = self._labeled_value(soup, {"Vieta", "Location"})
        image = soup.select_one('meta[property="og:image"]')
        image_url = image.get("content", "") if image else ""
        image_host = safe_host(image_url)
        if image_host != "ss.lv" and not image_host.endswith(".ss.lv"):
            image_url = ""
        full_text = " ".join((title, description))
        candidate.update({
            "title": title[:250],
            "snippet": description[:2000] or candidate.get("snippet", ""),
            "description": description[:4000],
            "location": location[:200],
            "listing_date": listing_date,
            "age_days": age_days,
            "image_url": image_url,
            "condition": _condition(full_text),
            "model": norm_model(full_text),
            "category": identify_category(full_text),
            "manufacturer": identify_manufacturer(full_text),
            "completeness": identify_completeness(full_text),
            "delivery": (
                "Delivery mentioned; confirm with seller"
                if re.search(r"\b(?:piegāde|delivery|piegādā|pakomāts)\b", description, re.I)
                else "Not stated on page"
            ),
            "availability": "Listing detail page verified",
            "detail_checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        if candidate["condition"] == "Unknown":
            candidate["condition"] = _condition(candidate.get("title", "") + " " + candidate.get("snippet", ""))
        return candidate

    @staticmethod
    def is_expired(document):
        text = BeautifulSoup(document, "html.parser").get_text(" ", strip=True).casefold()
        return any(marker in text for marker in (
            "sludinājums nav atrasts",
            "sludinājums ir dzēsts",
            "sludinājums izdzēsts",
            "ad not found",
        ))
