#!/usr/bin/env python3
"""
kg_snapshot.py — a pinned, local copy of a MatWerk KG release behind a SPARQL endpoint.

The live store (https://nfdi.fiz-karlsruhe.de/matwerk/sparql) cannot be pinned to a release,
drifts between releases, has outages, and has quirks that change scores (cost-estimator
refusals, 10,000-row cap, broken form POST). For reproducible evaluation, serve the release
dumps published on Zenodo instead:

    python scripts/kg_snapshot.py fetch                     # v2.2.1 dumps + ontology graphs -> data/kg_snapshot/v2.2.1/
    bash scripts/kg_snapshot_virtuoso.sh                    # serve them from Virtuoso (Docker) on :8890, or
    python scripts/kg_snapshot.py serve --port 7878         # ... in-process with pyoxigraph (slow on OPTIONALs)
    MODELS=qwen3.5:27b bash scripts/crosskg/run.sh             # the evaluation, on :8890

`fetch` also copies the tracked dump of the ontology graphs served with the release
(data/ontology_snapshots/) in as graph .../matwerk/ontologies, so classes and properties have
their labels on the snapshot as on the live store.

Each dump is loaded into its own named graph (IRI from the release manifest), and the default
graph is the UNION of all named graphs — as on the live store. Answers SPARQL 1.1 protocol
requests: GET ?query=, POST application/sparql-query, POST form-encoded. Needs `pyoxigraph`
(pip install pyoxigraph; tested with 0.4.11) — use a separate venv if you like.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RECORD = "23531121"            # MatWerk KG v2.2.1 (doi:10.5281/zenodo.23531121)
DEFAULT_DIR = ROOT / "data" / "kg_snapshot" / "v2.2.1"
GRAPH_BASE = "https://nfdi.fiz-karlsruhe.de/matwerk/"
DEFAULT_ONTOLOGIES = ROOT / "data" / "ontology_snapshots" / "matwerk-kg-v2.2.1_ontologies.ttl"


def cmd_fetch(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rec = json.load(urllib.request.urlopen(f"https://zenodo.org/api/records/{args.record}", timeout=60))
    files = [f for f in rec["files"] if f["key"].endswith(".ttl") and not f["key"].endswith("_metadata.ttl")]
    for f in files:
        dest = out / f["key"]
        if dest.exists() and dest.stat().st_size == f["size"]:
            print(f"  have {f['key']}")
            continue
        print(f"  get  {f['key']} ({f['size'] / 1e6:.1f} MB)")
        urllib.request.urlretrieve(f["links"]["self"], dest)
    # The dumps hold only the data graphs; the ontology graphs the live store serves with the
    # release are tracked in the repo. Copy them in as one graph, .../matwerk/ontologies.
    onto = Path(args.ontologies) if args.ontologies else None
    if onto and onto.exists():
        (out / "ontologies.ttl").write_bytes(onto.read_bytes())
        (out / "ontologies.ttl.graph").write_text(GRAPH_BASE + "ontologies\n", encoding="utf-8")
        print(f"  copy {onto.name} -> ontologies.ttl <{GRAPH_BASE}ontologies>")
    else:
        print(f"  no ontology graphs ({onto}): pass --ontologies, or the snapshot lacks MWO/BFO terms")
    (out / "SOURCE.json").write_text(json.dumps({
        "zenodo_record": args.record, "doi": rec.get("doi"), "title": rec["metadata"].get("title"),
        "files": [f["key"] for f in files], "ontologies": str(onto) if onto and onto.exists() else None,
        "fetched": time.strftime("%Y-%m-%d")}, indent=1), encoding="utf-8")
    print(f"{len(files)} dumps in {out}")
    return 0


def _graph_iri(path: Path) -> str:
    # spreadsheets_validated_v2.2.1.ttl -> https://nfdi.fiz-karlsruhe.de/matwerk/spreadsheets_validated
    name = path.stem.rsplit("_v", 1)[0] if "_v" in path.stem else path.stem
    return GRAPH_BASE + name


def load_store(dump_dir: Path, extra: list[str]):
    from pyoxigraph import NamedNode, RdfFormat, Store
    store = Store()                                        # in memory
    sources = [(p, _graph_iri(p)) for p in sorted(dump_dir.glob("*.ttl")) if not p.stem.endswith("_metadata")]
    sources += [(Path(e), GRAPH_BASE + "ontologies") for e in extra]
    for path, graph in sources:
        t0 = time.time()
        store.bulk_load(path=str(path), format=RdfFormat.TURTLE, to_graph=NamedNode(graph))
        print(f"  loaded {path.name} -> <{graph}> ({time.time() - t0:.1f}s)", flush=True)
    print(f"store: {len(store):,} quads", flush=True)
    return store


def make_handler(store):
    from pyoxigraph import QueryResultsFormat

    class Handler(BaseHTTPRequestHandler):
        def _query(self, query: str) -> None:
            try:
                results = store.query(query, use_default_graph_as_union=True)
                if hasattr(results, "serialize"):          # SELECT / ASK
                    body = results.serialize(format=QueryResultsFormat.JSON)
                    ctype = "application/sparql-results+json"
                else:                                      # CONSTRUCT / DESCRIBE
                    from pyoxigraph import RdfFormat, serialize
                    body = serialize(results, format=RdfFormat.N_TRIPLES)
                    ctype = "application/n-triples"
                code = 200
            except Exception as e:                         # noqa: BLE001 — report as a 400, like most stores
                body, ctype, code = f"Query error: {e}".encode("utf-8"), "text/plain; charset=utf-8", 400
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "query" not in qs:
                self.send_error(400, "missing ?query=")
                return
            self._query(qs["query"][0])

        def do_POST(self):  # noqa: N802
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype == "application/sparql-query":
                self._query(raw)
            elif ctype == "application/x-www-form-urlencoded":
                qs = urllib.parse.parse_qs(raw)
                if "query" not in qs:
                    self.send_error(400, "missing query parameter")
                    return
                self._query(qs["query"][0])
            else:
                self.send_error(415, f"unsupported Content-Type {ctype!r}")

        def log_message(self, fmt, *args):             # quiet; one line per request
            sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    return Handler


def cmd_serve(args) -> int:
    store = load_store(Path(args.dir), args.extra)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(store))
    print(f"SPARQL endpoint ready: http://{args.host}:{args.port}/sparql", flush=True)
    server.serve_forever()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Pinned local MatWerk KG release behind SPARQL.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download a release's graph dumps from Zenodo")
    f.add_argument("--record", default=DEFAULT_RECORD)
    f.add_argument("--out", default=str(DEFAULT_DIR))
    f.add_argument("--ontologies", default=str(DEFAULT_ONTOLOGIES),
                   help="Turtle dump of the ontology graphs served with the release")
    s = sub.add_parser("serve", help="serve the dumps (one named graph each) over SPARQL")
    s.add_argument("--dir", default=str(DEFAULT_DIR))
    s.add_argument("--extra", nargs="*", default=[], help="additional Turtle files (e.g. the ontology graphs)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=7878)
    args = ap.parse_args()
    return {"fetch": cmd_fetch, "serve": cmd_serve}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
