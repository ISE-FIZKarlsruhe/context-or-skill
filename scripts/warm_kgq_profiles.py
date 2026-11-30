"""Build the kgq class profile of every class with instances into the agent's cache before a
long run (data/kgq_cache, or $KGQ_CACHE_DIR; the run scripts use the default).

    python scripts/warm_kgq_profiles.py [--endpoint URL] [--sample 300] [--workers 4]

On the v2.2.1 snapshot the two-hop section of a class profile takes from seconds to minutes in
kgq's own query form, so a class profiled for the first time stalls the episode that asks for it
-- in every process, since each has its own run of the agent. kgq caches a profile only when
every section of it was built. Each class not yet cached is profiled here with kgq's own
command, as the agent would; a class whose section times out on the store (after kgq's 120 s) is
profiled once more with its sampled instances given as a VALUES list, which the store plans
well (the instances the same LIMIT query returns), and cached. Classes already in the cache are
left as they are, so every profile an earlier run used stays the same.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.agent import load_kgq  # noqa: E402

_SAVE = threading.Lock()                     # one cache write at a time in this process


def _kgq():
    """A kgq module of the worker's own (load_kgq runs kgq.py afresh), its cache writes locked."""
    k = load_kgq()
    merge = k._merge_save

    def locked(name, entries):
        with _SAVE:
            return merge(name, entries)
    k._merge_save = locked
    return k


def _profile(k, endpoint: str, cls: str, sample: int, refresh: bool) -> tuple[str, float]:
    """kgq's class profile, as the agent asks for it (its output and the seconds it took)."""
    buf, t = io.StringIO(), time.time()
    try:
        with contextlib.redirect_stdout(buf):
            k.cmd_class(argparse.Namespace(endpoint=endpoint, cls=cls, sample=sample, top=25, top_in=12,
                                           refresh=refresh))
    except SystemExit as e:                   # kgq reports user errors via sys.exit(msg)
        buf.write(str(e.code or ""))
    except Exception as e:                    # noqa: BLE001 -- reported, the next class follows
        buf.write(f"ERROR: {type(e).__name__}: {e}")
    return buf.getvalue(), time.time() - t


def _build(endpoint: str, cls: str, sample: int) -> tuple[str, float, str]:
    """(how the profile got into the cache, seconds, the last output line when it did not)."""
    k = _kgq()
    name = k._key(endpoint) + "_profiles.json"
    cached = lambda: "%s|%d" % (cls, sample) in k._load(name, {})   # noqa: E731
    if cached():
        return "cached before", 0.0, ""
    _, secs = _profile(k, endpoint, cls, sample, refresh=False)
    if cached():
        return "built", secs, ""
    # a section timed out: the same sample as a VALUES list, in every query of this profile
    sub = k._sample("s", cls, sample)
    _, bs = k.select(endpoint, "SELECT DISTINCT ?s WHERE { ?s a <%s> } LIMIT %d" % (cls, sample), 60)
    values = "VALUES ?s { %s }" % " ".join("<%s>" % b["s"]["value"] for b in bs if b["s"]["type"] == "uri")
    real = k.select
    k.select = lambda ep, q, timeout=60: real(ep, q.replace(sub, values), timeout)
    out, secs2 = _profile(k, endpoint, cls, sample, refresh=True)
    if cached():
        return "built from a VALUES sample", secs + secs2, ""
    return "not cached", secs + secs2, (out.strip().splitlines() or [""])[-1][:160]


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--endpoint", default=os.getenv("SPARQL_ENDPOINT", "http://localhost:8890/sparql"))
    ap.add_argument("--sample", type=int, default=300, help="instances per profile (the agent uses 300)")
    ap.add_argument("--workers", type=int, default=4, help="classes profiled at the same time")
    args = ap.parse_args()
    k = _kgq()
    kg = k.KG(args.endpoint)
    if not kg.ov:                             # no cached overview yet: build it as the agent does
        with contextlib.redirect_stdout(io.StringIO()):
            k.cmd_overview(argparse.Namespace(endpoint=args.endpoint, refresh=False, top=40))
        kg = k.KG(args.endpoint)
    classes = [c for c, n in (kg.ov or {}).get("classes", []) if n > 0]
    print(f"[warm] {len(classes)} classes with instances; cache {k.CACHE}; {args.workers} workers", flush=True)
    stats: dict[str, int] = {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        jobs = {pool.submit(_build, kg.ep, c, args.sample): c for c in classes}
        for i, job in enumerate(as_completed(jobs), 1):
            c = jobs[job]
            try:
                how, secs, last = job.result()
            except Exception as e:            # noqa: BLE001
                how, secs, last = "not cached", 0.0, f"{type(e).__name__}: {e}"
            stats[how] = stats.get(how, 0) + 1
            if how != "cached before":
                print(f"[{i}/{len(classes)}] {kg.short(c)}: {how} ({secs:.1f}s){': ' + last if last else ''}",
                      flush=True)
    print(f"[warm] done in {time.time() - t0:.0f}s: " + ", ".join(f"{h}: {n}" for h, n in stats.items()), flush=True)


if __name__ == "__main__":
    main()
