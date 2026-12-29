"""Single, operator-confirmed SP campaign negatives. Never retry a mutating RPC."""
import json
import os
import re
import sqlite3
import site_config
import time
import unicodedata
import uuid
from contextlib import closing
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "negative_ops.sqlite3"
ADD = "advertising_add_negative_keywords"
LIST = "ad_sp_negative_keyword_profile_list"
GROUPS = "ad_campaign_group_report"
KEYWORDS = "ad_campaign_keyword_report"
SHOPS = "ad_auth_shops"
MATCH = {"phrase": "negativePhrase", "exact": "negativeExact"}
NUM = re.compile(r"[1-9][0-9]{0,24}")
UNCERTAIN = "领星尚未回读确认。为防重复，已锁定本次操作，请查询状态或核对领星日志。"


def enabled():
    return site_config.PRODUCTION and os.environ.get("LX_NEGATIVE_WRITE") == "1"


class Blocked(Exception):
    """Safe local message. Do not return raw transport errors or approval credentials."""


def _check(condition, message="领星核验未通过，未发送变更。"):
    if not condition:
        raise Blocked(message)


def _clean(term):
    return " ".join(unicodedata.normalize("NFKC", term).casefold().split())


def _key(c, term, kind):
    _check(c["type"] == "sp", "仅支持 SP 广告活动级否定。")
    _check(kind in MATCH and isinstance(term, str) and term and term.isprintable()
           and term == " ".join(term.split()) and not re.fullmatch("[0-9]{10}", term)
           and not re.fullmatch(r"b0[a-z0-9]{8}", _clean(term))
           and len(term) <= 80 and len(term.split()) <= (4 if kind == "phrase" else 10),
           "否定词或匹配类型无效，请人工复核。")
    _check(all(NUM.fullmatch(c[x]) for x in ("profile_id","portfolio_id","campaign_id"))
           and c["portfolio_name"].startswith(site_config.PREFIX) and c["name"] and c["store"] and c["country"],
           "店铺、组合或活动标识不完整。")
    return c["profile_id"], c["campaign_id"], _clean(term), kind


def _rpc(name, **arguments):
    # Single-shot transport for writes. Never retry a submission.
    import lingxing_client
    raw = lingxing_client.rpc("tools/call", {"name":name, "arguments":arguments})
    _check(not raw.get("isError") and len(raw["content"]) == 1 and raw["content"][0]["type"] == "text")
    return json.loads(raw["content"][0]["text"])


def _ok(value):
    return (isinstance(value, dict) and str(value.get("code")) == "1"
            and str(value.get("update_code",1)) == "1" and value.get("success", True) is True
            and value.get("successful", True) is True and not value.get("error") and not value.get("errors"))


def _schema(tool, mode="read"):
    result = _rpc("search", toolId=tool)
    _check(_ok(result) and result["data"]["toolId"] == tool and result["data"]["toolType"] == mode,
           "领星接口未授权或定义已变化。")
    return result["data"]["inputSchema"]


def _build(c, term, kind):
    spec = _schema(ADD, "write")
    props = spec["properties"]
    entry = props["negativeKeywords"]["items"]
    fields = entry["properties"]
    _check(spec["required"] == ["negativeKeywords"]
           and any(item.get("required") == ["profileId"] for item in spec["anyOf"])
           and props["profileId"]["type"] == "integer"
           and props["negativeKeywords"]["type"] == "array"
           and set(entry["required"]) in ({"keyword","matchType","state"},
                                           {"keyword","matchType","state","campaignId"})
           and all(fields[x]["type"] == "string" for x in ("keyword","campaignId","matchType","state"))
           and set(fields["matchType"]["enum"]) == set(MATCH.values())
           and "ENABLED" in fields["state"]["enum"], "领星活动级否词接口已变更，请先复核。")
    # No adGroupId: explicitly campaign-wide. Never forward a browser payload to MCP.
    return {"profileId":int(c["profile_id"]), "negativeKeywords":[{
        "campaignId":c["campaign_id"], "keyword":term, "matchType":MATCH[kind], "state":"ENABLED"}]}


