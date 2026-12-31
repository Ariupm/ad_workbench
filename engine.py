"""Use the rules bundled with this release, independent of the global skill."""
from pathlib import Path
import runpy

SCRIPT = Path(__file__).resolve().parent / "analysis" / "campaign.py"
_shared = runpy.run_path(str(SCRIPT))
analyze = _shared["analyze"]
normalize = _shared["normalize"]

ReviewError = _shared['ReviewError']
POLICY = _shared['POLICY']
COMBINATION_MODE = _shared['COMBINATION_MODE']
DEFAULT_RULES = dict(_shared["DEFAULT_RULES"])
rule_candidates = _shared["rule_candidates"]


def request_rule_chat(prompt, schema):
    """Share the isolated, concurrency-limited CLI transport with analysis jobs."""
    return _shared["_judge"]._transport.request(prompt, schema)
