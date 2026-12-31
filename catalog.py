"""Lingxing read adapter. All IDs are strings, even when the API sends numbers."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

import lingxing_client as lx
import site_config

_SHOPS = 'ad_auth_shops'
_PORT = 'ad_portfolio_report_shop'
_CAMP = 'ad_campaign_report'
_TERM = 'ad_campaign_search_term_report'
_PREFIX = site_config.PREFIX
_CURRENCY = {
    **dict.fromkeys('BE DE ES FR IE IT NL AT FI PT'.split(), 'EUR'),
    'CA': 'CAD', 'US': 'USD', 'PL': 'PLN', 'UK': 'GBP', 'GB': 'GBP', 'MX': 'MXN',
    'SE': 'SEK', 'AU': 'AUD', 'JP': 'JPY', 'SG': 'SGD', 'BR': 'BRL', 'IN': 'INR',
    'AE': 'AED', 'TR': 'TRY', 'SA': 'SAR', 'EG': 'EGP', 'ZA': 'ZAR',
}
_NUMERIC = ('clicks', 'orders', 'impressions', 'sales', 'spends')
_COUNTS = _NUMERIC[:3]


class _Inconsistent(ValueError):
    """The remote data changed between pages or sorting was unstable."""


def _id(value):
    if not re.fullmatch(r'[1-9][0-9]{0,29}', str(value)):
        raise ValueError('领星返回的广告对象编号无效。')
    return str(value)


def _period(s):
    if not isinstance(s, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2} - \d{4}-\d{2}-\d{2}', s):
        raise ValueError('报告日期格式无效。')
    start, end = map(date.fromisoformat, s.split(' - '))
    if start > end:
        raise ValueError('起始日期不能晚于结束日期。')
    return s


def _read(tool, **kwargs):
    if tool not in (_SHOPS, _PORT, _CAMP, _TERM):
        raise ValueError('不支持的读取请求。')
    try:
        rows = lx.read(tool, **kwargs)
    except Exception:
        raise RuntimeError('领星读取失败，请检查 MCP 连接和查询权限后重试。') from None
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError('领星报告结构异常，未使用该次结果。')
    return rows


def _number(row, field):
    value = row.get(field)
    if value is None or (field in ('impressions','sales') and value in ('','--')):
        return None
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 <= number < Decimal('1e20'):
            if field not in _COUNTS or number == int(number):
                return number
    except (InvalidOperation, TypeError, ValueError):
        pass
    raise ValueError('领星指标格式异常，请重新拉取报告。')


def _metrics(r):
    out = {}
    for k in _NUMERIC:
        v = _number(r, k)
        out['spend' if k == 'spends' else k] = (
            None if v is None else int(v) if k in _COUNTS else float(v))
    return out


def _row_key(tool, r):
    pid, port = _id(r.get('profile_id')), _id(r.get('portfolio_id'))
    if tool == _PORT:
        return pid, port
    cid = _id(r.get('campaign_id'))
    if tool == _CAMP:
        return pid, port, cid
    gid = _id(r.get('ad_group_id'))
    q = r.get('query')
    if not isinstance(q, str) or not q.strip():
        raise ValueError('领星搜索词行缺失买家搜索词。')
    return (pid, port, cid, gid, str(r.get('keyword_id') or ''), str(r.get('target_id') or ''),
            str(r.get('record_id') or r.get('key') or ''), q)


def _pages(tool, period, profiles, size, *, money=True, **keys):
    rows, seen, expected = [], set(), None
    args = dict(report_date=period, profile_ids=profiles, length=size, sort_field='spends',
                sort_type='desc', **keys)
    fields = _NUMERIC if money else _COUNTS
    page = 1
    while True:
        data = _read(tool, **args, page=page)
        count = 0
        for r in data:
            if all(r.get(k) in (None, '') for k in ('profile_id', 'portfolio_id', 'campaign_id')):
                # The service prepends a report total on every non-empty page.
                if r.get('query') or r.get('name') or not any(k in r for k in fields):
                    raise ValueError('无法核实报告归属。')
                totals = tuple(_number(r, k) for k in fields)
                if expected is not None and totals != expected:
                    raise _Inconsistent('翻页时领星汇总发生变化，请刷新。')
                expected = totals
                continue
            key = _row_key(tool, r)
            if key[0] not in profiles or (
                keys.get('portfolio_id') and key[1] != keys['portfolio_id']
            ) or (keys.get('campaign_id') and key[2] != keys['campaign_id']):
                raise ValueError('领星返回了所选店铺、组合或活动范围以外的明细，已停止。')
            if key in seen:
                raise _Inconsistent('领星分页出现重复明细，请刷新。')
            seen.add(key)
            if tool == _TERM and any(_number(r,k) is None and k in ('clicks','orders','spends') for k in fields):
                raise ValueError('领星搜索词报告缺少核心指标。')
            rows.append(r)
            count += 1
        if count < size:
            break
        page += 1
    if expected is not None:
        for k, value in zip(fields, expected):
            if value is None:
                continue
            values = [_number(r,k) for r in rows]
            if tool == _TERM and k in ('sales','impressions') and None in values:
                continue
            actual = sum(v or Decimal(0) for v in values)
            if actual != value:
                raise _Inconsistent('领星明细与本报告汇总不符，请稍后重试。')
    return rows


def _report(tool, period, profiles, **kwargs):
    # Re-read the entire report with different boundaries if spend ties split a page.
    for size in (200, 191, 167):
        try:
            return _pages(tool, _period(period), profiles, size, **kwargs)
        except _Inconsistent:
            if size == 167:
                raise


def _type(r):
    raw = str(r.get('sponsored_type') or '').lower()
    return {'hsa': 'sb', 'sbv': 'sb'}.get(raw, raw or 'unknown')


def _shop_check(r, store, country):
    if r.get('store_name') not in (None, '', store) or r.get('store_country') not in (None, '', country):
        raise ValueError('领星店铺或站点发生变化，请刷新组合。')


def portfolios(period: str) -> list[dict]:
    """Discover all matching portfolios, including those without delivery or campaigns."""
    _period(period)
    shops = {}
    for s in _read(_SHOPS):
        pid = _id(s.get('profile_id'))
        if not s.get('country') or not s.get('alias') or pid in shops:
            raise ValueError('领星店铺授权信息不完整或重复。')
        shops[pid] = (s['alias'], s['country'])
    if not shops:
        raise ValueError('未找到可用的领星广告店铺。')
    # The cross-country total is converted, while each portfolio keeps its own
    # local currency. Reconcile counts only. Never add amounts in different currencies.
    one_currency = len({country for _, country in shops.values()}) == 1
    data = _report(_PORT, period, list(shops), money=one_currency, search_text=_PREFIX)
    out = []
    for r in data:
        name = r.get('name') or ''
        if not name.startswith(_PREFIX):
            continue
        pid = str(r['profile_id'])
        store, country = shops[pid]
        _shop_check(r, store, country)
        status = r.get('serving_status') or r.get('service_status') or r.get('state') or 'unknown'
        out.append(dict(profile_id=pid, portfolio_id=str(r['portfolio_id']), name=name, store=store,
                        country=country, currency=_CURRENCY.get(country), count=None,
                        state=status.removeprefix('PORTFOLIO_STATUS_').lower(), **_metrics(r)))
    return out


def campaigns(port: dict, period: str) -> list[dict]:
    if not port['name'].startswith(_PREFIX):
        raise ValueError('仅支持符合已配置前缀的广告组合。')
    pid, oid = _id(port['profile_id']), _id(port['portfolio_id'])
    out = []
    for r in _report(_CAMP, period, [pid], portfolio_id=oid):
        _shop_check(r, port['store'], port['country'])
        if r.get('portfolio_name') != port['name'] or not r.get('name'):
            raise ValueError('广告活动归属已变化，请重新获取组合。')
        kind = _type(r)
        out.append(dict(profile_id=pid, portfolio_id=oid, campaign_id=str(r['campaign_id']),
                        portfolio_name=port['name'], name=r['name'], store=port['store'],
                        country=port['country'], currency=port['currency'], type=kind,
                        state=(r.get('state') or 'unknown').lower(), supports_terms=kind in ('sp','sb'),
                        **_metrics(r)))
    return out



class NegativeEvidenceError(ValueError):
    """An existing negative flag cannot be tied to its actual keyword."""
    rows: list[dict] | None = None


def _resolve_multi_phrases(campaign, rows):
    """Some reports contain only IDs. Read missing phrases once per account/group."""
    pending = {}
    for row in rows:
        entries = row.get("st_negatives")
        if not isinstance(entries, list) or len(entries) < 2:
            continue
        for entry in entries:
            if not isinstance(entry, dict) or any(entry.get(k) for k in
                    ("keyword_text","negative_keyword","negative_term","raw_term","term")):
                continue
            mode = str(entry.get("match_type") or entry.get("kind") or row.get("st_negative") or "")
            if not re.search("phrase|词组|短语", mode, re.I):
                continue
            key = entry.get("negative_id") or entry.get("keyword_id")
            if not key:
                raise NegativeEvidenceError("多条已有否定中有词组缺少原文和编号，请核对领星否定明细。")
            gid = str(entry.get("ad_group_id") or entry.get("group_id") or row.get("ad_group_id") or "")
            scope = str(entry.get("ng_level") or entry.get("negative_level") or entry.get("scope") or "")
            bucket = _id(gid) if campaign["type"] == "sb" else ""
            pending.setdefault(bucket, {}).setdefault(_id(key), []).append((entry,gid,scope))
    if not pending:
        return
    # Reuse the read-only paginated list adapter. Never infer a shorter phrase
    # from the query, and never import other keywords from the profile list.
    from negatives import _pages
    pid, cid = _id(campaign["profile_id"]), _id(campaign["campaign_id"])
    for group, wanted in pending.items():
        options = dict(profile_id=pid, match_type="negativePhrase")
        if group:
            options.update(accurate="1", campaign_id=[cid], ad_group_id=[group])
        tool = "ad_sb_negative_keyword_profile_list" if group else "ad_sp_negative_keyword_profile_list"
        try:
            for row in _pages(tool, "keyword_id", **options):
                key = str(row["keyword_id"])
                if key not in wanted or str(row.get("campaign_id")) != cid or str(row.get("profile_id",pid)) != pid:
                    continue
                word = row.get("keyword_text")
                if not isinstance(word,str) or not word.strip() or row.get("match_type") != "negativePhrase":
                    raise NegativeEvidenceError("已有否定编号对应的词组文本或匹配方式无法确认，请核对领星记录。")
                level = str(row.get("negative_level") or row.get("ng_level") or ("ad_group" if group else ""))
                if not re.search("campaign|活动|group|广告组|^组",level,re.I):
                    raise NegativeEvidenceError("已有否定词组的作用层级无法确认，请核对领星记录。")
                is_campaign = bool(re.search("campaign|活动", level, re.I))
                for entry, gid, scope in wanted[key]:
                    if ((scope and is_campaign != bool(re.search("campaign|活动",scope,re.I))) or
                        (is_campaign and (group or str(row.get("ad_group_id") or "0") != "0")) or
                        (not is_campaign and (not gid or str(row.get("ad_group_id")) != gid))):
                        raise NegativeEvidenceError("已有否定的活动或广告组范围不一致，请核对领星记录。")
                    entry.update(keyword_text=word, ng_level="campaign" if is_campaign else "ad_group")
                del wanted[key]
                if not wanted:
                    break
        except NegativeEvidenceError:
            raise
        except Exception as exc:
            raise NegativeEvidenceError("未能读取多重否定的词组原文。请检查领星否定关键词列表读取权限。") from exc
        if wanted:
            raise NegativeEvidenceError("部分已有否定编号在对应活动中查不到词组原文。请核对领星否定明细后重试。")


def terms(campaign: dict, period: str) -> list[dict]:
    """Always query the full campaign. No group, text, match or status filters."""
    if campaign['type'] not in ('sp', 'sb'):
        raise ValueError('领星搜索词接口当前仅支持 SP 和 SB 活动。')
    pid, cid, oid = map(_id, (campaign['profile_id'], campaign['campaign_id'], campaign['portfolio_id']))
    rows = _report(_TERM, period, [pid], campaign_id=cid)
    for r in rows:
        _shop_check(r, campaign['store'], campaign['country'])
        if (str(r['portfolio_id']) != oid or r.get('campaign_name') != campaign['name']
                or r.get('portfolio_name') != campaign.get('portfolio_name', r.get('portfolio_name'))
                or not (r.get('portfolio_name') or '').startswith(_PREFIX)
                or _type(r) != campaign['type']):
            raise ValueError('搜索词报告与当前活动或组合不符，请刷新后重试。')
        for k in ('profile_id','portfolio_id','campaign_id','ad_group_id','keyword_id','target_id'):
            if r.get(k) is not None:
                r[k] = str(r[k])
    try:
        _resolve_multi_phrases(campaign, rows)
    except NegativeEvidenceError as exc:
        # Only expose rows after the full report and all campaign identities passed verification.
        exc.rows = rows
        raise
    return rows