def _read(tool, **params):
    env = _rpc("action", toolId=tool, params=params)
    _check(_ok(env) and _ok(env["data"]) and isinstance(env["data"]["data"], list))
    return env["data"]


def _pages(tool, key, **params):
    seen = set()
    expected = None
    for page in range(1, 101):
        body = _read(tool, **params, page=page, length=200)
        total = body["recordsFiltered"]
        _check(type(total) == int and total >= 0 and (expected is None or total == expected),
               "领星分页总数缺失或变化。")
        expected = total
        data = body["data"]
        if tool in (GROUPS, KEYWORDS) and data and not data[0].get("campaign_id") and not data[0].get("profile_id"):
            data = data[1:]
        for r in data:
            identity = str(r[key])
            _check(NUM.fullmatch(identity) and identity not in seen, "领星分页记录重复或标识缺失。")
            seen.add(identity)
            yield r
        if len(seen) == total:
            return
        _check(data and len(seen) < total, "领星分页未完整返回。")
    raise Blocked("领星数据量超出校验范围，未提交。")


def _same(c, r):
    return (str(r["campaign_id"]) == c["campaign_id"] and r["campaign_name"] == c["name"]
            and str(r["portfolio_id"]) == c["portfolio_id"] and r["portfolio_name"] == c["portfolio_name"]
            and str(r.get("profile_id",c["profile_id"])) == c["profile_id"])


def _identity(c, term, kind):
    _check(c["state"] == "enabled", "当前活动未启用，请刷新列表。")
    start, end = c["period"].split(" - ")
    _check(date.fromisoformat(start) <= date.fromisoformat(end))
    _schema(SHOPS)
    shops = [s for s in _read(SHOPS)["data"] if str(s["profile_id"]) == c["profile_id"]]
    _check(len(shops)==1 and shops[0]["alias"] == c["store"] and shops[0]["country"] == c["country"]
           and str(shops[0]["real_status"]) == "1", "广告账户、站点或授权状态已变化。")
    params = dict(profile_ids=[c["profile_id"]], campaign_id=[c["campaign_id"]],
                  report_date=c["period"], sort_type="desc", sort_field="spends")
    _schema(GROUPS)
    groups = list(_pages(GROUPS, "ad_group_id", **params, with_ring=0))
    _check(groups and any(g["state"] == "enabled" for g in groups), "找不到已启用的广告组。")
    for row in groups:
        _check(_same(c,row) and str(row["profile_id"]) == c["profile_id"] and row["sponsored_type"]=="sp"
               and row["campaign_state"]=="enabled" and row["store_country"]==c["country"]
               and row["store_name"]==c["store"], "活动归属、名称或状态已变化，请重新分析。")
    _schema(KEYWORDS)
    # Exact conflict for either mode. A phrase also blocks longer, active target keywords.
    import engine
    norm = engine.normalize(term)
    _check(norm, "无法识别搜索词。")
    for r in _pages(KEYWORDS,"keyword_id",**params):
        _check(_same(c,r) and str(r["profile_id"]) == c["profile_id"] and r["sponsored_type"]=="sp")
        if r["state"]=="enabled" and r["ad_group_state"]=="enabled":
            target = engine.normalize(r["keyword_text"])
            _check(not _covers(kind, norm, target), "该否定会覆盖本活动已启用的投放词，请人工复核。")


def _covers(kind, term, query):
    return term == query or (kind == "phrase" and (" "+term+" ") in (" "+query+" "))


def _existing(c, term, campaign_only=False):
    """The account endpoint may return other portfolios; never mix their records."""
    options = {"profile_id": c["profile_id"], "keyword":term, "accurate":"1"}
    if campaign_only:
        options.update(negative_level=["campaign"], match_type="negativePhrase", state="enabled")
    rows = []
    for r in _pages(LIST, "keyword_id", **options):
        _check(_clean(r["keyword_text"]) == _clean(term), "否词查询未按原词精确返回。")
        if str(r["campaign_id"]) != c["campaign_id"]:
            continue
        _check(_same(c,r), "已有否词与活动归属不符。")
        level = r["negative_level"]
        _check(level in ("广告活动层级","活动层级","campaign","广告组层级","组层级","ad_group"),
               "既有否词层级无法识别。")
        campaign = level in ("广告活动层级","活动层级","campaign")
        _check(not campaign or str(r.get("ad_group_id")) in ("0","None",""), "活动级否词的广告组标识异常。")
        rows.append((campaign,r))
    return rows


