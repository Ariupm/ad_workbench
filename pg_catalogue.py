"""Read-only PostgreSQL catalogue for the local search term application.

Only a live database handle is retained. The metadata cache contains object
names and column types, never connection settings, defaults, samples or rows.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import threading

import catalog

_BASE = Path(__file__).resolve().parent
import site_config
_SCHEMA = _BASE / 'data' / 'pg_schema.json'
_guard = threading.RLock()
_db = None
_metadata = []
_mapping = None
_message = '尚未连接 PostgreSQL。'

_METADATA_SQL = """
WITH cols AS (
    SELECT table_schema, table_name, column_name, data_type, ordinal_position
    FROM information_schema.columns
    WHERE table_schema NOT IN ('pg_catalog','information_schema')
      AND table_schema !~ '^pg_'
      AND lower(table_name) !~ '(password|secret|credential|token|密钥|密码)'
      AND lower(column_name) !~ '(password|passwd|secret|credential|token|access_key|密钥|密码)'
), targets AS (
    SELECT DISTINCT table_schema, table_name FROM cols
    WHERE lower(table_name) ~ '(portfolio|campaign|advertis|adgroup|ad_group|(^|_)ads?(_|$)|profile|shop|seller|search_?term|广告|店铺|组合)'
       OR lower(column_name) ~ '(portfolio|campaign|ad_?group_?id|profile_?id|广告|组合)'
)
SELECT table_schema, table_name, column_name, data_type
FROM cols JOIN targets USING (table_schema,table_name)
ORDER BY table_schema,table_name,ordinal_position
"""


def _settings(params):
    if not isinstance(params, dict):
        raise ValueError('请配置 PostgreSQL 连接参数。')
    try:
        cfg = {k: params[k] for k in ('host', 'port', 'dbname', 'user')}
        if any(not isinstance(cfg[k], str) or not cfg[k].strip() or '\0' in cfg[k]
               for k in ('host', 'dbname', 'user')):
            raise ValueError()
        if not str(cfg['port']).isdigit() or not 1 <= int(cfg['port']) <= 65535:
            raise ValueError()
        cfg['port'] = int(cfg['port'])
        return cfg
    except (KeyError, ValueError, TypeError):
        raise ValueError('PostgreSQL 连接参数不完整或无效。') from None


def _driver():
    deps = site_config.PG_DRIVER
    if deps and deps not in sys.path:
        sys.path.insert(0, deps)
    import psycopg
    return psycopg


def _metadata_for(db):
    result = {}
    for schema, table, name, dtype in db.execute(_METADATA_SQL, prepare=False).fetchall():
        entry = result.setdefault((schema, table), dict(schema=schema, table=table, columns={}))
        entry['columns'][name] = dtype
    return list(result.values())


def _save_schema(meta):
    _SCHEMA.parent.mkdir(exist_ok=True)
    tmp = _SCHEMA.with_suffix('.json.tmp')
    doc = dict(checked_at=datetime.now(timezone.utc).isoformat(), tables=meta)
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(_SCHEMA)


def _close():
    global _db, _metadata, _mapping
    if _db is not None:
        try:
            _db.close()
        except Exception:
            pass
    _db, _metadata, _mapping = None, [], None


def status() -> dict:
    with _guard:
        connected = _db is not None and not _db.closed
        return dict(connected=connected, mapped=connected and _mapping is not None,
                    tables=len(_metadata), encrypted=bool(connected and _db.pgconn.ssl_in_use),
                    message=_message if _db is None or connected else '数据库连接已关闭，请重新连接。')


def health_check() -> dict:
    """Return database server time, distinct from advertising data timestamps."""
    global _message
    with _guard:
        if _db is not None and not _db.closed:
            try:
                now, readonly = _db.execute(
                    "SELECT now(), current_setting('transaction_read_only')", prepare=False
                ).fetchone()
                if readonly == 'on':
                    return dict(status(), server_time=now.isoformat(), read_only=True)
            except Exception:
                pass
        _close()
        _message = '数据库只读连接已失效，请重新连接。'
        raise RuntimeError(_message)


def disconnect() -> dict:
    global _message
    with _guard:
        _close()
        _message = '已断开 PostgreSQL。'
        return status()


def connect(password: str, allow_plain: bool = False, params: dict | None = None) -> dict:
    """Open a read-only session. TLS is mandatory unless explicitly waived."""
    global _db, _metadata, _mapping, _message
    if not isinstance(password, str) or not password or '\0' in password:
        raise ValueError('请输入有效的数据库密码。')
    if type(allow_plain) is not bool:
        raise ValueError('数据库加密选项无效。')
    cfg = _settings(params)
    with _guard:
        _close()
        _message = '数据库驱动不可用。'
        try:
            driver = _driver()
            _message = '无法连接数据库，请检查网络、密码和访问权限。'
            _db = driver.connect(**cfg, password=password, sslmode='disable' if allow_plain else 'require',
                                 connect_timeout=6, autocommit=True,
                                 options='-c default_transaction_read_only=on -c statement_timeout=20000 -c search_path=pg_catalog')
            del password
            if not allow_plain and not _db.pgconn.ssl_in_use:
                _message = '数据库不支持 SSL 加密连接，已停止。'
                raise ValueError()
            _message = '无法建立只读会话，已停止。'
            if _db.execute('SHOW transaction_read_only', prepare=False).fetchone()[0] != 'on':
                raise ValueError()
            _message = '无法读取数据库表结构，请检查只读权限。'
            _metadata = _metadata_for(_db)
            _message = '无法保存本地数据库表结构。'
            _save_schema(_metadata)
        except Exception as exc:
            if 'does not support ssl' in str(exc).lower():
                _message = '数据库不支持 SSL 加密连接，已停止。'
            _close()
            raise RuntimeError(_message) from None
        _message = '已只读连接，待核对广告表字段映射。'
        try:
            _mapping = _resolve(_metadata, _db)
        except Exception:
            _message = '已只读连接，广告表映射未通过校验。'
        if _mapping:
            _message = '已连接 PostgreSQL，广告目录可用。'
        return status()


_CAMPAIGNS = 'raw_api.lingxing_sp_campaigns'
_DAILY = 'public.lingxing_sp_campaign_daily'
_FIELDS = {
    _CAMPAIGNS: {'profile_id', 'portfolio_id', 'campaign_id', 'name', 'state',
                 'response_time', 'last_updated_date', 'create_time'},
    _DAILY: {'profile_id', 'campaign_id', 'report_date', 'rn',
             'impressions', 'clicks', 'cost', 'orders', 'sales'},
}


def _resolve(meta, db):
    names = {r['schema'] + '.' + r['table']: r['columns'] for r in meta}
    if not all(fields <= names.get(table, {}).keys() for table, fields in _FIELDS.items()):
        return None
    for table, fields in _FIELDS.items():
        db.execute(f"SELECT {', '.join(sorted(fields))} FROM {table} LIMIT 0", prepare=False)
    return True


# Rank changes across an entire profile before filtering by portfolio or state.
# A previous row may belong to a different portfolio or have a different state.
_LATEST = """
    SELECT DISTINCT ON (profile_id, campaign_id)
           profile_id, portfolio_id, campaign_id, name, lower(state) AS state, response_time
    FROM raw_api.lingxing_sp_campaigns
    WHERE profile_id = ANY(%s::bigint[])
    ORDER BY profile_id, campaign_id, response_time DESC NULLS LAST,
             last_updated_date DESC NULLS LAST, create_time DESC NULLS LAST
