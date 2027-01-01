import sqlite3
import platform
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path


_RANK = {
    "EXCELLENT DEAL": 0,
    "GOOD DEAL": 1,
    "FAIR PRICE": 2,
    "OVERPRICED": 3,
    "SUSPICIOUS": 4,
    "NEEDS VERIFICATION": 5,
}


def notify_deals(items, config, db_path=None):
    settings = config.get("desktop_notifications", {})
    if not settings.get("enabled") or platform.system() != "Windows":
        return 0
    threshold = settings.get("minimum_verdict", "EXCELLENT DEAL")
    if threshold not in _RANK:
        raise ValueError(f"Unknown desktop notification rating: {threshold}")
    maximum = max(0, min(20, int(settings.get("max_per_scan", 3))))
    if not maximum:
        return 0
    minimum_score = int(settings.get("minimum_deal_score", 80))
    maximum_price = settings.get("maximum_price_eur")
    categories = {value.casefold() for value in settings.get("categories", [])}
    marketplaces = {value.casefold() for value in settings.get("marketplaces", [])}
    repeat_after = int(settings.get("repeat_after_hours", 72))
    database = Path(db_path or Path(__file__).resolve().parents[1] / "data" / "listings.sqlite3")
    database.parent.mkdir(parents=True, exist_ok=True)
    from winotify import Notification

    def qualifies(item):
        score = item.get("deal_score")
        if score is None:
            score = {
            "EXCELLENT DEAL": 95,
            "GOOD DEAL": 80,
            "FAIR PRICE": 55,
            "OVERPRICED": 25,
            }.get(item.get("verdict"))
        if score is None or score < minimum_score:
            return False
        if (
            item.get("verdict") not in _RANK
            or _RANK[item["verdict"]] > _RANK[threshold]
            or not item.get("url")
        ):
            return False
        if maximum_price is not None:
            try:
                if item.get("price_eur") is None or float(item["price_eur"]) > float(maximum_price):
                    return False
            except (TypeError, ValueError, OverflowError):
                return False
        if categories and (item.get("category") or "").casefold() not in categories:
            return False
        if marketplaces and (item.get("marketplace") or "").casefold() not in marketplaces:
            return False
        return True

    qualifying = [item for item in items if qualifies(item)]
    qualifying.sort(key=lambda item: (
        _RANK.get(item.get("verdict"), len(_RANK)),
        item.get("price_eur") if item.get("price_eur") is not None else float("inf"),
    ))
    sent = 0
    for item in qualifying[:maximum]:
        stamp = datetime.now(timezone.utc)
        notified_at = stamp.isoformat(timespec="seconds")
        previous = None
        with closing(sqlite3.connect(database, timeout=15)) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS notification_history (
                    url TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    notified_at TEXT NOT NULL,
                    price_eur REAL,
                    PRIMARY KEY(url,verdict)
                )"""
            )
            previous = connection.execute(
                "SELECT notified_at,price_eur FROM notification_history WHERE url=? AND verdict=?",
                (item.get("url", ""), item["verdict"]),
            ).fetchone()
        if previous:
            try:
                previous_time = datetime.fromisoformat(previous[0].replace("Z", "+00:00"))
                if previous_time.tzinfo is None:
                    previous_time = previous_time.replace(tzinfo=timezone.utc)
            except ValueError:
                previous_time = stamp - timedelta(hours=repeat_after)
            price_improved = (
                item.get("price_eur") is not None
                and previous[1] is not None
                and item["price_eur"] < previous[1]
            )
            if stamp - previous_time < timedelta(hours=repeat_after) and not price_improved:
                continue
        title = str(item.get("title") or item.get("model") or "Hardware listing")[:150]
        price = item.get("price_eur")
        message = f"{item.get('verdict')} · {item.get('marketplace', 'marketplace')}"
        if price is not None:
            message += f" · €{price:,.2f}"
        if item.get("confidence"):
            message += f" · {item['confidence']} confidence"
        if item.get("comparison_note"):
            message += f" · {item['comparison_note']}"
        Notification(
            app_id="PC Deal Scanner",
            title=title,
            msg=message[:250],
        ).show()
        with closing(sqlite3.connect(database, timeout=15)) as connection, connection:
            connection.execute(
                """INSERT INTO notification_history(url,verdict,notified_at,price_eur)
                   VALUES(?,?,?,?)
                   ON CONFLICT(url,verdict) DO UPDATE SET
                     notified_at=excluded.notified_at,price_eur=excluded.price_eur""",
                (item.get("url", ""), item["verdict"], notified_at, price),
            )
        sent += 1
    return sent


def notify_access_requests(marketplace_status, config, db_path=None):
    settings = config.get("verification_notifications", {})
    if not settings.get("enabled", False) or platform.system() != "Windows":
        return 0
    repeat_after = int(settings.get("repeat_after_hours", 24))
    database = Path(db_path or Path(__file__).resolve().parents[1] / "data" / "listings.sqlite3")
    database.parent.mkdir(parents=True, exist_ok=True)
    from winotify import Notification

    sent = 0
    for source, status in marketplace_status.items():
        if status.get("status") != "manual_attention":
            continue
        url = f"access://{source}"
        stamp = datetime.now(timezone.utc)
        with closing(sqlite3.connect(database, timeout=15)) as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS notification_history (
                    url TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    notified_at TEXT NOT NULL,
                    price_eur REAL,
                    PRIMARY KEY(url,verdict)
                )"""
            )
            previous = connection.execute(
                "SELECT notified_at FROM notification_history WHERE url=? AND verdict='MANUAL REVIEW'",
                (url,),
            ).fetchone()
        if previous:
            try:
                previous_time = datetime.fromisoformat(previous[0].replace("Z", "+00:00"))
                if previous_time.tzinfo is None:
                    previous_time = previous_time.replace(tzinfo=timezone.utc)
                if stamp - previous_time < timedelta(hours=repeat_after):
                    continue
            except ValueError:
                pass
        Notification(
            app_id="PC Deal Scanner — access review",
            title=f"{source} paused for review",
            msg="The site requested human verification. Review its terms and access rules; the scanner will not bypass controls or reuse browser credentials.",
        ).show()
        with closing(sqlite3.connect(database, timeout=15)) as connection, connection:
            connection.execute(
                """INSERT INTO notification_history(url,verdict,notified_at,price_eur)
                   VALUES(?,'MANUAL REVIEW',?,NULL)
                   ON CONFLICT(url,verdict) DO UPDATE SET notified_at=excluded.notified_at""",
                (url, stamp.isoformat(timespec="seconds")),
            )
        sent += 1
    return sent