def _preflight(c, term, kind):
    started = time.monotonic()
    payload = _build(c, term, kind)
    _identity(c,term,kind)
    _schema(LIST)
    same = _existing(c, term)
    # Same-name negativeExact does not cover a longer query. Fail closed on unknown types.
    _check(all(kind=="phrase" and row.get("match_type")==MATCH["exact"] for _,row in same),
           "本活动或下属广告组已有同名覆盖或匹配方式不明，请复核原设置。")
    # Only contiguous subphrases up to the phrase length can already cover this query.
    parts = term.split()
    shorter = {" ".join(parts[i:i+n]) for n in range(1,min(len(parts),5))
               for i in range(len(parts)-n+1)}
    for part in sorted(shorter, key=len, reverse=True):
        _check(not _existing(c,part,True), "本活动已有词组否定覆盖该词。")
    _check(time.monotonic()-started < 180, "核验用时过长，请重新分析。")
    return payload


def _open():
    DB.parent.mkdir(parents=True,exist_ok=True)
    db = sqlite3.connect(DB,timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS negative_ops(
        operation_id TEXT PRIMARY KEY, profile TEXT,campaign TEXT,term TEXT,kind TEXT,
        state TEXT, approval TEXT, remote TEXT, created INTEGER, updated INTEGER)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS only_once ON negative_ops(profile,campaign,term,kind)
                  WHERE state != 'rejected'""")
    return db


def _find(db, key):
    return db.execute("""SELECT * FROM negative_ops WHERE profile=? AND campaign=? AND term=? AND kind=?
                        AND state!='rejected'""",key).fetchone()


def _lock(key):
    with closing(_open()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        prior = _find(db,key)
        if prior:
            return None, prior
        for old in db.execute("SELECT term,kind FROM negative_ops WHERE profile=? AND campaign=? AND state!='rejected'", key[:2]):
            _check(not _covers(old["kind"],old["term"],key[2]), "已有提交记录覆盖该词，请核实处理进度。")
        op = str(uuid.uuid4())
        now = int(time.time())
        db.execute("INSERT INTO negative_ops VALUES(?,?,?,?,?,'sending',NULL,NULL,?,?)",(op,*key,now,now))
    return op,None


def _record(op,state,ref=None,remote=None):
    with closing(_open()) as db, db:
        db.execute("""UPDATE negative_ops SET state=?,approval=COALESCE(?,approval),remote=COALESCE(?,remote),
                  updated=? WHERE operation_id=? AND state NOT IN ('success','rejected')""",
                  (state,ref,remote,int(time.time()),op))


def _result(status,message,op=None):
    result = {"status":status,"message":message}
    if op:
        result["operation_id"] = op
    return result


def _receipt(result):
    """Accept only a single index-0 successful item, never an undifferentiated outer code."""
    obj, ref, waiting = result, None, False
    if not _ok(obj):
        return None,None
    for _ in range(7):
        if not isinstance(obj,dict):
            break
        if (str(obj.get("code",1))!="1" or str(obj.get("update_code",1))!="1"
                or obj.get("error") or obj.get("errors") or obj.get("successful",True) is not True):
            return None,None
        flags = {str(obj.get(k,"")).strip().casefold() for k in (
            "status","approval_status","approvalStatus","execution_status","executionStatus")}
        if flags & {"denied","rejected","failed","error","expired","canceled","cancelled","拒绝","驳回","已拒绝","失败"}:
            return None,None
        waiting |= bool(flags & {"pending","pending_approval","in_review","running","审批中","待审批","执行中"})
        if obj.get("approval_ref"):
            raw = obj["approval_ref"]
            if str(uuid.UUID(raw))!=raw.lower() or (ref and ref!=raw):
                return None,None
            ref = raw
        items = obj.get("success",True)
        if isinstance(items,list):
            if waiting or len(items)!=1 or not isinstance(items[0],dict):
                return None,None
            item = items[0]
            if type(item.get("index")) is int and item["index"]==0 and _ok({"code":1,**item}):
                target = str(item["target"]["targetId"])
                if NUM.fullmatch(target):
                    return ref,target
            return None,None
        if items is not True:
            return None,None
        obj = next((obj[k] for k in ("data","result","execution_result","business_result")
                    if isinstance(obj.get(k),dict)),None)
    return ref,None


def _verify(c,term,kind,op,remote):
    _schema(LIST)
    found = [r for is_campaign,r in _existing(c,term) if is_campaign
             and r["state"]=="enabled" and r["match_type"]==MATCH[kind]
             and str(r["keyword_id"])==remote]
    if len(found)!=1:
        return _result("unknown",UNCERTAIN,op)
    _record(op,"success",remote=remote)
    return _result("success","已回读确认本活动否定关键词生效，否词 ID "+remote,op)


def _current(c,term,kind,row):
    op = row["operation_id"]
    if row["state"] == "success":
        return _result("success","此前已回读确认该活动否词，未重复提交。",op)
    try:
        if row["remote"]:
            return _verify(c,term,kind,op,row["remote"])
        if row["approval"]:
            data = _rpc("approval_status",approval_ref=row["approval"])
            ref, remote = _receipt(data)
            if ref and ref!=row["approval"]:
                return _result("unknown",UNCERTAIN,op)
            if remote:
                _record(op,"unknown",remote=remote)
                return _verify(c,term,kind,op,remote)
            if ref:
                return _result("pending","已提交领星审批，尚未取得可核验的最终执行回执。请在领星查看审批进度。",op)
    except Exception:
        pass
    return _result("unknown",UNCERTAIN,op)


def refresh(campaign, term, kind):
    """Read-only poll. An uncertain submission is never sent again."""
    try:
        key = _key(campaign,term,kind)
        with closing(_open()) as db:
            row = _find(db,key)
        if not row:
            return _result("blocked","未查到该活动否词的提交记录。")
        return _current(campaign,term,kind,row)
    except Blocked as e:
        return _result("blocked",str(e))
    except Exception:
        return _result("error","暂时无法核对回执，请稍后查询。")


def execute(campaign,term,kind):
    """Call only with a server-side recommendation confirmed by its operator."""
    if not enabled():
        return _result("blocked","当前为只读模式，未向领星提交否定。")
    try:
        key = _key(campaign,term,kind)
        with closing(_open()) as db:
            prior = _find(db,key)
        if prior:
            return _current(campaign,term,kind,prior)
        payload = _preflight(campaign,term,kind)
        _check(enabled(),"写入已关闭，未提交。")
        op, prior = _lock(key)
        if prior:
            return _current(campaign,term,kind,prior)
    except Blocked as e:
        return _result("blocked",str(e))
    except Exception:
        return _result("blocked","无法核实领星权限、活动归属、投放或现有否词。未发送变更。")
    try:
        result = _rpc("action",toolId=ADD,params=payload)
        if (str(result.get("code"))=="412" and result.get("success") is False
                and result.get("data",False) is None
                and result.get("msg")=="当前尚未打开MCP写入操作审批流程，请在【设置】-【业务配置】-【审批】中打开【MCP写入操作】"
                and set(result)<={"code","success","msg","traceId","data"}):
            _record(op,"rejected")
            return _result("blocked","领星尚未开启 MCP 写入审批，已拒绝请求。请先核对授权。",op)
        ref, remote = _receipt(result)
        if remote:
            _record(op,"unknown",ref,remote)
            return _verify(campaign,term,kind,op,remote)
        if ref:
            _record(op,"pending",ref)
            return _result("pending","已提交领星审批，尚未确认生效，请查询审批进度。",op)
        _record(op,"unknown")
    except Exception:
        # The durable sending record is a lock even if a crash prevents saving a response.
        pass
    return _result("unknown",UNCERTAIN,op)