"""
_PORTFOLIOS = """
WITH latest AS (""" + _LATEST + """), labels AS (
    SELECT profile_id, portfolio_id FROM jsonb_to_recordset(%s::jsonb)
        AS p(profile_id bigint, portfolio_id bigint, name text, state text)
    WHERE left(name, 2) = %s AND (NOT %s OR lower(state) = 'enabled')
)
SELECT p.profile_id, p.portfolio_id, count(c.campaign_id),
       count(c.campaign_id) FILTER (WHERE c.state = 'enabled'), max(c.response_time)
FROM labels p LEFT JOIN latest c USING (profile_id, portfolio_id)
GROUP BY p.profile_id, p.portfolio_id
"""
_DETAILS = """
WITH latest AS (""" + _LATEST + """), selected AS (
    SELECT * FROM latest
    WHERE profile_id = %s AND portfolio_id = %s AND left(%s::text, 2) = %s
      AND (NOT %s OR state = 'enabled')
), totals AS (
    SELECT d.profile_id, d.campaign_id, sum(d.impressions) AS impressions,
           sum(d.clicks) AS clicks, sum(d.cost) AS spends, sum(d.orders) AS orders,
           sum(d.sales) AS sales
    FROM public.lingxing_sp_campaign_daily d JOIN selected s USING (profile_id, campaign_id)
    WHERE d.profile_id = %s AND d.report_date BETWEEN %s::date AND %s::date AND d.rn = 1
    GROUP BY d.profile_id, d.campaign_id
)
SELECT s.profile_id, s.portfolio_id, s.campaign_id, s.name, s.state, s.response_time,
       t.impressions, t.clicks, t.spends, t.orders, t.sales
