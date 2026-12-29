"""Optional monthly search frequency ranks. No account settings are bundled."""
import threading
import time
from datetime import date
from pathlib import Path

from aba_source import SheetBook, load_config, normalize, closed_month

_CONFIG = Path(__file__).resolve().parent / "data" / "aba.json"
_LOCK = threading.Lock()
_CACHE = None


def _snapshot(config, end):
    """Keep only the most recent verified workbook in memory, scoped to its config."""
    global _CACHE
    with _LOCK:
        if _CACHE is not None:
            previous, day, until, data = _CACHE
            if previous == config and day == end and time.monotonic() < until:
                return data
        data = SheetBook(config).fetch(end)
        _CACHE = (config, end, time.monotonic() + 12 * 3600, data)
        return data


def lookup(keys, country, end):
    """Look up normalized complete queries for the last two published, closed months."""
    blank = dict(source="", index="", ranks={}, note="", month="", prior="")
    try:
        config = load_config(_CONFIG)
    except FileNotFoundError:
        return {**blank, "note": "未配置 ABA 月榜，本次仅使用广告数据。"}
    except (ValueError, OSError):
        return {**blank, "note": "ABA 月榜配置无效或不可读，本次仅使用广告数据。"}
    if str(country).strip().upper() != config["country"].upper():
        return {**blank, "note": "当前站点没有匹配的 ABA 月榜，未套用其他站点排名。"}
    blank.update(source=config["raw_url"], index=config["index_url"])
    try:
        day = date.fromisoformat(end).isoformat()
        data = _snapshot(config, day)
        month, prior = data["month"], data["prior_month"]
        if not {month, prior}.issubset(data["registered"]):
            return {**blank, "note": "月报目录未同时确认两个月份，暂不使用排名。"}
        ranks = {}
        for key in keys:
            item = data["terms"].get(normalize(key))
            if item and not item.get("conflict") and (item["rank"] or item["prior_rank"]):
                ranks[key] = dict(now=item["rank"], before=item["prior_rank"], row=item["row"])
        lag = f"最近可用月份为 {month}。" if month != closed_month(day) else ""
        return {**blank, "ranks": ranks, "month": month, "prior": prior,
                "checked_at": data["checked_at"],
                "note": lag + "ABA 搜索频率排名，数值越小代表相对热度越高。缺失不表示排名低。"}
    except Exception:
        # Keep the report usable and do not send CLI output or local details to the browser.
        return {**blank, "note": "未能核实 ABA 月榜，本次仅使用广告数据。"}
