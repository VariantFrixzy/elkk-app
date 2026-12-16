"""Headless Core test: scene ownership, collection save/load, a 6 s recording through Core."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from elkapp.core import Core  # noqa: E402
from elkapp.settings import Store  # noqa: E402


def main(out: str) -> int:
    root = Path(out)
    root.mkdir(parents=True, exist_ok=True)
    core = Core(Store(root / "data"))
    core.store["output"]["rec_path"] = str(root / "rec")
    core.start()
    E = core.engine
    print("scenes:", core.scene_names(), "current:", core.scene_name)
    n = core.add_scene("Second")
    s = E.get_source(n)
    print("added scene survives:", bool(s), n)
    E.release(s)
    ok, msg = core.start_record()
    print("record:", ok, msg)
    t0 = time.time()
    while time.time() - t0 < 6:
        core.drain()
        time.sleep(0.1)
    core.stop_record()
    time.sleep(1.5)
    for ev in core.drain():
        print("event", ev)
    p = getattr(core, "rec_path", None)
    print("file:", p, p.stat().st_size if p and p.exists() else None)
    st = core.stats()
    print("fps", st["fps"], "lagged", st["lagged"], "frames", st["frames"])
    core.save_collection()
    core.shutdown()
    print("shutdown ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
