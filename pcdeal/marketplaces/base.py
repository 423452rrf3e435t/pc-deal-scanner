from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class CrawlJob:
    source: str
    kind: str
    url: str
    query: str = ""
    page: int = 1


class DisabledAdapter:
    def __init__(self, source, country, reason, reference, status="disabled"):
        self.source = source
        self.country = country
        self.reason = reason
        self.reference = reference
        self.access_status = status
        self.active = False

    def report_status(self):
        return {
            "country": self.country,
            "method": "Not crawled",
            "status": self.access_status,
            "status_text": self.reason,
            "disabled_reason": self.reason,
            "reference": self.reference,
            "attempted": 0,
            "succeeded": 0,
            "failed": 0,
            "candidates": 0,
            "pages_reachable": 0,
            "manual_check": 0,
            "rejected": 0,
        }


def safe_host(url):
    try:
        parsed = urlparse(url)
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 443}
        ):
            return ""
        return (parsed.hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""
