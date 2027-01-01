import asyncio
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from pcdeal.marketplaces import marketplace_adapters
from pcdeal.marketplaces.base import CrawlJob, safe_host


_REDIRECTS = {301, 302, 303, 307, 308}
_RETRYABLE = {500, 502, 503, 504}
_CHALLENGE_MARKERS = (
    "captcha",
    "verify you are human",
    "unusual traffic",
    "automated requests",
    "robot check",
    "access denied",
)
_HUMAN_REVIEW_MARKERS = ("captcha", "verify you are human")


def _now():
    return datetime.now(timezone.utc)


def _stamp(value=None):
    return (value or _now()).isoformat(timespec="seconds")


def _parse_stamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
    except ValueError:
        return None


@dataclass
class CrawlOutcome:
    items: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    marketplace_status: dict = field(default_factory=dict)
    duplicate_count: int = 0

    @property
    def search_failures(self):
        return sum(int(value.get("failed", 0)) for value in self.marketplace_status.values())


@dataclass
class FetchResult:
    response: object = None
    body: str = ""
    not_modified: bool = False
    error: str = ""
    blocked: bool = False
    robots_denied: bool = False
    human_intervention: bool = False


class DomainGate:
    def __init__(self, concurrency, interval, last_request_at=None):
        self.semaphore = asyncio.Semaphore(concurrency)
        self.interval = interval
        loop = asyncio.get_running_loop()
        last_request = _parse_stamp(last_request_at)
        if last_request:
            elapsed = max(0, (_now() - last_request).total_seconds())
            self.last_request = loop.time() - elapsed
        else:
            self.last_request = None
        self.lock = asyncio.Lock()

    async def wait(self):
        async with self.lock:
            loop = asyncio.get_running_loop()
            delay = (
                self.last_request + self.interval - loop.time()
                if self.last_request is not None
                else 0
            )
            if delay > 0:
                await asyncio.sleep(delay)
            self.last_request = loop.time()


