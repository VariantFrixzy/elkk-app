"""Verifies every libobs function in elkapp.obs._SIGS exists in the bundled obs.dll, and that every L.obs_* used in the code is declared."""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from elkapp import engine, obs  # noqa: E402

lib = obs.Lib(str(engine.runtime_dir() / "bin"))
missing = []
for ent in obs._SIGS:
    if ent is None:
        continue
    try:
        getattr(lib.dll, ent[0])
    except AttributeError:
        missing.append(ent[0])
declared = {e[0] for e in obs._SIGS if e}
used = set()
for p in (root / "elkapp").rglob("*.py"):
    used |= set(re.findall(r"\bL\.(obs_\w+)|\blib\.(obs_\w+)|\bLIB\.(obs_\w+)", p.read_text("utf-8")) and
                [m for t in re.findall(r"\b(?:L|lib|LIB)\.(obs_\w+)", p.read_text("utf-8")) for m in [t]])
undeclared = sorted(u for u in used if u not in declared)
print("missing from obs.dll:", missing)
print("used but undeclared:", undeclared)
sys.exit(1 if missing or undeclared else 0)
