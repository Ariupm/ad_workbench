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