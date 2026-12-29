"""Aggregate one Amazon campaign extract. Never changes ads or chooses targets."""
import argparse
import csv
import io
import json
import re
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

FIELDS = ("clicks", "spend", "orders", "sales", "impressions")
REQUIRED = {"term", *FIELDS[:3]}
# Inflect known *nouns* forward instead of trimming an arbitrary query's
# final "s". Each abbreviation, dimension, brand and unrecognized word
# retains its spelling until a contextual review has confirmed a mapping.
NOUNS = """rug runner mat carpet doormat rugpad pad hallway bedroom bathroom room
kitchen entryway door floor stair step corridor office patio porch
apartment dorm kid toddler pet dog cat sink home area space house
cover set pattern flower stripe color size yard corner bath bed table
couch livingroom diningroom stairway tread staircase landing hall entrance
entry nursery baby inch footstool doorway walkout basement balcony aisle
mudroom playroom dormitory sunroom restroom walkway lobby garage deck
wall chair sofa bench stool desk vanity cabinet drawer counter window
tile plank board blanket sheet duvet quilt pillow cushion curtain
towel tablecloth placemat napkin throw topper mattress case
pillowcase protector liner underlay underpad gripper border
edge tassel fringe design motif shape line wave dot circle square
rectangle oval triangle diamond butterfly rose garden
ocean mountain rainbow tree bird zebra animal print spot cheetah tiger
lion leopard giraffe bear elephant puppy kitten rabbit dragon dinosaur
shark cowhide skin hide feather paw plant star truck car train game toy
gift girl boy teen adult family person customer parent friend guest
bundle pack piece item product pair roll fabric thread fiber textile
meter centimetre centimeter millimeter length width ring tray box
basket switch accessory brush beach lamp mirror frame candle holder""".split()


def _plural(noun):
    if noun.endswith(("s", "x", "z", "ch", "sh")):
        return noun + "es"
    if re.search(r"[^aeiou]y$", noun):
        return noun[:-1] + "ies"
    return noun + "s"


SINGULAR = {_plural(word): word for word in NOUNS}
SINGULAR.update(feet="foot", children="child", people="person", women="woman",
                men="man", mice="mouse", teeth="tooth", geese="goose",
                oxen="ox", shelves="shelf", knives="knife", wolves="wolf",
                scarves="scarf", loaves="loaf", halves="half", calves="calf")
PHRASES = ("area rug", "runner rug", "rug runner", "living room", "dining room",
           "non slip", "non skid", "low pile", "high pile", "machine washable",
           "front door", "kitchen sink", "home office", "light taupe", "door mat")
DIMENSION = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)(?!\w)")


