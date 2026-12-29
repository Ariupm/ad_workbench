"""Read two configured monthly ABA sheets through the local Lark CLI."""
import csv
import io
import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from unicodedata import normalize as unicode_normalize
from urllib.parse import urlsplit


def load_config(path):
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    required = ("profile", "token", "country", "raw_sheet", "index_sheet", "raw_url", "index_url")
    optional = ("workbook_title", "raw_title", "index_title")
    if not isinstance(cfg, dict) or any(not isinstance(cfg.get(k), str) or not cfg[k].strip()
                                        for k in required + tuple(k for k in optional if k in cfg)):
        raise ValueError("缺少月榜配置字段")
    for name in ("profile", "token", "raw_sheet", "index_sheet"):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}", cfg[name]):
            raise ValueError("月榜配置标识格式不正确")
    if cfg["raw_sheet"] == cfg["index_sheet"]:
        raise ValueError("排名与目录应分别配置")
    for name in ("raw_url", "index_url"):
        url = urlsplit(cfg[name])
        if url.scheme != "https" or not url.hostname or url.username is not None:
            raise ValueError("需要有效的 HTTPS 链接")
    return {k: cfg[k] for k in required + optional if k in cfg}


def normalize(text):
    return " ".join(unicode_normalize("NFKC", text or "").casefold().split())


def closed_month(day):
    tomorrow = date.fromisoformat(day) + timedelta(days=1)
    return (tomorrow.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def _column(n):
    if not isinstance(n, int) or n <= 0:
        raise ValueError("无效列号")
    name = ""
    while n:
        n, index = divmod(n - 1, 26)
        name = chr(65 + index) + name
    return name


def _month_columns(head):
    titles, labels = head[1], head[2]
    title = next(text for text in titles.values() if "ABA排名" in text)
    years = re.findall(r"20\d\d", title)
    if not years:
        raise ValueError("月榜缺少年份")
    year, month, section = int(years[0]), None, ""
    months, growth = {}, {}
    for col, value in labels.items():
        section = titles[col].strip() or section
        match = re.fullmatch(r"(\d{1,2})月", value.strip())
        if not match:
            continue
        n = int(match[1])
        if "ABA排名" in section:
            if not 1 <= n <= 12 or (month and n != month % 12 + 1):
                raise ValueError("月榜月份不连续")
            if month == 12:
                year += 1
            month = n
            months[f"{year}-{n:02}"] = col
        elif "环比" in section:
            growth[col] = n
    if len(months) < 2 or year != int(years[-1]):
        raise ValueError("月榜表头不完整")
    pairs = list(months)[1:]
    rates = dict(zip(pairs, growth)) if [int(m[-2:]) for m in pairs] == list(growth.values()) else {}
    return months, rates


def _rank(value):
    value = value.strip()
    if re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.0+)?", value):
        return int(value.split(".")[0].replace(",", "")) or None
    return None


class SheetBook:
    def __init__(self, config):
        self.cfg = config

    def _read(self, sheet=None, ref=None):
        cli = shutil.which("lark-cli.cmd") or shutil.which("lark-cli")
        if not cli:
            raise RuntimeError("需要安装 lark-cli")
        args = [cli, "--profile", self.cfg["profile"], "sheets",
                "+workbook-info" if sheet is None else "+csv-get",
                "--as", "bot", "--spreadsheet-token", self.cfg["token"]]
        if sheet is not None:
            args += ["--sheet-id", sheet, "--range", ref]
        env = dict(os.environ, LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1", LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1")
        result = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, timeout=25,
                                env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError("无法读取月榜")
        envelope = json.loads(result.stdout)
        if envelope.get("ok") is not True or envelope.get("identity") != "bot":
            raise RuntimeError("未核实机器人身份")
        data = envelope["data"]
        if data.get("token") != self.cfg["token"] or data.get("revision") is None:
            raise RuntimeError("未核实工作簿或版本")
        return data

    def _range(self, sheet, first, last, start, end, revision):
        if start > end:
            raise ValueError("空表")
        ref = f"{first}{start}:{last}{end}"
        data = self._read(sheet, ref)
        if data["revision"] != revision:
            raise RuntimeError("读取过程中版本发生变化")
        if data.get("has_more") or data.get("truncated"):
            if start == end:
                raise RuntimeError("月榜数据被截断")
            mid = (start + end) // 2
            return {**self._range(sheet, first, last, start, mid, revision),
                    **self._range(sheet, first, last, mid + 1, end, revision)}
        cols = data["col_indices"]
        if (data["actual_range"] != ref or cols[0] != first or cols[-1] != last
                or data["row_indices"] != list(range(start, end + 1))):
            raise RuntimeError("读取范围不完整")
        raw = re.sub(r"(?m)^\[row=(\d+)\] ", r"\1,", data["annotated_csv"])
        rows = {}
        for row in csv.reader(io.StringIO(raw), strict=True):
            if len(row) != len(cols) + 1 or not row[0].isdigit() or int(row[0]) in rows:
                raise RuntimeError("列数或行号冲突")
            rows[int(row[0])] = dict(zip(cols, row[1:]))
        if list(rows) != data["row_indices"]:
            raise RuntimeError("行号不完整")
        return rows

    def fetch(self, day):
        meta = self._read()
        tabs = {tab["sheet_id"]: tab for tab in meta["sheets"]}
        raw, index = self.cfg["raw_sheet"], self.cfg["index_sheet"]
        for key, actual in (("workbook_title", meta.get("title")),
                            ("raw_title", tabs[raw].get("sheet_name")),
                            ("index_title", tabs[index].get("sheet_name"))):
            if key in self.cfg and self.cfg[key] != actual:
                raise RuntimeError("配置与工作簿不符")
        rev, last = meta["revision"], tabs[raw]["row_count"]
        head = self._range(raw, "A", _column(tabs[raw]["column_count"]), 1, 2, rev)
        columns, growth = _month_columns(head)
        reports = self._range(index, "A", "B", 1, tabs[index]["row_count"], rev)
        registered = sorted({r["A"].strip() for r in reports.values()
                             if re.fullmatch(r"20\d\d-\d\d", r["A"].strip())
                             and r["A"].strip() in r["B"] and "ABA" in r["B"]})
        months = [m for m in columns if m <= closed_month(day)]
        if len(months) < 2:
            raise RuntimeError("缺少可比完整月份")
        prior, month = months[-2:]
        names = self._range(raw, "A", "A", 3, last, rev)
        values = self._range(raw, columns[prior], columns[month], 3, last, rev)
        gc = growth.get(month)
        rates = self._range(raw, gc, gc, 3, last, rev) if gc else {}
        terms = {}
        for num, name in names.items():
            term = normalize(name["A"])
            if not term:
                continue
            if term in terms:
                terms[term] = {"conflict": True}
                continue
            before, now = [_rank(values[num][columns[m]]) for m in (prior, month)]
            rate = rates.get(num, {}).get(gc, "").strip()
            conflict = bool(before and now and re.fullmatch(r"[+-]?\d+(?:\.\d+)?%", rate)
                            and abs(float(rate[:-1]) - (before - now) * 100 / before) > .51)
            terms[term] = dict(row=num, rank=now, prior_rank=before, conflict=conflict)
        if not any(r.get("rank") for r in terms.values()):
            raise RuntimeError("未找到当月排名")
        return dict(month=month, prior_month=prior, registered=registered, terms=terms,
                    checked_at=datetime.now().astimezone().isoformat(timespec="minutes"))
