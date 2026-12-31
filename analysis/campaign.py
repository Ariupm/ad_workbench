"""Campaign-level search-term analysis. Python statistics and read-only Codex review. Never writes ads."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path
from types import SimpleNamespace
import json
import re
import runpy
import unicodedata

_skill = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("aggregate.py"))))
_judge = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("judgement.py"))))
_lex = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("lexicon.py"))))
ReviewError = _judge.ReviewError
POLICY = _judge.POLICY
COMBINATION_MODE = _judge._explore.COMBINATION_MODE
DEFAULT_RULES = _judge.DEFAULT_RULES
_BASE_NORM = _skill.make_normalizer({"bears": "bear", "patterns": "pattern", "blankets": "blanket",
                                    "towels": "towel", "curtains": "curtain", "pillows": "pillow"})
# Each axis captures its magnitude and either inches, or feet with optional inches.
# NFKC also turns a double prime into two single primes.
_MAG = r"\d+(?:\.\d+)?"
_FT = r"(?:['′’]|(?:ft|feet|foot)\.?)"
_IN = r'''(?:["“”]|['′’]{2}|in(?:ch(?:es)?)?\.?)'''
_GAP = r"\s*(?:-\s*)?"
_AXIS = rf"({_MAG})(?:{_GAP}(?:({_IN})|({_FT})(?:{_GAP}({_MAG}){_GAP}{_IN})?))?"
_DIM = re.compile(rf"(?<![\w.]){_AXIS}\s*(?:by|x|×)\s*{_AXIS}(?!\w|\.\d)")
_SIZE = re.compile(rf"{_MAG}x{_MAG}(?:in)?")
_DIM_PREFIX = re.compile(rf"\d\s*(?:{_FT}|{_IN}|x|by|×){_GAP}$")
_DIM_SUFFIX = re.compile(rf"^\s*(?:(?:by|x|×)\s*\d|\d|(?:cm|mm|meters?|metres?|m|yards?|yd)\b|(?:{_FT}|{_IN})(?!\w))")


def _dimension(match):
    """Use feet for exact finite conversions, otherwise keep *both* axes in inches."""
    from decimal import Inexact, localcontext

    raw = match[0]
    a, inch_a, foot_a, extra_a, b, inch_b, foot_b, extra_b = match.groups()
    before, after = match.string[:match.start()], match.string[match.end():]

    def preposition(tail):
        # "in blue" or "in bedroom" is not the unit suffix in "24 x 60 in rugs".
        words = _BASE_NORM(tail).split()[:2] if tail.strip() else []
        return bool(words) and not any(LABELS.get(" ".join(words[:i])) == "核心产品" for i in (1, 2))

    # Do not convert part of a three-axis size, an incomplete compound or conflicting units.
    if _DIM_PREFIX.search(before):
        return raw
    if _DIM_SUFFIX.match(after):
        marker = re.match(r"\s+in\s+", after)
        if not marker or not preposition(after[marker.end():]):
            return raw
    if not (inch_a or inch_b or foot_a or foot_b):
        return a + "x" + b
    if inch_b == "in" and re.search(r"\s+in$", raw) and not inch_a and preposition(after):
        return raw
    if (extra_a and not (inch_b or foot_b)) or (extra_b and not (inch_a or foot_a)):
        return raw
    if any(x and Decimal(x) >= 12 for x in (extra_a, extra_b)):
        return raw

    def display(value):
        return format(value.normalize(), "f")

    # A shared explicit marker ("24 x 60 in") applies to both axes. Without
    # one, 24x60 is just 24x60. Never infer a unit from the range of values.
    with localcontext() as ctx:
        ctx.prec = len(raw) + 8
        ctx.traps[Inexact] = True

        def to_inches(number, inch, foot, extra):
            if inch or (not foot and (inch_a or inch_b)):
                return Decimal(number)
            return Decimal(number) * 12 + Decimal(extra or 0)

        width = to_inches(a, inch_a, foot_a, extra_a)
        length = to_inches(b, inch_b, foot_b, extra_b)
        try:
            return display(width / 12) + "x" + display(length / 12)
        except Inexact:
            return display(width) + "x" + display(length) + "in"


_ASIN = re.compile(r"b0[a-z0-9]{8}")
_CATEGORIES = {
    "核心产品": "rug|runner|carpet runner|runner rug|area rug|rug runner|carpet|door mat|doormat|bath mat|bath rug|mat|stair tread|rug pad|pillow|curtain|blanket|towel|sheet|tablecloth|table runner|quilt|cover",
    "产品形态": "throw|shag|floor mat|kitchen mat|dish drying mat",
    "颜色": "beige black white cream ivory tan brown grey gray red blue green pink gold rust yellow navy silver orange purple teal taupe neutral charcoal sage burgundy lavender multi multicolor colorful olive chocolate blush aqua peach mauve mustard",
    "花型": "zebra leopard animal cheetah tiger giraffe cowhide striped abstract geometric floral botanical oriental moroccan persian checkered printed print buffalo plaid aztec tribal",
    "功能": "washable|machine washable|non slip|nonslip|non skid|waterproof|stain resistant|water resistant|absorbent|reversible|outdoor|indoor",
    "卖点": "pile|low pile|high pile|soft|plush|thick|thin|fluffy|anti fatigue|quick dry|easy clean|extra long",
    "风格": "solid boho vintage farmhouse contemporary traditional modern rustic luxury western retro minimalist distressed",
    "场景": "bedroom|bathroom|kitchen|room|living room|dining room|hallway|entryway|entry way|nursery|floor|indoor outdoor|patio|laundry room|playroom|office|home office|front door|kitchen sink|bath|door|porch|dorm|stair|outdoors",
    "材质": "cotton wool jute velvet linen rubber polyester silk microfiber leather faux chenille",
    "形状": "round square rectangular rectangle oval circle circular",
    "规格": "small large long short narrow wide oversized",
    "人群": "kid baby child pet toddler girl boy dog cat",
}
LABELS = {word: label for label, words in _CATEGORIES.items()
          for word in words.split("|" if "|" in words else " ")}
LABELS.update({"animal print": "花型", "faux cowhide": "花型", "light taupe": "颜色",
               "black and white": "颜色", "bavni": "品牌"})
STOP = set("and or with in the for to a an of from by as rug area non on at that one x ft foot inch size color without is it this out very like can my de la".split())


def _surface(term):
    """Keep word order and preserve unknown words. Fold only unambiguous variants."""
    if not isinstance(term, str) or not term.strip():
        raise ValueError("搜索词为空，无法分析")
    text = unicodedata.normalize("NFKC", term).casefold()
    text = re.sub(r"[,;:/，、|]+", " ", text).strip() or text
    text = _DIM.sub(_dimension, text)
    text = re.sub(r"\b(non|low|high|machine)-(slip|skid|pile|washable)\b", r"\1 \2", text)
    return " ".join(text.split())


def normalize(term, forms=None):
    text=_BASE_NORM(_surface(term))
    return " ".join(forms.get(w,w) for w in text.split()) if forms else text


def lexical_evidence(rows,titles,extra,reviewer,progress):
    """Use one report-local map before grouping, even for existing negatives."""
    text_rows=[r for r in rows if not r["is_asin"]]
    if not any(r["negative"]=="none" for r in text_rows):
        return {},extra,titles
    words={}
    for r in text_rows:
        before=_surface(r["term"]).split()
        after=r["normalized"].split()
        if len(before)==len(after):
            words.update({a:b for a,b in zip(before,after) if a!=b})
    queries=sorted({r["normalized"] for r in text_rows} |
                   {entry["term"] for r in rows for entry in r["negative_entries"]})
    request=reviewer or _judge._transport.request
    if progress:progress("合并单复数，结合本期完整搜索词核对不确定的词形")
    aliases=_lex.forms(queries,_skill.inflection_candidates(queries),titles,normalize,request,ReviewError)
    words.update(aliases)
    for r in text_rows:
        r["normalized"]=normalize(r["normalized"],aliases)
    for r in rows:
        for entry in r["negative_entries"]:
            entry["term"]=normalize(entry["term"],aliases)
        if r["negative_term"]:
            r["negative_term"]=normalize(r["negative_term"],aliases)
    titles=[normalize(t,aliases) for t in titles]
    active=sorted({r["normalized"] for r in text_rows if r["negative"]=="none"})
    if progress:progress("逐批核对完整多词属性和属性组合，不按出现次数筛选")
    labels=_lex.phrases(active,titles,LABELS,request,ReviewError)
    for q,label in labels.items():
        if label=="待核实属性":
            labels[q]=_label(q) or label
    labels.update({normalize(k,aliases):v for k,v in extra.items()})
    return words,labels,titles


def _label(word):
    return "尺寸" if _SIZE.fullmatch(word) else LABELS.get(word)


def _hit(term, root):
    return f" {root} " in f" {term} "


def _number(value, *, count=False, optional=False):
    if optional and (value is None or value in ("", "--")):
        return None
    try:
        n = Decimal(str(value))
    except InvalidOperation as e:
        raise ValueError("搜索词报表存在缺失或非数值指标") from e
    if not n.is_finite() or n < 0 or n.adjusted() > 100 or (count and n != n.to_integral_value()):
        raise ValueError("搜索词报表含无效金额或数量")
    return int(n) if count else float(n)


def _negative(r, *, allow_missing=False):
    """The row flag is a summary, never one more negative beside the details."""
    labels = r.get("st_negatives") or r.get("negative_entries") or []
    if isinstance(labels, (dict, str)):
        labels = [labels]
    if not isinstance(labels, list):
        raise ValueError("无法识别已有否定明细，请核对搜索词报告。")
    raw = r.get("st_negative") or r.get("negative") or ""
    if not labels and str(raw).strip().lower() in ("", "0", "none", "未否定", "未标记", "--"):
        return []
    parsed = []
    for item in labels or [{}]:
        entry = item if isinstance(item, dict) else {"match_type": item}
        mode = str(entry.get("match_type") or entry.get("kind") or raw).casefold()
        phrase = bool(re.search("phrase|词组|短语", mode))
        exact = bool(re.search("exact|精准|精确", mode))
        if phrase == exact:
            raise ValueError("领星已标记否定，但无法确定否定匹配方式，请核对搜索词明细。")
        group_id = entry.get("ad_group_id") or entry.get("group_id")
        level = (entry.get("ng_level") or entry.get("negative_level") or entry.get("scope")
                 or entry.get("negative_scope"))
        if not level and group_id and str(group_id) != "0":
            level = "ad_group"
        if not level:
            level = r.get("negative_scope")
        if level and not re.search("campaign|活动|group|广告组|^组", str(level), re.I):
            raise ValueError("无法确定已有否定的作用层级，请核对搜索词明细。")
        if not level:
            level = mode if re.search("campaign|活动|ad[ _-]?group|广告组", mode) else raw
        scope = "campaign" if re.search("campaign|活动", str(level), re.I) else "ad_group"
        text = (entry.get("keyword_text") or entry.get("negative_keyword") or entry.get("negative_term")
                or entry.get("raw_term") or entry.get("term"))
        if not text and len(labels) <= 1:
            text = r.get("negative_term")
        if not text and phrase and len(labels) > 1:
            if not allow_missing:
                raise ValueError("同一行有多条已有否定，但缺少实际否定词组，请核对搜索词明细。")
            text=""
        elif not text:
            # A legacy flag or an exact match can use the query itself.
            text = r.get("query", r.get("term"))
        group_id = (group_id or r.get("ad_group_id") or r.get("group_id") or "") if scope == "ad_group" else ""
        parsed.append(dict(kind="phrase" if phrase else "exact", scope=scope, term=normalize(text) if text else "",
                           raw_term=text, group_id=str(group_id),
                           negative_id=str(entry.get("negative_id") or entry.get("keyword_id") or "")))
    return parsed


def _row(campaign, r, *, allow_missing=False):
    for key in ("profile_id", "campaign_id", "portfolio_id", "currency"):
        if r.get(key) and campaign.get(key) and str(r[key]) != str(campaign[key]):
            raise ValueError("搜索词与选定广告活动的归属或币种不一致")
    term = r.get("query", r.get("term"))
    normalized = normalize(term)
    entries = _negative(r,allow_missing=allow_missing)
    # Keep the legacy, mutually exclusive row counts and display fields. Only
    # coverage uses the full list, so multiple matches never multiply spend.
    primary = max(entries, key=lambda e: (e["kind"] == "phrase", e["scope"] == "campaign"),
                  default=dict(kind="none", scope="", term=""))
    orders = _number(r.get("orders"), count=True)
    direct, indirect = (_number(r.get(k), count=True, optional=True) for k in ("direct_orders", "indirect_orders"))
    if direct is not None and indirect is None:
        indirect = orders - direct
    elif direct is None and indirect is not None:
        direct = orders - indirect
    if direct is not None and (min(direct, indirect) < 0 or direct + indirect != orders):
        # Keep total orders when a particular report omits the attribution split.
        direct = indirect = None
    asin = str(r.get("is_asin")).lower() in ("1", "true") or bool(_ASIN.fullmatch(normalized))
    return dict(term=term, normalized=normalized, group_id=str(r.get("ad_group_id") or r.get("group_id") or ""),
                group_name=str(r.get("ad_group_name") or r.get("group_name") or ""),
                keyword=str(r.get("keyword_text") or r.get("target_text") or r.get("targeting_text") or r.get("keyword") or ""),
                match_type=str(r.get("target_match_type") or r.get("match_type") or ""),
                negative=primary["kind"], negative_scope=primary["scope"], negative_term=primary["term"],
                negative_entries=entries,
                is_asin=asin, orders=orders, direct_orders=direct, indirect_orders=indirect,
                spend=_number(r.get("spends", r.get("spend"))),
                clicks=_number(r.get("clicks"), count=True),
                sales=_number(r.get("sales"), optional=True),
                impressions=_number(r.get("impressions"), count=True, optional=True))


def _split(rows):
    def count(field):
        return None if any(r[field] is None and r["orders"] for r in rows) else sum(r[field] or 0 for r in rows)
    return {k: count(k) for k in ("direct_orders", "indirect_orders")}


def _metrics(rows):
    result = _skill.empty()
    for row in rows:
        _skill.add(result, {k: _skill.number(row, k) for k in _skill.FIELDS})
    _skill.finish(result)
    result.update(_split(rows))
    return result


def _root_names(queries, extra):
    """Initial labels are hints only. Codex may name any observed span, even once."""
    labels = {**LABELS, **extra}
    for q in queries:
        for w in q.split():
            labels.setdefault(w, _label(w) or ("连接词" if w in STOP else "待核实属性"))
    return labels


# Root evidence may span punctuation, but matched advertiser negatives and
# complete-search performance must continue to use the unexpanded query.
_ROOT_SEPARATOR = re.compile(r"[-‐‑‒–—―﹣·•!?()\[\]{}「」…。！？]+|\.(?!\d)")


def _root_keys(q, forms=None):
    def spans(text):
        words = text.split()
        return {" ".join(words[i:j]) for i in range(len(words)) for j in range(i+1, len(words)+1)}
    keys = spans(q)
    split = _ROOT_SEPARATOR.sub(" ", q).strip()
    if split and split != q:
        keys.update(spans(normalize(split, forms)))
    # The source workbook includes the joined spelling in this root alone.
    # Keep "nonslip" also, without inventing neighboring multiword spans.
    if "nonslip" in keys:
        keys.add("non slip")
    return keys


def _aggregate(rows, extra, forms=None):
    active = [r for r in rows if r["negative"] == "none"]
    by_term = defaultdict(list)
    for r in active:
        if not r["is_asin"]:
            by_term[r["normalized"]].append(r)
    labels = _root_names(by_term, extra)
    # Keep raw spellings for the report even though the aggregator receives normalized values.
    mapped = [{**r, "term": r["normalized"]} for r in rows]
    if mapped:
        stats = _skill.aggregate(mapped, {})
    else:
        stats = dict(total=_metrics([]), terms={}, roots={}, counts=dict.fromkeys(
            ("raw", "negative_exact", "negative_phrase", "active", "text", "normalized", "asin"), 0),
            negatives={"phrase": [], "exact": []})
    stats["total"].update(_split(active))
    stats["raw_total"] = _metrics(rows)
    support = defaultdict(list)
    for q, g in stats["terms"].items():
        g["variants"] = sorted({r["term"] for r in by_term[q]})
        g.update(_split(by_term[q]))
        for key in sorted(_root_keys(q, forms)):
            support[key].append(q)
            if " " not in key and key not in labels:
                labels[key] = _label(key) or ("连接词" if key in STOP else "待核实属性")
    # Recalculate from each distinct supporting query. Never decorate adjacent
    # attributes automatically or count a hit twice because two spellings occur.
    for k, queries in sorted(support.items()):
        if len(queries) == 1:
            whole = stats["terms"][queries[0]]
            root = {a:b for a,b in whole.items() if a != "variants"}
        else:
            root = _metrics([r for q in queries for r in by_term[q]])
        stats["roots"][k] = dict(root, coverage=len(queries))
    # Group-only exclusions must not block the same term in an unaffected group.
    group=lambda r:r["group_id"] or r["group_name"]
    groups={group(r) for r in rows}
    full={"exact":set(),"phrase":set()}
    partial=defaultdict(set)
    for r in rows:
        for entry in r["negative_entries"]:
            key,word=entry["kind"],entry["term"]
            if not word:continue
            if entry["scope"]=="campaign":
                full[key].add(word)
            else:
                gid=entry["group_id"] or group(r)
                groups.add(gid)
                partial[key,word].add(gid)
    for (key,word),ids in partial.items():
        # Legacy single-scope files can omit all group identifiers. Do not
        # upgrade partially identified groups to campaign coverage.
        if ids==groups and ("" not in groups or groups=={""}):
            full[key].add(word)
    stats["negatives"]={k:sorted(v) for k,v in full.items()}
    for items in (stats["roots"],stats["terms"]):
        for q,m in items.items():
            m["blocked"]=(items is stats["terms"] and q in full["exact"]) or any(_hit(q,w) for w in full["phrase"])
    # Standard JSON types for direct API responses and report.mjs.
    return json.loads(json.dumps(stats, default=float, allow_nan=False)), labels, support, active


def _money(value, currency):
    if value is None:
        return "未提供"
    return ("$" if currency == "USD" else currency + " ") + f"{value:,.2f}"


def _snapshot_rules(rules):
    """Copy before any external review so concurrent jobs never share mutable state."""
    values = dict(DEFAULT_RULES if rules is None else rules)
    if values.keys() != DEFAULT_RULES.keys() or any(type(x) is not int or x <= 0 for x in values.values()):
        raise ValueError("需要完整的五项正整数规则。")
    return values


def _thresholds(campaign, currency, notes, rules=DEFAULT_RULES):
    exact, harvest = rules["exactSpend"], rules["harvestSpend"]
    if currency == "USD":
        return exact, harvest
    try:
        rate = Decimal(str(campaign.get("usd_to_local")))
        if not rate.is_finite() or rate <= 0:
            raise InvalidOperation
        amounts = tuple(float((n * rate).quantize(Decimal("0.01"), rounding=ROUND_CEILING))
                        for n in (exact,harvest))
    except (InvalidOperation, ValueError):
        notes.append(f"未取得有效的美元兑 {currency} 汇率，无法核实精准否定和收割金额，词根及拓词按本币分析。")
        return None, None
    notes.append(f"按 1 美元兑换 {rate} {currency} 将 {exact} 和 {harvest} 美元分别换算为本币，金额向上取至分。")
    return amounts


def rule_candidates(stats, campaign, rules, core=""):
    """Preview numeric gates only, without re-fetching data or invoking the reviewer."""
    limits = _snapshot_rules(rules)
    currency = campaign.get("currency") or "币种待核实"
    exact_floor, harvest_floor = _thresholds(campaign, currency, [], limits)
    plan = dict(rules=limits, currency=currency, minSpend=exact_floor, minHarvestSpend=harvest_floor)
    exact, harvest = _judge.query_candidates(stats, plan, _hit)
    attributes = [q for q, m in stats["roots"].items()
                  if q != core and m["orders"] >= limits["attributeOrders"]]
    return dict(exact=sorted(exact), harvest=sorted(harvest), attributes=sorted(attributes),
                minSpend=exact_floor, minHarvestSpend=harvest_floor)


def _scope_notes(campaign, rows, stats, plan):
    notes = plan["notes"]
    raw = stats["raw_total"]
    cur = plan["currency"]
    labels = {"clicks":"点击","spend":"花费","orders":"订单","sales":"销售额"}
    diff = []
    for k, label in labels.items():
        if campaign.get(k) is None or raw[k] is None:
            continue
        delta = Decimal(str(raw[k])) - Decimal(str(campaign[k]))
        if delta:
            num = _money(abs(delta),cur) if k in ("spend","sales") else str(abs(int(delta)))
            diff.append(label + ("多 " if delta>0 else "少 ") + num)
    if diff:
        notes.append("搜索词原始明细较活动汇总" + "、".join(diff) + "。未将差额分摊到搜索词。")
    if rows and any(not ("st_negative" in r or "st_negatives" in r or "negative" in r) for r in rows):
        notes.append("部分行缺少否定标记，按未标记计入统计，执行前须核对已有否定。")
    impact = stats["negative_impact"]
    if impact["coverage"]:
        notes.append(f"拟否定范围合并去重后覆盖 {impact['coverage']} 组搜索词、{impact['clicks']} 次点击、"
                     f"花费 {_money(impact['spend'],cur)}、{impact['orders']} 单。历史花费不等于可节省金额。")


def analyze(campaign, rows, period, *, reviewer=None, progress=None, statistics_only=False, best_effort=False, rules=None):
    """Build a complete, JSON-serializable seven-sheet report for one Lingxing campaign."""
    limits = _snapshot_rules(rules)
    normalized = [_row(campaign,r,allow_missing=statistics_only) for r in rows]
    extra={normalize(q):label for q,label in (campaign.get("root_labels") or {}).items() if label}
    titles=[normalize(t) for t in (campaign.get("product_titles") or [campaign.get("product_title")]) if t]
    forms={}
    if best_effort and not statistics_only:
        request=reviewer or _judge._transport.request
        def reviewer(prompt,schema):
            try:
                return request(prompt,schema)
            except _judge._transport.InvalidReply:
                return {}
    if not statistics_only:
        forms, extra, titles = lexical_evidence(normalized,titles,extra,reviewer,progress)
    stats, labels, support, active = _aggregate(normalized,extra,forms)
    total = stats["total"]
    groups = {r["group_id"] or r["group_name"]:r["group_name"] or r["group_id"]
              for r in normalized if r["group_id"] or r["group_name"]}
    targets = sorted({r["keyword"] for r in normalized if r["keyword"]})
    names_by_type = {"exact":"精准匹配","phrase":"词组匹配","broad":"广泛匹配","auto":"自动投放"}
    modes = sorted({names_by_type.get(r["match_type"].lower(),r["match_type"])
                    for r in normalized if r["match_type"]})
    currency = campaign.get("currency") or "币种待核实"
    categories = {q:labels.get(q) or _label(q) or "待核实属性"
                  for q,g in sorted(stats["roots"].items(),key=lambda item:(-item[1]["clicks"],-item[1]["coverage"],item[0]))
                  if labels.get(q) and labels[q] not in {"连接词","待核实属性"}}
    # Keep explicitly identified roots in the review even if their category is blank.
    for q,label in extra.items():
        if label=="待核实属性" and q in stats["roots"]:
            categories.setdefault(q,label)
    cost = _money(total["cpa"],currency)
    basis = (f"全活动未标记否定流量的 CPA 为 {cost}。主要比较 CPA，结合 CVR、ACoS 和成交词核对风险。"
             if total["cpa"] else "有效订单或花费为零，缺少可比较的 CPA，暂不按相对成本判断优劣。")
    names = list(groups.values())
    group = "、".join(names[:3]) + (f" 等 {len(groups)} 组" if len(groups)>3 else "")
    target = " ".join([str(campaign.get("type") or "全部投放").upper(), "、".join(modes[:6]),
                       f"共 {len(targets)} 个投放词" if len(targets)!=1 else targets[0]]).strip()
    notes = [f"活动 ID {campaign.get('campaign_id') or '待核对'}，按活动读取全部广告组及投放。"
             "搜索词报告中的词面不代表商品实物属性。"]
    threshold, harvest_floor = _thresholds(campaign,currency,notes,limits)
    if threshold is not None and not statistics_only:
        notes.append(f"精准否定仅考虑花费至少 {_money(threshold,currency)} 的零单完整词，结合约 20 次点击和本活动 CPA 综合判断。"
                     f"收割需超过 {limits['harvestClicks']} 次点击、至少 {limits['harvestOrders']} 单、"
                     f"花费达到 {_money(harvest_floor,currency)} 且 CPA 合理。")
    if titles:notes.append("投放商品标题核对依据为 "+"、".join(dict.fromkeys(campaign.get("product_titles") or [campaign.get("product_title")]))+"。")
    if not statistics_only:
        notes.append("以实际花费和成交判断。词组否定同时汇总出单与未出单词，复核可能被拦截的实际订单。")
        notes.append(f"词根词频不设订单门槛。用于拓词和组合的属性根至少 {limits['attributeOrders']} 单，以 CPA 为主，数据量大优先，较小数据可补充。")
    if len(groups)>1:
        notes.append("多广告组按搜索词合并。活动级否定会影响所有广告组，请逐组复核成交和商品差异。")
    if any(r["negative"]!="none" for r in normalized):
        scopes = sorted({"广告组" if e["scope"]=="ad_group" else "活动"
                         for r in normalized for e in r["negative_entries"]})
        notes.append(f"已排除{'、'.join(scopes)}级标记否定行。其他未标记行保留实绩。优质词收割单独提示冲突。新增拓词按完整目标核对已有和拟加否定。")
    if total["direct_orders"] is None:
        notes.append("部分成交缺少可核对的直接及间接归因，本期不根据缺失值推断直接订单。")
    plan = dict(policy=POLICY,period=period.replace(" - "," 至 "), campaign=campaign["name"], group=group or "全部广告组",
                target=target, market=campaign.get("store") or campaign.get("country") or "站点待核实",
                currency=currency, source="领星广告活动搜索词报告，使用报告归因口径，未提供具体归因天数。",
                basis=basis,minClicks=None,minSpend=threshold,minHarvestSpend=harvest_floor,core="",categories=categories,
                phrase=[],exact=[],harvest=[],expand=[],tests=[],exclude=[],notes=notes,empty={})
    if rules is not None:
        plan["rules"] = limits
    if statistics_only:
        notice="本次提供搜索词明细、词根及广告指标，可直接查看和导出。"
        if campaign.get("negative_details_missing"):
            notes.append("部分已有否定缺少词组原文，已标记的行只计入原始明细。")
        plan["basis"]="指标按有效搜索词汇总，已标记的否定行保留在原始明细中。"
        plan["review"]=dict(mode="statistics_only",provider="本机统计",notice=notice,
                            rounds=0,exactReview=[],skippedPhrases=[])
        notes.insert(0,notice)
        # Include unclassified observed words even when there is no known label.
        for q in stats["roots"]:
            if " " not in q and q not in STOP:
                categories.setdefault(q,"未分类")
    else:
        if best_effort:plan["incomplete"]=[]
        _judge.review(stats, plan, support, active, {r["normalized"] for r in normalized},
                      titles, lambda q:normalize(q,forms), _metrics, _hit, reviewer, progress)
        # Let all normal review stages supply categories first. Batch only remaining gaps.
        root_labels=plan.get("rootLabels",{})
        missing=[q for q,label in root_labels.items() if label=="待核实属性"]
        if missing:
            if progress:progress("结合完整搜索词和商品标题补充词根分类")
            fixed=_lex.complete_labels(missing,support,titles,reviewer or _judge._transport.request,ReviewError)
            root_labels.update(fixed)
            plan["categories"].update({q:v for q,v in fixed.items() if q in plan["categories"]})
            plan["review"]["detailCategories"]=dict(root_labels)
    plan["review"]["combinationMode"]=COMBINATION_MODE
    plan["review"]["wordForms"]=forms
    plan["review"].setdefault("orderReview",[])
    if forms:
        notes.append("单复数合并记录。"+"、".join(k+" → "+v for k,v in sorted(forms.items()))+"。")
    core = plan["core"]
    phrases = {q for q,_ in plan["phrase"]}
    exact = {q for q,_ in plan["exact"]}
    hits = exact | {q for root in phrases for q in support[root] if _hit(q, root)}
    affected = [r for r in active if not r["is_asin"] and r["normalized"] in hits]
    stats["negative_impact"] = dict(_metrics(affected), coverage=len(hits))
    stats["phrase_impact"] = {}
    for i,(q,note) in enumerate(plan["phrase"]):
        matched = {t for t in support[q] if _hit(t,q)}
        impact = dict(_metrics([r for r in active if not r["is_asin"] and r["normalized"] in matched]),
                      coverage=len(matched))
        stats["phrase_impact"][q] = impact
        root = stats["roots"][q]
        if root["coverage"]!=impact["coverage"]:
            detail=(f"整根统计含标点分词或连写，共 {root['coverage']} 词、{root['clicks']} 点击、"
                    f"花费 {_money(root['spend'],currency)}、{root['orders']} 单。表中数值按本站连续词组预览，"
                    f"少覆盖 {root['coverage']-len(matched)} 词、{root['clicks']-impact['clicks']} 点击、"
                    f"{root['orders']-impact['orders']} 单。")
            plan["phrase"][i]=[q,note+" "+detail]
    _scope_notes(campaign, rows, stats, plan)
    plan["already_harvested"]=[q+" "+core for q,_ in plan["expand"] if q+" "+core in plan["harvest"]]
    if plan["already_harvested"]:
        notes.append("数据型拓词中下列完整词已收割，不重复投放，分别为 "+"、".join(plan["already_harvested"])+"。")
    if statistics_only:
        plan["empty"]={name:notice for name in
                       ("词组否定","精准否定","优质词收割","数据型拓词","人造组合测试")}
        plan["empty"]["词根词频"]="本期没有可统计的文字词根。"
    elif threshold is None:
        plan["empty"]["优质词收割"]="缺少本期汇率。"
        plan["empty"]["精准否定"]=f"缺少本期汇率，无法核实 {limits['exactSpend']} 美元门槛。"
    elif not plan["exact"]:
        audit=plan["review"].get("exactReview",[])
        plan["empty"]["精准否定"]=(f"完成 {len(audit)} 个候选的逐词复核，无需单独精准否定。"
                                   if audit else "未发现达到金额条件且未被已有否定覆盖的零单完整词。")
    # An unanswered item is neither a recommendation nor a negative conclusion.
    for module in plan.pop("incomplete",[]):
        plan["empty"][module]="本次暂无可展示的内容。"
    return json.loads(json.dumps(dict(stats=stats, plan=plan, rows=normalized), default=float, allow_nan=False))


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="单广告活动搜索词分析")
    parser.add_argument("campaign",type=Path)
    parser.add_argument("rows",type=Path)
    parser.add_argument("period")
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    spec=json.loads(args.campaign.read_text("utf-8-sig"))
    data=_skill.read_rows(args.rows)
    args.output.mkdir(exist_ok=True,parents=True)
    files={k:args.output/(k+".json") for k in ("plan","rows","stats")}
    if any(f.exists() for f in files.values()):
        parser.error("输出目录已有同名文件，请指定新目录以保留原始数据。")
    try:
        result=analyze(spec,data,args.period)
    except ReviewError as exc:
        parser.error(str(exc))
    for key,path in files.items():
        path.write_text(json.dumps(result[key],ensure_ascii=False,allow_nan=False),"utf8")
    print(json.dumps({key:len(result["plan"][key]) for key in ("phrase","exact","harvest","expand","tests")}))