FROM selected s LEFT JOIN totals t USING (profile_id, campaign_id)
ORDER BY t.spends DESC NULLS LAST, s.name, s.campaign_id
"""


def _read(sql, args):
    with _guard:
        if _db is None or _db.closed:
            raise RuntimeError('请先连接 PostgreSQL。')
        if not _mapping:
            raise RuntimeError('广告表映射尚未通过校验。')
        try:
            return _db.execute(sql, args, prepare=False).fetchall()
        except Exception:
            raise RuntimeError('数据库广告目录读取失败，请检查只读连接和权限。') from None


def unseen_sp(profile_id, campaign_ids) -> set[str]:
    """Return IDs missing from the whole SQL profile, regardless of state/portfolio.

    IDs absent from an enabled-only list may be paused, archived, or moved to
    another portfolio. They must not be reintroduced from the Lingxing cache.
    """
    pid = catalog._id(profile_id)
    if isinstance(campaign_ids, (str, bytes)):
        raise ValueError('请传入活动编号列表。')
    requested = {catalog._id(cid) for cid in campaign_ids}
    if not requested:
        return set()
    rows = _read("""
        SELECT DISTINCT profile_id, campaign_id FROM raw_api.lingxing_sp_campaigns
        WHERE profile_id = %s AND campaign_id = ANY(%s::bigint[])
    """, (int(pid), sorted(map(int, requested))))
    known = set()
    for profile, cid in rows:
        cid = catalog._id(cid)
        if catalog._id(profile) != pid or cid not in requested:
            raise ValueError('数据库活动编号与所选店铺不符。')
        known.add(cid)
    return requested - known


def _key(port):
    return catalog._id(port['profile_id']), catalog._id(port['portfolio_id'])


def _date(value):
    return value.isoformat() if value is not None else None


def _range(period, enabled):
    if type(enabled) is not bool:
        raise ValueError('状态筛选参数无效。')
    return catalog._period(period).split(' - ')


def portfolios(period: str, enabled: bool = False, labels=None) -> list[dict]:
    """Use Lingxing for portfolio identity and period totals. Count only SP in SQL."""
    _range(period, enabled)
    by_id = {}
    refs = []
    for p in labels or []:
        if not p['name'].startswith(catalog._PREFIX):
            continue
        key = pid, oid = _key(p)
        if key in by_id:
            raise ValueError('领星返回了重复的广告组合。')
        by_id[key] = dict(p, profile_id=pid, portfolio_id=oid)
        refs.append(dict(profile_id=pid, portfolio_id=oid, name=p['name'], state=p['state']))
    if not by_id:
        return []
    profiles = sorted({int(pid) for pid, _ in by_id})
    result = {}
    for pid, oid, total, active, stamp in _read(
            _PORTFOLIOS, (profiles, json.dumps(refs, ensure_ascii=False), catalog._PREFIX, enabled)):
        key = catalog._id(pid), catalog._id(oid)
        if key not in by_id or key in result or not 0 <= active <= total:
            raise ValueError('数据库广告组合归属或数量异常。')
        result[key] = dict(by_id[key], sp_count=total, sp_enabled=active, db_time=_date(stamp))
    expected = [key for key, p in by_id.items() if not enabled or p['state'].lower() == 'enabled']
    if set(result) != set(expected):
        raise ValueError('数据库广告组合不完整或状态不符。')
    return [result[key] for key in expected]


def campaigns(portfolio: dict, period: str, enabled: bool = False) -> list[dict]:
    """SP only. Missing report rows remain null, including for archived campaigns."""
    start, end = _range(period, enabled)
    if not portfolio['name'].startswith(catalog._PREFIX):
        raise ValueError('仅支持符合已配置前缀的广告组合。')
    pid, oid = _key(portfolio)
    args = ([int(pid)], int(pid), int(oid), portfolio['name'], catalog._PREFIX,
            enabled, int(pid), start, end)
    result, seen = [], set()
    for row in _read(_DETAILS, args):
        profile, port, cid, name, state, stamp = row[:6]
        cid = catalog._id(cid)
        if ((catalog._id(profile), catalog._id(port)) != (pid, oid) or cid in seen
                or not name or (enabled and state != 'enabled')):
            raise ValueError('数据库活动与所选广告组合、店铺或状态不符。')
        seen.add(cid)
        metrics = catalog._metrics(dict(zip(('impressions', 'clicks', 'spends', 'orders', 'sales'),
                                            row[6:], strict=True)))
        result.append(dict(profile_id=pid, portfolio_id=oid, portfolio_name=portfolio['name'],
                           campaign_id=cid, name=name, state=state or 'unknown', type='sp',
                           store=portfolio['store'], currency=portfolio['currency'],
                           country=portfolio['country'], supports_terms=True,
                           db_time=_date(stamp), **metrics))
    return result