def basic(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("搜索词、词根和映射须为非空文本")
    value = unicodedata.normalize("NFKC", value).casefold()
    return DIMENSION.sub(r"\1x\2", value).split()


# These spellings already represent singular or invariant forms. Other
# ambiguous items, e.g. "glasses" or a brand ending in s, go to review.
_UNCHANGED = frozenset("""
as is was has his its this thus us vs plus yes always less across indoors
outdoors brass glass grass business series species canvas stainless
mattress dress access class moss fitness princess seamless
""".split())
_AMBIGUOUS = frozenset("criteria phenomena data media bacteria fungi cacti alumni dice".split())


def inflection_candidates(queries):
    """Return unresolved possible plurals, never inferred replacements.

    A noun need not occur in both forms to be reviewed. Reviewers may leave
    any candidate unchanged, e.g. a proper noun or a singular ending in s.
    """
    words = {word for query in queries for word in basic(query)}
    return sorted(word for word in words
                  if word not in SINGULAR and word not in _UNCHANGED
                  and (re.fullmatch(r"[a-z]+(?:-[a-z]+)*s", word)
                       or word in _AMBIGUOUS))


def make_normalizer(aliases):
    mapping = {tuple(basic(k)): basic(v) for k, v in aliases.items()}
    sizes = sorted({len(k) for k in mapping}, reverse=True)

    def normalize(text):
        words, out, i = basic(text), [], 0
        while i < len(words):
            for n in sizes:
                if i + n <= len(words) and tuple(words[i:i+n]) in mapping:
                    out.extend(mapping[tuple(words[i:i+n])])
                    i += n
                    break
            else:
                out.append(SINGULAR.get(words[i], words[i]))
                i += 1
        return " ".join(out)
    return normalize


def read_rows(path):
    data = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".csv":
        reader = csv.DictReader(io.StringIO(data, newline=""))
        names = reader.fieldnames or []
        if not REQUIRED.issubset(names) or len(names) != len(set(names)):
            raise ValueError("CSV 列名重复或缺少 term,clicks,spend,orders")
        return list(reader)
    rows = json.loads(data, parse_float=Decimal)
    if not isinstance(rows, list):
        raise ValueError("JSON 输入须为对象数组")
    return rows


def number(row, name):
    val = row.get(name)
    if name not in REQUIRED and (val is None or not str(val).strip()):
        return None
    n = Decimal(str(val).strip())
    if not n.is_finite() or n < 0 or n.adjusted() > 100:
        raise ValueError(f"{name} 应为非负有限数")
    if name in ("clicks", "orders", "impressions"):
        if n != n.to_integral_value():
            raise ValueError(f"{name} 应为整数")
        return int(n)
    return n


def empty():
    return dict.fromkeys(FIELDS, 0)


def add(dest, src):
    for key in FIELDS:
        a, b = dest[key], src[key]
        dest[key] = None if a is None or b is None else a + b


def finish(group):
    for key, a, b in (("cpa", "spend", "orders"), ("acos", "spend", "sales"),
                      ("cvr", "orders", "clicks"), ("ctr", "clicks", "impressions"),
                      ("cpc", "spend", "clicks")):
        group[key] = group[a] / group[b] if group[b] and group[a] is not None else None


def aggregate(rows, config):
    if not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError("缺少有效明细行")
    for field in ("campaign", "currency"):
        if len({str(r.get(field) or "").strip() for r in rows}) > 1:
            raise ValueError(f"{field} 不一致，请按活动、币种分别运行")
    if set(config) - {"aliases", "roots", "negatives"}:
        raise ValueError("未知配置项")
    norm = make_normalizer(config.get("aliases", {}))
    negative = config.get("negatives", {})
    if set(negative) - {"exact", "phrase"}:
        raise ValueError("negatives 仅接受 exact 和 phrase")

    def normalized_list(values):
        if not isinstance(values, list):
            raise ValueError("roots 和各类否定词须按数组提供")
        return {norm(v) for v in values}

    denied = {k: normalized_list(negative.get(k, [])) for k in ("exact", "phrase")}
    multi = {norm(p) for p in PHRASES} | normalized_list(config.get("roots", []))
    counts = dict(raw=len(rows), negative_exact=0, negative_phrase=0, active=0,
                  text=0, normalized=0, asin=0)
    total, terms, roots = empty(), defaultdict(empty), defaultdict(empty)
    variants = defaultdict(set)
    for i, row in enumerate(rows, 1):
        try:
            if None in row or not REQUIRED.issubset(row):
                raise ValueError("行缺列或存在多余字段")
            term = norm(row["term"])
            flag = str(row.get("negative") or "").strip().casefold()
            if flag in denied:
                denied[flag].add(norm(row.get("negative_term") or row["term"]))
                counts["negative_" + flag] += 1
                continue
            if flag not in ("", "none"):
                raise ValueError("negative 只接受空值、none、exact 或 phrase")
            values = {k: number(row, k) for k in FIELDS}
            add(total, values)
            counts["active"] += 1
            asin = str(row.get("is_asin", "")).strip().casefold()
            if asin not in ("", "1", "0", "true", "false"):
                raise ValueError("is_asin 只接受空值、1、0、true 或 false")
            if asin in ("1", "true") or (not asin and re.fullmatch(r"b0[a-z0-9]{8}", term)):
                counts["asin"] += 1
                continue
            counts["text"] += 1
            add(terms[term], values)
            variants[term].add(row["term"])
        except (ValueError, InvalidOperation) as e:
            raise ValueError(f"第 {i} 条记录无效，检查字段和数字格式。{e}") from e

    counts["normalized"] = len(terms)
    if not counts["active"]:
        total.update(sales=None, impressions=None)
    finish(total)

    def blocked(text):
        return text in denied["exact"] or any(
            f" {p} " in f" {text} " for p in denied["phrase"])

    # Each normalized query contributes its entire performance once per distinct root.
    for key, values in terms.items():
        words = set(key.split())
        words.update(p for p in multi if f" {p} " in f" {key} ")
        for root in sorted(words):
            dest = roots[root]
            add(dest, values)
            dest["coverage"] = dest.get("coverage", 0) + 1
        finish(values)
        values.update(variants=sorted(variants[key]), blocked=blocked(key))
    for root, group in roots.items():
        finish(group)
        group["blocked"] = blocked(root)
    return dict(total=total, terms=dict(terms), roots=dict(roots), counts=counts,
                negatives={k: sorted(v) for k, v in denied.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.output.resolve() in {p.resolve() for p in (args.source, args.config) if p}:
        parser.error("输出不能覆盖输入或配置")
    try:
        config = json.loads(args.config.read_text(encoding="utf-8-sig")) if args.config else {}
        result = aggregate(read_rows(args.source), config)
        text = json.dumps(result, ensure_ascii=False, allow_nan=False, default=float, indent=2)
        args.output.write_text(text + "\n", encoding="utf-8")
        print(json.dumps(result["counts"]))
    except (OSError, ValueError, TypeError, AttributeError, csv.Error) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