class CrawlEngine:
    def __init__(self, config, db_path):
        self.config = config
        self.crawl_config = config.get("crawl", {})
        self.db_path = Path(db_path)
        self.user_agent = self.crawl_config.get(
            "user_agent",
            "PCDealScanner/2.0 (+https://github.com/423452rrf3e435t/pc-deal-scanner)",
        )
        self.timeout = float(self.crawl_config.get("request_timeout_seconds", config.get("request_timeout_seconds", 20)))
        self.max_connections = int(self.crawl_config.get("max_connections", 8))
        self.max_retries = int(self.crawl_config.get("max_retries", 2))
        self.backoff = float(self.crawl_config.get("backoff_seconds", 4))
        self.max_body_bytes = int(self.crawl_config.get("max_response_bytes", 4_000_000))
        self.robots = {}
        self.gates = {}
        self.source_blocked = set()
        self.outcome = CrawlOutcome()
        self.candidates = {}
        self.seen_in_scan = set()
        self.client = None

    @contextmanager
    def _connection(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.db_path, timeout=15)
        connection.execute("PRAGMA busy_timeout=15000")
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _status(self, adapter):
        return self.outcome.marketplace_status.setdefault(adapter.source, adapter.report_status())

    def _load_prior_status(self, adapter, status):
        with self._connection() as connection:
            row = connection.execute(
                "SELECT last_success_at,last_attempt_at,status,last_error,last_request_at,review_url,cooldown_until "
                "FROM source_state WHERE source=?",
                (adapter.source,),
            ).fetchone()
        if row:
            status["last_success_at"] = row[0]
            status["last_attempt_at"] = row[1]
            status["last_request_at"] = row[4]
            status["last_recorded_status"] = row[2]
            status["review_url"] = row[5]
            status["cooldown_until"] = row[6]
        else:
            status["last_success_at"] = None
            status["last_attempt_at"] = None
            status["last_request_at"] = None
            status["review_url"] = None
            status["cooldown_until"] = None

    def _save_source_state(self, adapter, status, error=None):
        stamp = _stamp()
        last_success = status.get("last_success_at")
        with self._connection() as connection, connection:
            connection.execute(
                """INSERT INTO source_state(
                       source,last_attempt_at,last_success_at,status,last_error,review_url,cooldown_until
                   ) VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(source) DO UPDATE SET
                     last_attempt_at=excluded.last_attempt_at,
                     last_success_at=COALESCE(excluded.last_success_at,source_state.last_success_at),
                     status=excluded.status,last_error=excluded.last_error,
                     review_url=excluded.review_url,cooldown_until=excluded.cooldown_until""",
                (
                    adapter.source, stamp, last_success, status.get("status", "unknown"),
                    error, status.get("review_url"), status.get("cooldown_until"),
                ),
            )
        status["last_attempt_at"] = stamp

    def _record_request(self, adapter):
        stamp = _stamp()
        status = self._status(adapter)
        status["last_request_at"] = stamp
        with self._connection() as connection, connection:
            connection.execute(
                """INSERT INTO source_state(source,last_attempt_at,last_request_at,status)
                   VALUES(?,?,?,'active')
                   ON CONFLICT(source) DO UPDATE SET
                     last_attempt_at=excluded.last_attempt_at,
                     last_request_at=excluded.last_request_at""",
                (adapter.source, stamp, stamp),
            )

    def _enqueue(self, job, interval_minutes, initial_delay=0):
        stamp = _stamp()
        next_time = _stamp(_now() + timedelta(seconds=initial_delay))
        with self._connection() as connection, connection:
            row = connection.execute(
                "SELECT id,status,next_attempt_at FROM crawl_queue WHERE source=? AND kind=? AND url=?",
                (job.source, job.kind, job.url),
            ).fetchone()
            if row is None:
                connection.execute(
                    """INSERT INTO crawl_queue(
                           source,kind,url,query,page,status,attempts,next_attempt_at,queued_at,updated_at
                       ) VALUES(?,?,?,?,?,'pending',0,?,?,?)""",
                    (job.source, job.kind, job.url, job.query, job.page, next_time, stamp, stamp),
                )
                return
            due = _parse_stamp(row[2])
            if row[1] == "paused" or (row[1] in {"done", "blocked"} and (due is None or due <= _now())):
                connection.execute(
                    """UPDATE crawl_queue SET status='pending',attempts=0,next_attempt_at=?,
                       updated_at=?,last_error=NULL,query=?,page=? WHERE id=?""",
                    (next_time, stamp, job.query, job.page, row[0]),
                )

    def _pause_removed_queries(self, adapter, active_queries):
        stamp = _stamp()
        with self._connection() as connection, connection:
            rows = connection.execute(
                "SELECT id,query FROM crawl_queue WHERE source=? AND kind='search' AND status IN ('pending','done')",
                (adapter.source,),
            ).fetchall()
            obsolete = [row[0] for row in rows if row[1] not in active_queries]
            connection.executemany(
                "UPDATE crawl_queue SET status='paused',updated_at=? WHERE id=?",
                [(stamp, job_id) for job_id in obsolete],
            )

    def _due_jobs(self, source, kind, limit):
        stamp = _stamp()
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT id,source,kind,url,query,page,attempts
                   FROM crawl_queue
                   WHERE source=? AND kind=? AND status='pending' AND next_attempt_at<=?
                ORDER BY CASE WHEN page>1 THEN 0 ELSE 1 END,next_attempt_at,queued_at,id LIMIT ?""",
                (source, kind, stamp, limit),
            ).fetchall()
        return rows

    def _mark_job(self, job_id, status, next_time=None, error=None, attempts=None):
        stamp = _stamp()
        with self._connection() as connection, connection:
            if attempts is None:
                connection.execute(
                    """UPDATE crawl_queue SET status=?,updated_at=?,last_error=?,
                       next_attempt_at=COALESCE(?,next_attempt_at) WHERE id=?""",
                    (status, stamp, error, next_time, job_id),
                )
            else:
                connection.execute(
                    """UPDATE crawl_queue SET status=?,attempts=?,updated_at=?,last_error=?,
                       next_attempt_at=COALESCE(?,next_attempt_at) WHERE id=?""",
                    (status, attempts, stamp, error, next_time, job_id),
                )

    def _cached_headers(self, url):
        with self._connection() as connection:
            row = connection.execute(
                "SELECT etag,last_modified FROM crawl_cache WHERE url=?",
                (url,),
            ).fetchone()
        headers = {}
        if row:
            if row[0]:
                headers["If-None-Match"] = row[0]
            if row[1]:
                headers["If-Modified-Since"] = row[1]
        return headers

    def _save_cache(self, url, response):
        stamp = _stamp()
        with self._connection() as connection, connection:
            if response.status_code == 304:
                connection.execute(
                    """INSERT INTO crawl_cache(url,etag,last_modified,checked_at) VALUES(?,?,?,?)
                       ON CONFLICT(url) DO UPDATE SET
                         etag=COALESCE(excluded.etag,crawl_cache.etag),
                         last_modified=COALESCE(excluded.last_modified,crawl_cache.last_modified),
                         checked_at=excluded.checked_at""",
                    (url, response.headers.get("ETag"), response.headers.get("Last-Modified"), stamp),
                )
            else:
                connection.execute(
                    """INSERT INTO crawl_cache(url,etag,last_modified,checked_at) VALUES(?,?,?,?)
                       ON CONFLICT(url) DO UPDATE SET etag=excluded.etag,
                         last_modified=excluded.last_modified,checked_at=excluded.checked_at""",
                    (url, response.headers.get("ETag"), response.headers.get("Last-Modified"), stamp),
                )

    async def _request_body(self, url, headers):
        if not hasattr(self.client, "stream"):
            response = await self.client.get(
                url,
                headers=headers,
                timeout=self.timeout,
                follow_redirects=False,
            )
            body = getattr(response, "text", "")
            if len(body.encode("utf-8", errors="ignore")) > self.max_body_bytes:
                return response, "", "response exceeded configured size limit"
            return response, body, ""

        async with self.client.stream(
            "GET",
            url,
            headers=headers,
            timeout=self.timeout,
            follow_redirects=False,
        ) as response:
            body = ""
            content_type = response.headers.get("Content-Type", "").lower()
            if response.status_code < 400 and response.status_code != 304 and (
                "html" in content_type or "text" in content_type
            ):
                declared_size = response.headers.get("Content-Length")
                if declared_size:
                    try:
                        if int(declared_size) > self.max_body_bytes:
                            return response, "", "response exceeded configured size limit"
                    except ValueError:
                        pass
                chunks = []
                total_size = 0
                async for chunk in response.aiter_bytes():
                    total_size += len(chunk)
                    if total_size > self.max_body_bytes:
                        return response, "", "response exceeded configured size limit"
                    chunks.append(chunk)
                body = b"".join(chunks).decode(response.encoding or "utf-8", errors="replace")
            return response, body, ""

    async def _load_robots(self, adapter):
        status = self._status(adapter)
        robots_url = f"https://{adapter.source}/robots.txt"
        for _ in range(4):
            try:
                gate = self.gates[adapter.source]
                async with gate.semaphore:
                    await gate.wait()
                    self._record_request(adapter)
                    response = await self.client.get(robots_url, timeout=self.timeout, follow_redirects=False)
            except httpx.RequestError as error:
                status["status"] = "rules_unavailable"
                status["status_text"] = f"Could not read robots.txt ({type(error).__name__}); fail-closed."
                return None
            if response.status_code not in _REDIRECTS:
                break
            destination = urljoin(robots_url, response.headers.get("Location", ""))
            if safe_host(destination) != adapter.source or urlparse(destination).path != "/robots.txt":
                status["status"] = "rules_unavailable"
                status["status_text"] = "robots.txt redirect left the verified host or path; fail-closed."
                return None
            robots_url = destination
        else:
            status["status"] = "rules_unavailable"
            status["status_text"] = "robots.txt redirect limit exceeded; fail-closed."
            return None
        if response.status_code != 200:
            status["status"] = "rules_unavailable"
            status["status_text"] = f"robots.txt returned HTTP {response.status_code}; fail-closed."
            return None
        parser = RobotFileParser()
        parser.set_url(robots_url)
        parser.parse(response.text.splitlines())
        delay = parser.crawl_delay(self.user_agent) or parser.crawl_delay("*") or 0
        self.gates[adapter.source].interval = max(
            self.gates[adapter.source].interval,
            float(delay),
        )
        status["robots_status"] = "allowed"
        status["method"] = adapter.method
        return parser

    async def _get(self, adapter, url):
        status = self._status(adapter)
        parser = self.robots.get(adapter.source)
        if parser is None or not parser.can_fetch(self.user_agent, url):
            status["status"] = "robots_disallowed"
            status["status_text"] = "robots.txt does not allow this URL; request not sent."
            return FetchResult(robots_denied=True, error="robots.txt disallowed URL")
        gate = self.gates[adapter.source]
        current = url
        attempt_counted = False
        for redirect_count in range(4):
            for attempt in range(self.max_retries + 1):
                try:
                    async with gate.semaphore:
                        await gate.wait()
                        if adapter.source in self.source_blocked:
                            return FetchResult(error="source paused after an access restriction", blocked=True)
                        if not attempt_counted:
                            status["attempted"] += 1
                            attempt_counted = True
                        self._record_request(adapter)
                        response, body, body_error = await self._request_body(
                            current,
                            self._cached_headers(current) if redirect_count == 0 else {},
                        )
                except httpx.RequestError as error:
                    if attempt < self.max_retries:
                        await asyncio.sleep(self.backoff * (attempt + 1))
                        continue
                    return FetchResult(error=f"{type(error).__name__}: {error}")
                if response.status_code in _REDIRECTS:
                    if redirect_count == 3:
                        return FetchResult(error="too many redirects")
                    destination = urljoin(current, response.headers.get("Location", ""))
                    if (
                        urlparse(destination).hostname not in {adapter.source, f"www.{adapter.source}"}
                        or not (adapter.is_search_url(destination) or adapter.is_listing_url(destination))
                        or not parser.can_fetch(self.user_agent, destination)
                    ):
                        return FetchResult(error="redirect left the allowed marketplace paths")
                    current = destination
                    break
                if response.status_code == 304:
                    self._save_cache(current, response)
                    return FetchResult(response=response, not_modified=True)
                if response.status_code in {401, 403, 429}:
                    status["status"] = "blocked"
                    if response.status_code == 429:
                        status["cooldown_seconds"] = self._retry_after(response)
                        status["cooldown_until"] = _stamp(
                            _now() + timedelta(seconds=status["cooldown_seconds"])
                        )
                        status["status_text"] = (
                            "HTTP 429 rate limit; source paused until "
                            f"{status['cooldown_until']} UTC."
                        )
                    else:
                        status["status_text"] = f"HTTP {response.status_code} access restriction; source paused."
                    self.source_blocked.add(adapter.source)
                    return FetchResult(response=response, error=f"HTTP {response.status_code}", blocked=True)
                if response.status_code in _RETRYABLE and attempt < self.max_retries:
                    await asyncio.sleep(self.backoff * (attempt + 1))
                    continue
                if response.status_code in {404, 410}:
                    return FetchResult(response=response, error=f"HTTP {response.status_code}")
                if response.status_code >= 400:
                    return FetchResult(response=response, error=f"HTTP {response.status_code}")
                content_type = response.headers.get("Content-Type", "").lower()
                if "html" not in content_type and "text" not in content_type:
                    return FetchResult(response=response, error="response was not an HTML/text page")
                if body_error:
                    return FetchResult(response=response, error=body_error)
                challenge_text = body[:10000].casefold()
                if any(marker in challenge_text for marker in _CHALLENGE_MARKERS):
                    human_intervention = any(marker in challenge_text for marker in _HUMAN_REVIEW_MARKERS)
                    status["status"] = "manual_attention" if human_intervention else "blocked"
                    status["status_text"] = (
                        "Human verification was requested. The source is paused. Review its terms and complete any legitimate action manually; the scanner will not reuse browser credentials or bypass access controls."
                        if human_intervention
                        else "Anti-bot/access restriction detected; source paused without circumvention."
                    )
                    status["review_url"] = current if human_intervention else None
                    self.source_blocked.add(adapter.source)
                    return FetchResult(
                        response=response,
                        error="human verification required" if human_intervention else "access restriction page detected",
                        blocked=True,
                        human_intervention=human_intervention,
                    )
                self._save_cache(current, response)
                return FetchResult(response=response, body=body)
            else:
                return FetchResult(error="request retry loop exhausted")
        return FetchResult(error="redirect limit exceeded")

    @staticmethod
    def _retry_after(response):
        value = response.headers.get("Retry-After", "").strip()
        if value.isdigit():
            return max(900, int(value))
        if value:
            try:
                date = parsedate_to_datetime(value)
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                return max(900, int((date - _now()).total_seconds()))
            except (TypeError, ValueError, OverflowError):
                pass
        return 900

    def _set_job_due(self, job_id, interval_minutes):
        next_time = _stamp(_now() + timedelta(minutes=interval_minutes))
        self._mark_job(job_id, "done", next_time=next_time)

    async def _search_job(self, adapter, row, interval_minutes, max_pages):
        job_id, _source, _kind, url, query, page, attempts = row
        status = self._status(adapter)
        if adapter.source in self.source_blocked:
            self._mark_job(job_id, "blocked", error=status.get("status_text"))
            return
        self._mark_job(job_id, "in_progress", attempts=attempts + 1)
        result = await self._get(adapter, url)
        if result.robots_denied:
            self.source_blocked.add(adapter.source)
            self.outcome.errors.append(f"{adapter.source} search page not requested: robots.txt disallows it.")
            self._mark_job(
                job_id,
                "blocked",
                next_time=_stamp(_now() + timedelta(minutes=interval_minutes)),
                error=result.error,
                attempts=attempts + 1,
            )
            self._save_source_state(adapter, status, error=result.error)
            return
        if result.not_modified:
            status["succeeded"] += 1
            status["last_success_at"] = _stamp()
            self._save_source_state(adapter, status)
            self._set_job_due(job_id, interval_minutes)
            return
        if result.blocked and result.error == "source paused after an access restriction":
            self._mark_job(job_id, "blocked", error=status.get("status_text"))
            return
        if result.error:
            status["failed"] += 1
            message = f"{adapter.source} search {query!r} page {page}: {result.error}"
            self.outcome.errors.append(message)
            if result.human_intervention:
                status["manual_check"] += 1
                self._mark_job(job_id, "paused", error=result.error, attempts=attempts + 1)
                self._save_source_state(adapter, status, error=result.error)
                return
            retry_delay = int(status.get("cooldown_seconds", 900)) if result.blocked else min(3600, self.backoff * (attempts + 1))
            self._mark_job(
                job_id,
                "blocked" if result.blocked else "pending",
                next_time=_stamp(_now() + timedelta(seconds=retry_delay)),
                error=result.error,
                attempts=attempts + 1,
            )
            self._save_source_state(adapter, status, error=result.error)
            return
        try:
            listings, pages = adapter.parse_search(result.body, url)
        except Exception as error:
            status["failed"] += 1
            message = f"{adapter.source} result parser failed on page {page}: {type(error).__name__}: {error}"
            self.outcome.errors.append(message)
            self._mark_job(job_id, "pending", next_time=_stamp(_now() + timedelta(minutes=interval_minutes)), error=message)
            self._save_source_state(adapter, status, error=message)
            return
        status["succeeded"] += 1
        status["last_success_at"] = _stamp()
        new_count = 0
        for item in listings:
            canonical = item["url"]
            if canonical in self.seen_in_scan:
                self.outcome.duplicate_count += 1
                existing = self.candidates[canonical]
                if item.get("snippet") and item["snippet"] not in existing.get("snippet", ""):
                    existing["snippet"] = " ".join((existing.get("snippet", ""), item["snippet"])).strip()[:4000]
                if item.get("price_observed") and item.get("price") is not None:
                    existing["price"] = item["price"]
                    existing["currency"] = item.get("currency")
                    existing["price_observed"] = True
                continue
            self.seen_in_scan.add(canonical)
            self.candidates[canonical] = item
            new_count += 1
        status["candidates"] += new_count
        for next_page in pages:
            if next_page <= max_pages and next_page > int(page):
                page_url = adapter.search_url(query, next_page)
                self._enqueue(
                    CrawlJob(adapter.source, "search", page_url, query, next_page),
                    interval_minutes,
                )
        self._set_job_due(job_id, interval_minutes)
        self._save_source_state(adapter, status)

    def _enqueue_due_details(self, adapter, interval_hours):
        refresh_after = timedelta(hours=interval_hours)
        now = _now()
        for item in self.candidates.values():
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT last_detail_checked_at,manual_entry FROM listings WHERE url=?",
                    (item["url"],),
                ).fetchone()
            if row and row[1]:
                continue
            last_checked = _parse_stamp(row[0]) if row else None
            if last_checked and now - last_checked < refresh_after:
                continue
            self._enqueue(CrawlJob(adapter.source, "detail", item["url"]), interval_hours * 60)

    def _enqueue_due_database_details(self, adapter, interval_hours, limit=500):
        cutoff = _stamp(_now() - timedelta(days=int(self.config.get("max_listing_age_days", 90))))
        cutoff_checked = _stamp(_now() - timedelta(hours=interval_hours))
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT url FROM listings
                   WHERE source=? AND last_seen>=?
                     AND manual_entry=0
                     AND (last_detail_checked_at IS NULL OR last_detail_checked_at<=?)
                   ORDER BY COALESCE(last_detail_checked_at,''),last_seen DESC
                   LIMIT ?""",
                (adapter.source, cutoff, cutoff_checked, limit),
            ).fetchall()
        for (url,) in rows:
            self._enqueue(CrawlJob(adapter.source, "detail", url), interval_hours * 60)

    def _mark_listing_unavailable(self, url, reason):
        stamp = _stamp()
        with self._connection() as connection, connection:
            row = connection.execute(
                "SELECT availability FROM listings WHERE url=?",
                (url,),
            ).fetchone()
            if not row:
                return
            availability = f"Unavailable: {reason}"
            if row[0] != availability:
                connection.execute(
                    """INSERT INTO listing_events(url,observed_at,event_type,old_value,new_value)
                       VALUES(?,?,?,?,?)""",
                    (url, stamp, "availability_changed", row[0], availability),
                )
            connection.execute(
                "UPDATE listings SET availability=?,last_detail_checked_at=? WHERE url=?",
                (availability, stamp, url),
            )

    def _candidate_from_database(self, adapter, url):
        with self._connection() as connection:
            row = connection.execute(
                """SELECT url,title,model,system_model_exact,manual_entry,price,currency,condition,category,manufacturer,country,
                          location,listing_date,description,image_url,delivery,completeness,
                          source,snippet,age_days,last_detail_checked_at
                   FROM listings WHERE url=?""",
                (url,),
            ).fetchone()
        if not row:
            return None
        names = (
            "url", "title", "model", "system_model_exact", "manual_entry", "price", "currency", "condition", "category", "manufacturer",
            "country", "location", "listing_date", "description", "image_url", "delivery",
            "completeness", "source", "snippet", "age_days", "detail_checked_at",
        )
        item = dict(zip(names, row))
        item["marketplace"] = adapter.source
        item["price_observed"] = False
        return item

    async def _detail_job(self, adapter, row, refresh_hours):
        job_id, _source, _kind, url, _query, _page, attempts = row
        status = self._status(adapter)
        if adapter.source in self.source_blocked:
            self._mark_job(job_id, "blocked", error=status.get("status_text"))
            return
        candidate = self.candidates.get(url) or self._candidate_from_database(adapter, url)
        if not candidate:
            self._mark_job(job_id, "done", next_time=_stamp(_now() + timedelta(hours=refresh_hours)), error="listing no longer exists in local database")
            return
        self._mark_job(job_id, "in_progress", attempts=attempts + 1)
        result = await self._get(adapter, url)
        if result.robots_denied:
            self.source_blocked.add(adapter.source)
            status["manual_check"] += 1
            candidate["availability"] = "Detail page not fetched because robots.txt disallows it"
            self.candidates[url] = candidate
            self.outcome.errors.append(f"{adapter.source} listing detail not requested: robots.txt disallows it.")
            self._mark_job(
                job_id,
                "blocked",
                next_time=_stamp(_now() + timedelta(hours=refresh_hours)),
                error=result.error,
                attempts=attempts + 1,
            )
            self._save_source_state(adapter, status, error=result.error)
            return
        if result.not_modified:
            status["succeeded"] += 1
            status["pages_reachable"] += 1
            candidate["availability"] = "Listing page unchanged (HTTP 304)"
            candidate["detail_checked_at"] = _stamp()
            candidate["price_observed"] = False
            self.candidates[url] = candidate
            self._mark_job(job_id, "done", next_time=_stamp(_now() + timedelta(hours=refresh_hours)))
            self._save_source_state(adapter, status)
            return
        if result.blocked and result.error == "source paused after an access restriction":
            self._mark_job(job_id, "blocked", error=status.get("status_text"))
            return
        if result.response is not None and result.response.status_code in {404, 410}:
            status["succeeded"] += 1
            status["rejected"] += 1
            status["unavailable"] = status.get("unavailable", 0) + 1
            self._mark_listing_unavailable(
                url,
                f"HTTP {result.response.status_code}",
            )
            self.outcome.errors.append(f"{url}: listing returned HTTP {result.response.status_code}; omitted as unavailable.")
            self._mark_job(job_id, "done", next_time=_stamp(_now() + timedelta(hours=refresh_hours)))
            self._save_source_state(adapter, status)
            self.candidates.pop(url, None)
            return
        if result.error:
            status["failed"] += 1
            status["manual_check"] += 1
            candidate["availability"] = f"Detail page not verified ({result.error})"
            self.candidates[url] = candidate
            self.outcome.errors.append(f"{url}: {result.error}")
            if result.human_intervention:
                self._mark_job(job_id, "paused", error=result.error, attempts=attempts + 1)
                self._save_source_state(adapter, status, error=result.error)
                return
            self._mark_job(
                job_id,
                "blocked" if result.blocked else "pending",
                next_time=_stamp(_now() + timedelta(seconds=int(status.get("cooldown_seconds", 900)) if result.blocked else self.backoff * (attempts + 1))),
                error=result.error,
                attempts=attempts + 1,
            )
            self._save_source_state(adapter, status, error=result.error)
            return
        if adapter.is_expired(result.body):
            status["succeeded"] += 1
            status["rejected"] += 1
            status["unavailable"] = status.get("unavailable", 0) + 1
            self._mark_listing_unavailable(url, "marketplace page indicates removal or expiry")
            self.outcome.errors.append(f"{url}: listing page indicates that the listing is no longer available.")
            self._mark_job(job_id, "done", next_time=_stamp(_now() + timedelta(hours=refresh_hours)))
            self._save_source_state(adapter, status)
            self.candidates.pop(url, None)
            return
        try:
            enriched = adapter.parse_detail(result.body, candidate)
        except Exception as error:
            status["failed"] += 1
            status["manual_check"] += 1
            candidate["availability"] = "Detail parse failed; manual verification required"
            self.candidates[url] = candidate
            message = f"{url}: detail parser failed: {type(error).__name__}: {error}"
            self.outcome.errors.append(message)
            self._mark_job(job_id, "pending", next_time=_stamp(_now() + timedelta(hours=refresh_hours)), error=message)
            self._save_source_state(adapter, status, error=message)
            return
        status["succeeded"] += 1
        status["pages_reachable"] += 1
        self.candidates[url] = enriched
        self._mark_job(job_id, "done", next_time=_stamp(_now() + timedelta(hours=refresh_hours)))
        self._save_source_state(adapter, status)

    async def run(self):
        adapters = marketplace_adapters(self.config)
        for adapter in adapters:
            status = self._status(adapter)
            self._load_prior_status(adapter, status)
        if not self.crawl_config.get("enabled", True):
            for status in self.outcome.marketplace_status.values():
                if status.get("status") == "active":
                    status.update(status="disabled", status_text="Crawling disabled in local configuration.")
            return self.outcome

        headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "lv,en;q=0.8",
        }
        limits = httpx.Limits(
            max_connections=self.max_connections,
            max_keepalive_connections=min(self.max_connections, 8),
            keepalive_expiry=20,
        )
        timeout = httpx.Timeout(
            self.timeout,
            connect=min(self.timeout, 10.0),
        )
        async with httpx.AsyncClient(
            headers=headers,
            follow_redirects=False,
            limits=limits,
            timeout=timeout,
        ) as client:
            self.client = client
            active_adapters = [adapter for adapter in adapters if adapter.active]
            for adapter in active_adapters:
                settings = self.config.get("marketplaces", {}).get(adapter.source, {})
                status = self._status(adapter)
                if (
                    status.get("last_recorded_status") == "manual_attention"
                    and not settings.get("confirm_manual_review", False)
                ):
                    status.update(
                        status="manual_attention",
                        status_text=(
                            "Paused after a human-verification challenge. Review source rules and the public site manually, then set "
                            f"marketplaces.{adapter.source}.confirm_manual_review: true only if continued automated access is permitted."
                        ),
                    )
                    self.source_blocked.add(adapter.source)
                    continue
                if status.get("last_recorded_status") == "manual_attention":
                    status.update(
                        status="active",
                        status_text="Manual review confirmed; retrying permitted public requests.",
                        review_url=None,
                    )
                cooldown_until = _parse_stamp(status.get("cooldown_until"))
                if cooldown_until and cooldown_until > _now():
                    status.update(
                        status="rate_limited",
                        status_text=f"Source cooldown remains active until {status['cooldown_until']} UTC.",
                    )
                    self.source_blocked.add(adapter.source)
                    continue
                status["cooldown_until"] = None
                settings = self.config.get("marketplaces", {}).get(adapter.source, {})
                self.gates[adapter.source] = DomainGate(
                    int(settings.get("concurrency", 1)),
                    float(settings.get("min_interval_seconds", 3)),
                    self._status(adapter).get("last_request_at"),
                )
                parser = await self._load_robots(adapter)
                if parser is not None:
                    self.robots[adapter.source] = parser
                    settings = self.config.get("marketplaces", {}).get(adapter.source, {})
                    interval_minutes = int(settings.get("interval_minutes", self.config.get("scan_interval_minutes", 60)))
                    seed_jobs = adapter.seed_jobs(self.config)
                    active_queries = {job.query for job in seed_jobs}
                    self._pause_removed_queries(adapter, active_queries)
                    for job in seed_jobs:
                        self._enqueue(job, interval_minutes)

            max_searches = int(self.crawl_config.get("max_search_pages_per_run", 12))
            for adapter in active_adapters:
                if adapter.source not in self.robots or adapter.source in self.source_blocked:
                    continue
                settings = self.config.get("marketplaces", {}).get(adapter.source, {})
                interval_minutes = int(settings.get("interval_minutes", self.config.get("scan_interval_minutes", 60)))
                max_pages = int(settings.get(
                    "max_pages_per_query",
                    self.crawl_config.get("max_pages_per_query", 3),
                ))
                remaining = max_searches
                while remaining > 0 and adapter.source not in self.source_blocked:
                    jobs = self._due_jobs(adapter.source, "search", remaining)
                    if not jobs:
                        break
                    await asyncio.gather(*(
                        self._search_job(adapter, row, interval_minutes, max_pages)
                        for row in jobs
                    ))
                    remaining -= len(jobs)

            for adapter in active_adapters:
                if adapter.source not in self.robots:
                    continue
                refresh_hours = int(self.crawl_config.get("listing_refresh_hours", 24))
                self._enqueue_due_details(adapter, refresh_hours)
                self._enqueue_due_database_details(adapter, refresh_hours)
                limit = int(self.crawl_config.get("max_listing_details_per_run", 10))
                jobs = self._due_jobs(adapter.source, "detail", limit)
                if adapter.source not in self.source_blocked:
                    await asyncio.gather(*(
                        self._detail_job(adapter, row, refresh_hours)
                        for row in jobs
                    ))

        for adapter in active_adapters:
            status = self._status(adapter)
            if status.get("status") == "active" and status.get("attempted", 0) == 0:
                status["status_text"] = "No requests due; waiting for the configured marketplace schedule."
            elif status.get("status") == "active":
                status["status_text"] = "Checked public pages with robots rules and configured request pacing."
        self.outcome.items = list(self.candidates.values())
        return self.outcome


def run_marketplace_crawl(config, db_path):
    return asyncio.run(CrawlEngine(config, db_path).run())
