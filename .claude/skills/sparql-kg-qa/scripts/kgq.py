#!/usr/bin/env python3
"""kgq - look inside a SPARQL endpoint and query it, with compact output.

  connect URL      remember URL as the endpoint and print its schema overview (cached)
  overview         print the overview again (--refresh recomputes it)
  search TEXT...   classes, properties and entities whose label contains TEXT
  class CLASS      what instances of CLASS link to (one and two hops), and what links to them
  paths A B        how instances of A connect to B (a class or one entity), up to --hops 2|3
  describe IRI     the triples around one entity
  run [FILE|-]     execute a query: row count, per-column distinct counts, warnings, rows

CLASS, A and B accept a full IRI, <IRI>, a prefixed name (see `overview`) or a label.
Run `kgq.py <command> -h` for options. Python 3.8+, standard library only.
Cache: $KGQ_CACHE_DIR, else ./.kgq
"""
import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict

CACHE = os.environ.get("KGQ_CACHE_DIR") or os.path.join(os.getcwd(), ".kgq")
UA = "kgq/1.0 (sparql-kg-qa skill)"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
WELL_KNOWN = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "dcterms": "http://purl.org/dc/terms/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "foaf": "http://xmlns.com/foaf/0.1/",
    "schema": "http://schema.org/",
    "prov": "http://www.w3.org/ns/prov#",
    "void": "http://rdfs.org/ns/void#",
    "dcat": "http://www.w3.org/ns/dcat#",
    "sh": "http://www.w3.org/ns/shacl#",
    "org": "http://www.w3.org/ns/org#",
    "vcard": "http://www.w3.org/2006/vcard/ns#",
    "time": "http://www.w3.org/2006/time#",
    "geo": "http://www.opengis.net/ont/geosparql#",
    "bibo": "http://purl.org/ontology/bibo/",
    "obo": "http://purl.obolibrary.org/obo/",
    "wd": "http://www.wikidata.org/entity/",
    "wdt": "http://www.wikidata.org/prop/direct/",
    "dbo": "http://dbpedia.org/ontology/",
    "dbr": "http://dbpedia.org/resource/",
}
# The names a graph's own community gives its namespaces (its benchmark queries, its docs): a
# namespace listed here is named so instead of by derivation, and the overview lists it like any
# discovered prefix, so tool output and the graph's own example queries spell terms alike.
GRAPH_PREFIXES = {
    "orkgc": "http://orkg.org/orkg/class/",
    "orkgp": "http://orkg.org/orkg/predicate/",
    "orkgr": "http://orkg.org/orkg/resource/",
    "dblp": "https://dblp.org/rdf/schema#",
}
LABEL_PROPS = ["http://www.w3.org/2000/01/rdf-schema#label",
               "http://www.w3.org/2004/02/skos/core#prefLabel",
               "http://www.w3.org/2004/02/skos/core#altLabel",
               "http://schema.org/name", "http://xmlns.com/foaf/0.1/name",
               "http://purl.org/dc/terms/title"]
# Schema machinery and store internals: never interesting as answer classes.
META_NS = ("http://www.w3.org/2002/07/owl#", "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
           "http://www.w3.org/2000/01/rdf-schema#", "http://www.w3.org/2003/11/swrl#",
           "http://www.openlinksw.com/", "http://www.w3.org/ns/ldp#")
KEEP_META_PROPS = {RDF_TYPE, "http://www.w3.org/2000/01/rdf-schema#label",
                   "http://www.w3.org/2000/01/rdf-schema#comment", "http://www.w3.org/2000/01/rdf-schema#seeAlso",
                   "http://www.w3.org/2002/07/owl#sameAs"}
SYSTEM_GRAPHS = ("http://www.openlinksw.com/", "http://localhost", "urn:core:services",
                 "urn:activitystreams", "http://www.w3.org/ns/ldp", "http://www.w3.org/2002/07/owl")
GENERIC_SEGMENTS = {"ontology", "ontologies", "ont", "ns", "schema", "vocab", "vocabulary", "core",
                    "co", "terms", "resource", "resources", "entity", "prop", "property", "class",
                    "def", "id", "rdf", "owl", "data", "kg"}


class QueryError(Exception):
    pass


# ── transport ────────────────────────────────────────────────────────────────
def _clean_error(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    cut = text.find("SPARQL query:")          # Virtuoso echoes the whole query after this
    return (text[:cut] if cut > 0 else text)[:400]


def sparql(endpoint, query, timeout=60):
    """Run a query; GET when short, else POST the raw query (form POST as last resort)."""
    hdr = {"Accept": "application/sparql-results+json", "User-Agent": UA}
    reqs = []
    url = endpoint + ("&" if "?" in endpoint else "?") + urllib.parse.urlencode({"query": query})
    if len(url) < 4000:
        reqs.append(urllib.request.Request(url, headers=hdr))
    reqs.append(urllib.request.Request(endpoint, data=query.encode("utf-8"),
                                       headers=dict(hdr, **{"Content-Type": "application/sparql-query"})))
    reqs.append(urllib.request.Request(endpoint, data=urllib.parse.urlencode({"query": query}).encode(),
                                       headers=dict(hdr, **{"Content-Type": "application/x-www-form-urlencoded"})))
    last = QueryError("no request sent")
    for req in reqs:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            last = QueryError("HTTP %s: %s" % (e.code, _clean_error(e.read().decode("utf-8", "replace"))))
            if e.code in (405, 406, 413, 414, 415):    # transport rejected: try the next form
                continue
            raise last
        except OSError as e:                           # URLError, timeouts, resets
            raise QueryError("network error or timeout after %ss: %s" % (timeout, e))
        try:
            data = json.loads(body)
        except ValueError:
            last = QueryError("non-JSON response: " + _clean_error(body))
            continue
        if "head" in data or "boolean" in data:
            return data
        if "error" in data:
            raise QueryError(_clean_error(str(data["error"])))
        last = QueryError("unexpected response: " + body[:200])
    raise last


def select(endpoint, query, timeout=60):
    data = sparql(endpoint, query, timeout)
    return data.get("head", {}).get("vars", []), data.get("results", {}).get("bindings", [])


def val(b, v) -> str:
    x = b.get(v)
    return x["value"] if x else ""


def _count(b, v="n") -> int:
    """An aggregate count of a result row; 0 when it is unbound or not a number."""
    try:
        return int(val(b, v) or 0)
    except ValueError:
        return 0


# ── cache and endpoint state ─────────────────────────────────────────────────
def _path(name):
    os.makedirs(CACHE, exist_ok=True)
    return os.path.join(CACHE, name)


def _load(name, default):
    for attempt in range(3):            # a concurrent replace can make a read fail briefly
        try:
            with open(_path(name), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            time.sleep(0.2 * (attempt + 1))
    return default


def _save(name, obj):
    """Write atomically: several sessions may share one cache directory. The temporary file is
    unique per write (several threads of one process, e.g. the agents of a service, may write)."""
    path = _path(name)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=os.path.basename(path) + ".",
                               suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:         # Windows: target briefly open in another process
            time.sleep(0.2 * (attempt + 1))
    os.remove(tmp)


def _merge_save(name, entries):
    """Merge entries into the dict on disk (keeping other sessions' entries) and save. A file that
    exists but could not be read (another writer was replacing it) is left as it is: saving only
    the new entries would drop everything else it holds."""
    current = _load(name, None)
    if current is None:
        if os.path.exists(_path(name)):
            return dict(entries)
        current = {}
    current.update(entries)
    _save(name, current)
    return current


def _key(endpoint):
    return hashlib.sha1(endpoint.encode("utf-8")).hexdigest()[:12]


class KG:
    """One endpoint plus its cached schema overview, prefixes and labels."""

    def __init__(self, endpoint):
        self.ep = endpoint
        self.ov = _load(_key(endpoint) + ".json", None)
        self.labels = _load(_key(endpoint) + "_labels.json", {})
        self.prefixes = dict(WELL_KNOWN)
        if self.ov:
            self.prefixes.update(self.ov.get("prefixes", {}))
        self.class_count = {c: n for c, n in (self.ov or {}).get("classes", [])}

    def save_labels(self, fresh):
        self.labels = _merge_save(_key(self.ep) + "_labels.json", fresh)

    # names
    def short(self, iri):
        best = ""
        for p, ns in self.prefixes.items():
            if iri.startswith(ns) and len(ns) > len(self.prefixes.get(best, "")):
                local = iri[len(ns):]
                if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", local or "_") and local:
                    best = p
        return "%s:%s" % (best, iri[len(self.prefixes[best]):]) if best else "<%s>" % iri

    def term(self, iri, with_label=True):
        lab = self.labels.get(iri) if with_label else None
        return self.short(iri) + (' "%s"' % lab if lab else "")

    def fetch_labels(self, iris):
        need = [i for i in dict.fromkeys(iris)
                if i and i.startswith(("http", "urn")) and i not in self.labels]
        fresh = {}
        for k in range(0, len(need), 60):
            chunk = need[k:k + 60]
            q = ("SELECT ?x ?l WHERE { VALUES ?x { %s } ?x <%s>|<%s> ?l }"
                 % (" ".join("<%s>" % i for i in chunk), LABEL_PROPS[0], LABEL_PROPS[1]))
            got = {}
            try:
                for b in select(self.ep, q, 30)[1]:
                    x, lab = val(b, "x"), b["l"]
                    rank = {"en": 0, "": 1}.get(lab.get("xml:lang", ""), 2)
                    if x not in got or rank < got[x][0]:
                        got[x] = (rank, lab["value"])
            except QueryError:
                continue                # not cached: a later call retries this chunk
            for i in chunk:
                fresh[i] = got.get(i, (0, ""))[1][:70]
        self.labels.update(fresh)
        if fresh:
            self.save_labels(fresh)

    def specific_type(self, types):
        """Most specific of an entity's types = the least populated class."""
        ts = [t for t in types if not t.startswith(META_NS)]
        return min(ts, key=lambda t: (self.class_count.get(t, 0), t)) if ts else None

    # input terms
    def expand(self, text):
        text = text.strip()
        if text.startswith("<") and text.endswith(">"):
            return text[1:-1]
        if re.match(r"^(https?|urn|ftp):", text):
            return text
        m = re.match(r"^([A-Za-z][\w-]*)?:(\S*)$", text)
        if m and (m.group(1) or "") in self.prefixes:
            return self.prefixes[m.group(1) or ""] + m.group(2)
        return None

    def resolve_class(self, text):
        iri = self.expand(text)
        if iri:
            return iri
        hits = [(c, n) for c, n in (self.ov or {}).get("classes", [])
                if self.labels.get(c, "").lower() == text.lower()]
        if not hits:
            hits = [(c, n) for c, n in (self.ov or {}).get("classes", [])
                    if text.lower() in self.labels.get(c, "").lower()]
        if not hits:
            sys.exit("no class labelled %r among instantiated classes; try `search %s`" % (text, text))
        hits.sort(key=lambda h: -h[1])
        if len(hits) > 1:
            print("resolved %r -> %s (%d instances); also: %s" % (
                text, self.term(hits[0][0]), hits[0][1],
                ", ".join("%s (%d)" % (self.term(c), n) for c, n in hits[1:5])))
        return hits[0][0]


# ── prefixes ─────────────────────────────────────────────────────────────────
def _namespace(iri):
    for sep in ("#", "/"):
        if sep in iri[8:]:
            return iri[:iri.rindex(sep) + 1]
    return None


def _derive_prefix(ns, taken):
    u = urllib.parse.urlparse(ns)
    name = ""
    for seg in reversed([s for s in re.split(r"[/#]", u.path) if s]):
        s = re.sub(r"[^A-Za-z0-9]", "", seg).lower()
        if s and s not in GENERIC_SEGMENTS and not re.fullmatch(r"v?\d[\d.]*", s):
            name = s
            break
    if not name:
        host = [p for p in u.netloc.split(".") if p not in ("www", "w3id", "purl", "purls")]
        name = re.sub(r"[^a-z0-9]", "", (host or ["ns"])[0].lower()) or "ns"
    if not name[0].isalpha():
        name = "ns" + name
    name, base, i = name[:12], name[:12], 2
    while name in taken and taken[name] != ns:
        name, i = "%s%d" % (base, i), i + 1
    return name


def _discover_prefixes(iris):
    counts = Counter(ns for ns in map(_namespace, iris) if ns)
    known = set(WELL_KNOWN.values())
    named = {ns: p for p, ns in GRAPH_PREFIXES.items()}
    taken = {**WELL_KNOWN, **GRAPH_PREFIXES}
    found = {}
    for ns, n in counts.most_common():
        if ns in known or n < 2 or ns.startswith(META_NS) or ns.startswith(SYSTEM_GRAPHS):
            continue
        p = named.get(ns) or _derive_prefix(ns, taken)
        taken[p] = ns
        found[p] = ns
    return found


# ── commands ─────────────────────────────────────────────────────────────────
def build_overview(endpoint):
    ov = {"endpoint": endpoint, "created": time.strftime("%Y-%m-%d %H:%M"), "notes": []}
    try:
        _, bs = select(endpoint, "SELECT ?g (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } } "
                                 "GROUP BY ?g ORDER BY DESC(?n) LIMIT 60", 60)
        ov["graphs"] = [[val(b, "g"), int(val(b, "n"))] for b in bs
                        if not val(b, "g").startswith(SYSTEM_GRAPHS)]
    except QueryError as e:
        ov["graphs"], _ = [], ov["notes"].append("named graphs unavailable: %s" % e)
    try:
        ov["triples"] = int(val(select(endpoint, "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }", 30)[1][0], "n"))
    except (QueryError, IndexError, TypeError, ValueError):
        ov["triples"] = None
    for key, q_full, q_sample in [
        ("classes",
         "SELECT ?x (COUNT(DISTINCT ?s) AS ?n) WHERE { ?s a ?x } GROUP BY ?x ORDER BY DESC(?n) LIMIT 500",
         "SELECT ?x (COUNT(*) AS ?n) WHERE { { SELECT ?s ?x WHERE { ?s a ?x } LIMIT 50000 } } "
         "GROUP BY ?x ORDER BY DESC(?n) LIMIT 500"),
        ("properties",
         "SELECT ?x (COUNT(*) AS ?n) WHERE { ?s ?x ?o } GROUP BY ?x ORDER BY DESC(?n) LIMIT 500",
         "SELECT ?x (COUNT(*) AS ?n) WHERE { { SELECT ?x WHERE { ?s ?x ?o } LIMIT 50000 } } "
         "GROUP BY ?x ORDER BY DESC(?n) LIMIT 500")]:
        try:
            bs = select(endpoint, q_full, 120)[1]
        except QueryError:
            bs = select(endpoint, q_sample, 120)[1]
            ov["notes"].append("%s counted on a 50k-triple sample (full count timed out)" % key)
        ov[key] = [[val(b, "x"), int(val(b, "n"))] for b in bs if val(b, "x")]
    ov["classes"] = [c for c in ov["classes"] if not c[0].startswith(META_NS)]
    ov["properties"] = [p for p in ov["properties"] if p[0] in KEEP_META_PROPS or not p[0].startswith(META_NS)]
    subjects = []
    try:
        subjects = [val(b, "s") for b in select(endpoint, "SELECT ?s WHERE { ?s a ?c } LIMIT 3000", 60)[1]]
    except QueryError:
        pass
    # Prefixes for the schema namespaces, plus the single most common instance namespace.
    inst = Counter(ns for ns in map(_namespace, [s for s in subjects if s and s.startswith("http")]) if ns)
    ov["prefixes"] = _discover_prefixes([c for c, _ in ov["classes"]] + [p for p, _ in ov["properties"]]
                                        + [ns + "x" for ns, _ in inst.most_common(1)] * 2)
    try:   # deprecated terms among the instantiated classes / used properties
        terms = [c for c, _ in ov["classes"][:300]] + [p for p, _ in ov["properties"][:300]]
        dep = set()
        for k in range(0, len(terms), 100):
            q = ("SELECT ?x WHERE { VALUES ?x { %s } ?x <http://www.w3.org/2002/07/owl#deprecated> ?d "
                 "FILTER(STR(?d) IN ('true','1')) }" % " ".join("<%s>" % t for t in terms[k:k + 100]))
            dep.update(val(b, "x") for b in select(endpoint, q, 30)[1])
        ov["deprecated"] = sorted(dep)
    except QueryError:
        ov["deprecated"] = []
    return ov


def warm_labels(kg):
    """Labels for every class and property in the overview (lets `class <label>` resolve)."""
    kg.fetch_labels([c for c, _ in kg.ov["classes"]] + [p for p, _ in kg.ov["properties"]])


def print_overview(kg, top):
    ov = kg.ov
    dep = set(ov.get("deprecated", []))
    kg.fetch_labels([c for c, _ in ov["classes"][:top]] + [p for p, _ in ov["properties"][:top]])
    print("ENDPOINT %s  (overview cached %s; `overview --refresh` rebuilds)" % (ov["endpoint"], ov["created"]))
    if ov.get("triples") is not None:
        print("triples: {:,}".format(ov["triples"]))
    if ov.get("graphs"):
        print("named graphs (%d; the default graph may be their union, so the same triple can "
              "appear more than once - use DISTINCT):" % len(ov["graphs"]))
        for g, n in ov["graphs"][:12]:
            print("  {:>9,}  {}".format(n, g))
    for note in ov.get("notes", []):
        print("note:", note)
    print("PREFIXES (auto-declared by `run`; declare them yourself in a final query):")
    extra = {p: ns for p, ns in kg.prefixes.items() if p not in WELL_KNOWN or p in ("obo",)}
    print("  " + "  ".join("%s: <%s>" % kv for kv in sorted(extra.items())))
    def obsolete(t):
        return t in dep or kg.labels.get(t, "").lower().startswith(("obsolete", "deprecated"))
    print("CLASSES by distinct instances (top %d of %d; ! = deprecated/obsolete):" % (
        min(top, len(ov["classes"])), len(ov["classes"])))
    for c, n in ov["classes"][:top]:
        print("  {:>7,}  {}{}".format(n, kg.term(c), "  !" if obsolete(c) else ""))
    print("PROPERTIES by triples (top %d of %d):" % (min(top, len(ov["properties"])), len(ov["properties"])))
    for p, n in ov["properties"][:top]:
        print("  {:>7,}  {}{}".format(n, kg.term(p), "  !" if obsolete(p) else ""))
    print("NEXT: `search <words>` for the question's concepts and names; `class <CLASS>` for how "
          "instances are described; `paths <A> <B>` for how two things connect.")


def cmd_connect(args):
    st = _load("state.json", {})
    st["endpoint"] = args.url
    _save("state.json", st)
    cmd_overview(argparse.Namespace(endpoint=args.url, refresh=args.refresh, top=args.top))


def cmd_overview(args):
    kg = KG(args.endpoint)
    if kg.ov is None or args.refresh:
        print("building schema overview (one-off, cached) ...", flush=True)
        _save(_key(kg.ep) + ".json", build_overview(kg.ep))
        kg = KG(kg.ep)
        warm_labels(kg)
    print_overview(kg, args.top)


def _sparql_str(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"')


def cmd_search(args):
    kg = KG(args.endpoint)
    lp = " ".join("<%s>" % p for p in LABEL_PROPS)
    for text in args.text:
        q = ("SELECT DISTINCT ?x ?l WHERE { VALUES ?lp { %s } ?x ?lp ?l . "
             "FILTER(isLiteral(?l) && CONTAINS(LCASE(STR(?l)), %s)) } LIMIT %d"
             % (lp, _sparql_str(text.lower()), args.limit * 8))
        try:
            bs = select(kg.ep, q, 90)[1]
        except QueryError as e:
            print('"%s": search failed (%s). On a very large store, search a more specific phrase.' % (text, e))
            continue
        label = {}
        for b in bs:
            x, lab = val(b, "x"), val(b, "l")
            if x and (x not in label or len(lab) < len(label[x])):
                label[x] = lab
        if not label:
            print('"%s": no labels contain this text - try a synonym, a shorter word, or another spelling.\n' % text)
            continue
        xs = list(label)
        vals = " ".join("<%s>" % x for x in xs if not x.startswith("_:"))
        n_inst, n_use, types, inc = {}, {}, defaultdict(set), {}
        # Keep only counts above zero. With a single IRI in VALUES, Virtuoso answers these grouped
        # counts with one row of count 0 instead of no row, and a row used to mean "has instances"
        # (or "is used as a property"): an entity that was the only match for a text was listed as
        # a class with 0 instances.
        try:
            for b in select(kg.ep, "SELECT ?x (COUNT(DISTINCT ?s) AS ?n) WHERE { VALUES ?x { %s } ?s a ?x } GROUP BY ?x" % vals, 60)[1]:
                if _count(b) > 0:
                    n_inst[val(b, "x")] = _count(b)
            for b in select(kg.ep, "SELECT ?x (COUNT(*) AS ?n) WHERE { VALUES ?x { %s } ?s ?x ?o } GROUP BY ?x" % vals, 60)[1]:
                if _count(b) > 0:
                    n_use[val(b, "x")] = _count(b)
            for b in select(kg.ep, "SELECT DISTINCT ?x ?t WHERE { VALUES ?x { %s } ?x a ?t }" % vals, 60)[1]:
                types[val(b, "x")].add(val(b, "t"))
            for b in select(kg.ep, "SELECT ?x (COUNT(DISTINCT ?y) AS ?n) (SAMPLE(CONCAT(STR(?p), ' ', STR(?y))) AS ?e) "
                                   "WHERE { VALUES ?x { %s } ?y ?p ?x FILTER(?p != <%s>) } GROUP BY ?x" % (vals, RDF_TYPE), 60)[1]:
                if _count(b) > 0 and val(b, "e"):
                    inc[val(b, "x")] = (_count(b), val(b, "e"))
        except QueryError as e:
            print("(classification partly failed: %s)" % e)
        dep = set((kg.ov or {}).get("deprecated", []))
        classes, props, ents = [], [], []
        for x in xs:
            ts = types.get(x, set())
            exact = label[x].lower() == text.lower()
            is_class = x in n_inst or ts & {"http://www.w3.org/2002/07/owl#Class", "http://www.w3.org/2000/01/rdf-schema#Class"}
            is_prop = x in n_use or any(t.endswith(("ObjectProperty", "DatatypeProperty", "AnnotationProperty"))
                                        or t.endswith("22-rdf-syntax-ns#Property") for t in ts)
            if is_class:
                classes.append((not exact, -n_inst.get(x, 0), x))
            elif is_prop:
                props.append((not exact, -n_use.get(x, 0), x))
            else:
                ents.append((not exact, -inc.get(x, (0, ""))[0], x))
        kg.fetch_labels([x for _, _, x in classes + props] +
                        [kg.specific_type(types[x]) for _, _, x in ents if kg.specific_type(types[x])] +
                        [inc[x][1].split(" ", 1)[0] for _, _, x in ents if x in inc])
        print('"%s": %d matching labels' % (text, len(xs)))

        def flag(x, label_text):
            return "  !obsolete" if x in dep or label_text.lower().startswith(("obsolete", "deprecated")) else ""
        if classes:
            print("  CLASSES (distinct instances)")
            for _, _, x in sorted(classes)[:args.limit]:
                print('    %6d  %s "%s"%s' % (n_inst.get(x, 0), kg.short(x), label[x][:70], flag(x, label[x])))
        if props:
            print("  PROPERTIES (triples)")
            for _, _, x in sorted(props)[:args.limit]:
                print('    %6d  %s "%s"%s' % (n_use.get(x, 0), kg.short(x), label[x][:70], flag(x, label[x])))
        if ents:
            print("  ENTITIES (type; incoming links)")
            for _, _, x in sorted(ents)[:args.limit]:
                t = kg.specific_type(types.get(x, set()))
                line = '    %s "%s"' % (kg.short(x), label[x][:70])
                if t:
                    line += "  a %s" % kg.term(t)
                if x in inc:
                    n, e = inc[x]
                    p, y = (e.split(" ", 1) + [""])[:2]
                    line += "  <- %s %s%s" % (kg.short(p), kg.short(y), " (+%d more)" % (n - 1) if n > 1 else "")
                print(line)
            if len(ents) > args.limit:
                print("    ... %d more entities (raise --limit or search a longer phrase)" % (len(ents) - args.limit))
        print()


def _sample(var, cls, n):
    return "{ SELECT DISTINCT ?%s WHERE { ?%s a <%s> } LIMIT %d }" % (var, var, cls, n)


def _lit(b, v):
    x = b.get(v) or {}
    s = x.get("value", "")
    s = '"%s"' % (s[:50] + ("..." if len(s) > 50 else ""))
    if x.get("xml:lang"):
        s += "@" + x["xml:lang"]
    elif x.get("datatype") and not x["datatype"].endswith("#string"):
        s += "^^" + x["datatype"].rsplit("#", 1)[-1]
    return s


def cmd_class(args):
    kg = KG(args.endpoint)
    C = kg.resolve_class(args.cls)
    cache_name = _key(kg.ep) + "_profiles.json"
    profiles = _load(cache_name, {})
    ck = "%s|%d" % (C, args.sample)
    if ck in profiles and not args.refresh:
        print(profiles[ck])
        return
    n = int(val(select(kg.ep, "SELECT (COUNT(DISTINCT ?s) AS ?n) WHERE { ?s a <%s> }" % C)[1][0], "n"))
    if n == 0:
        sys.exit("%s has no instances. Use `search` to find the class the data actually uses." % kg.term(C))
    S = _sample("s", C, args.sample)
    out = defaultdict(lambda: {"subj": set(), "lit": 0, "ex": None, "otype": defaultdict(set), "pairs": set()})
    _, bs = select(kg.ep, "SELECT DISTINCT ?s ?p ?o WHERE { %s ?s ?p ?o FILTER(?p != <%s>) } LIMIT 40000"
                   % (S, RDF_TYPE), 120)
    objs = set()
    notes = []                           # sections that failed: shown, and the profile is not cached
    for b in bs:
        s, p, o = val(b, "s"), val(b, "p"), b["o"]
        d = out[p]
        d["subj"].add(s)
        d["pairs"].add((s, o["value"]))
        if o["type"] == "uri":
            objs.add(o["value"])
            d["otype"]["?"].add(s)       # provisional; re-keyed by object type below
            d.setdefault("objs", []).append((s, o["value"]))
        else:
            d["lit"] += 1
            d["ex"] = d["ex"] or _lit(b, "o")
    otypes = defaultdict(set)
    if objs:
        _, tb = select(kg.ep, "SELECT DISTINCT ?o ?t WHERE { %s ?s ?p ?o . ?o a ?t FILTER(isIRI(?o)) } LIMIT 40000"
                       % S, 120)
        for b in tb:
            otypes[val(b, "o")].add(val(b, "t"))
    mst = {o: kg.specific_type(ts) for o, ts in otypes.items()}
    for d in out.values():
        d["otype"] = defaultdict(set)
        for s, o in d.pop("objs", []):
            d["otype"][mst.get(o) or "(untyped IRI)"].add(s)
    two = defaultdict(lambda: {"subj": set(), "ex": None})
    try:
        _, vb = select(kg.ep, "SELECT DISTINCT ?s ?p ?o ?q ?v WHERE { %s ?s ?p ?o FILTER(isIRI(?o) && ?p != <%s>) "
                              "?o ?q ?v FILTER(isLiteral(?v)) } LIMIT 40000" % (S, RDF_TYPE), 120)
        for b in vb:
            k = (val(b, "p"), mst.get(val(b, "o")) or "(untyped IRI)", val(b, "q"))
            two[k]["subj"].add(val(b, "s"))
            two[k]["ex"] = two[k]["ex"] or _lit(b, "v")
    except QueryError as e:
        notes.append("(two-hop values skipped: %s)" % e)
    inc = defaultdict(set)
    try:
        _, ib = select(kg.ep, "SELECT DISTINCT ?x ?p ?s WHERE { %s ?x ?p ?s } LIMIT 40000" % S, 120)
        xs = {val(b, "x") for b in ib}
        xt = defaultdict(set)
        if xs:
            _, tb = select(kg.ep, "SELECT DISTINCT ?x ?t WHERE { %s ?x ?p ?s . ?x a ?t } LIMIT 40000" % S, 120)
            for b in tb:
                xt[val(b, "x")].add(val(b, "t"))
        for b in ib:
            inc[(kg.specific_type(xt.get(val(b, "x"), set())) or "(untyped)", val(b, "p"))].add(val(b, "s"))
    except QueryError as e:
        notes.append("(incoming links skipped: %s)" % e)
    kg.fetch_labels([C] + list(out) + [t for d in out.values() for t in d["otype"]] +
                    [q for _, _, q in two] + [t for t, _ in inc] + [p for _, p in inc])
    m = min(n, args.sample)
    lines = ["CLASS %s: %d instances%s" % (kg.term(C), n, "" if n <= args.sample else " (profiled a sample of %d)" % m),
             "OUT  predicate -> object  [instances having it, of %d]  e.g.   ('a = b' = same links twice, "
             "e.g. a property and its inverse or super-property)" % m]
    # Predicates with exactly the same (instance, value) links - typically a property and its
    # inferred super-property - are printed once, as aliases.
    groups = defaultdict(list)
    for p, d in out.items():
        groups[frozenset(d["pairs"])].append(p)
    for sig, ps in sorted(groups.items(), key=lambda kv: -len(out[kv[1][0]]["subj"]))[:args.top]:
        p = min(ps, key=lambda x: (-sum(1 for (pp, _, _) in two if pp == x), x))
        d = out[p]
        name = " = ".join([kg.term(p)] + [kg.term(x) for x in sorted(ps) if x != p])
        if d["lit"]:
            lines.append("  %s -> literal  [%d]  e.g. %s" % (name, len(d["subj"]), d["ex"]))
        for t, subj in sorted(d["otype"].items(), key=lambda kv: -len(kv[1]))[:4]:
            lines.append("  %s -> %s  [%d]" % (name, kg.term(t) if t.startswith("http") else t, len(subj)))
            vgroups = defaultdict(list)
            for (pp, tt, q), v in two.items():
                if pp == p and tt == t:
                    vgroups[(frozenset(v["subj"]), v["ex"])].append(q)
            for (subj2, ex), qs in sorted(vgroups.items(), key=lambda kv: -len(kv[0][0]))[:4]:
                lines.append("      then %s -> literal  [%d]  e.g. %s"
                             % (" = ".join(kg.term(q) for q in sorted(qs)), len(subj2), ex))
    if inc:
        lines.append("IN   subject type -> predicate -> this  [instances reached]")
        igroups = defaultdict(list)
        for (t, p), subj in inc.items():
            igroups[(t, frozenset(subj))].append(p)
        for (t, subj), ps in sorted(igroups.items(), key=lambda kv: -len(kv[0][1]))[:args.top_in]:
            lines.append("  %s -> %s  [%d]" % (kg.term(t) if t.startswith("http") else t,
                                               " = ".join(kg.term(p) for p in sorted(ps)), len(subj)))
    text = "\n".join(lines + notes)
    if not notes:                        # never cache a profile with a failed section
        _merge_save(cache_name, {ck: text})
    print(text)


def _anchor(kg, text):
    """(IRI, 'class' | 'entity') for a class or entity named by IRI, prefixed name or label."""
    iri = kg.expand(text) or kg.resolve_class(text)
    is_class = select(kg.ep, "SELECT ?s WHERE { ?s a <%s> } LIMIT 1" % iri, 30)[1]
    return iri, ("class" if is_class else "entity")


def _bind(var, iri, kind, sample):
    """Group pattern binding ?var to a sample of the class's instances, or to the entity."""
    return _sample(var, iri, sample) if kind == "class" else "VALUES ?%s { <%s> }" % (var, iri)


# Classes whose sampled-instance subquery the store planned too slowly in a path search: their
# later path searches give the sample as a VALUES list from the start (same instances).
_VALUES_FIRST = set()


def cmd_paths(args):
    kg = KG(args.endpoint)
    A, ak = _anchor(kg, args.a)
    B, bk = _anchor(kg, args.b)
    SA, SA3 = _bind("a", A, ak, 200), _bind("a", A, ak, 40)
    SB = "?b a <%s> ." % B if bk == "class" else "VALUES ?b { <%s> }" % B
    kg.fetch_labels([A, B])
    print("PATHS from %s (%s) to %s (%s); [n] = distinct starting instances%s"
          % (kg.term(A), ak, kg.term(B), bk,
             ", from a sample of 200 (40 for 3 hops)" if ak == "class" else ""))
    vals = {}

    def run(q, timeout):
        """select(); on a timeout of a class anchor, the same sample as a VALUES list (the
        instances the same LIMIT queries return), which the store plans from; so on for the
        rest of this call and for later path searches from this class. On a large graph
        (dblp: 7M publications) the subquery form can time out where the VALUES form does not."""
        if ak == "class" and (vals or (kg.ep, A) in _VALUES_FIRST):
            if not vals:
                for sub, n in ((SA, 200), (SA3, 40)):
                    bs = select(kg.ep, "SELECT DISTINCT ?a WHERE { ?a a <%s> } LIMIT %d" % (A, n), 60)[1]
                    vals[sub] = "VALUES ?a { %s }" % " ".join("<%s>" % val(b, "a") for b in bs
                                                             if b["a"]["type"] == "uri")
            for sub, v in vals.items():
                q = q.replace(sub, v)
            return select(kg.ep, q, timeout)
        try:
            return select(kg.ep, q, timeout)
        except QueryError as e:
            if ak != "class" or "timeout" not in str(e):
                raise
            _VALUES_FIRST.add((kg.ep, A))
            return run(q, timeout)

    hop1 = []
    for pat in ("?a ?p1 ?b .", "?b ?p1 ?a ."):
        q = ("SELECT ?p1 (COUNT(DISTINCT ?a) AS ?n) WHERE { %s %s %s FILTER(?p1 != <%s>) } GROUP BY ?p1 "
             "ORDER BY DESC(?n) LIMIT 20" % (SA, pat, SB, RDF_TYPE))
        try:
            for b in run(q, 60)[1]:
                if _count(b) <= 0 or not val(b, "p1"):     # an empty group row is no path
                    continue
                hop1.append((_count(b), pat.replace("?p1", "<%s>" % val(b, "p1")), [val(b, "p1")]))
        except QueryError as e:
            print("  (1-hop pattern %r skipped: %s)" % (pat, str(e)[:120]))
    pats2 = ["?a ?p1 ?x . ?x ?p2 ?b .", "?a ?p1 ?x . ?b ?p2 ?x .", "?x ?p1 ?a . ?x ?p2 ?b .", "?x ?p1 ?a . ?b ?p2 ?x ."]
    pats3 = ["?a ?p1 ?x . ?x ?p2 ?y . ?y ?p3 ?b .", "?a ?p1 ?x . ?x ?p2 ?y . ?b ?p3 ?y .",
             "?a ?p1 ?x . ?y ?p2 ?x . ?y ?p3 ?b .", "?x ?p1 ?a . ?x ?p2 ?y . ?y ?p3 ?b .",
             "?a ?p1 ?x . ?y ?p2 ?x . ?b ?p3 ?y .", "?x ?p1 ?a . ?x ?p2 ?y . ?b ?p3 ?y .",
             "?x ?p1 ?a . ?y ?p2 ?x . ?y ?p3 ?b .", "?x ?p1 ?a . ?y ?p2 ?x . ?b ?p3 ?y ."]
    found = {1: hop1, 2: [], 3: []}
    for hops, pats in ((2, pats2), (3, pats3 if args.hops >= 3 else [])):
        ps = ["?p%d" % i for i in range(1, hops + 1)]
        nodes = ["?x", "?y"][:hops - 1]
        for pat in pats:
            filt = " && ".join(["%s != <%s>" % (p, RDF_TYPE) for p in ps] +
                               ["%s != ?a && %s != ?b" % (n, n) for n in nodes] +
                               (["?x != ?y"] if hops == 3 else []))
            q = ("SELECT %s (COUNT(DISTINCT ?a) AS ?n) (SAMPLE(%s) AS ?ex) WHERE { %s %s %s FILTER(%s) } "
                 "GROUP BY %s ORDER BY DESC(?n) LIMIT 12" % (" ".join(ps), nodes[0], SA if hops == 2 else SA3,
                                                             pat, SB, filt, " ".join(ps)))
            try:
                for b in run(q, 90)[1]:
                    if _count(b) <= 0 or not all(val(b, p[1:]) for p in ps):   # an empty group row
                        continue
                    concrete = pat
                    for p in ps:
                        concrete = concrete.replace(p + " ", "<%s> " % val(b, p[1:]))
                    found[hops].append((_count(b), concrete, [val(b, p[1:]) for p in ps], val(b, "ex")))
            except QueryError as e:
                print("  (%d-hop pattern %r skipped: %s)" % (hops, pat, str(e)[:120]))
    ex_types = defaultdict(set)
    exs = [f[3] for h in (2, 3) for f in found[h] if f[3]]
    if exs:
        q = "SELECT ?x ?t WHERE { VALUES ?x { %s } ?x a ?t }" % " ".join("<%s>" % x for x in set(exs) if x.startswith("http"))
        try:
            for b in select(kg.ep, q, 60)[1]:
                ex_types[val(b, "x")].add(val(b, "t"))
        except QueryError:
            pass
    preds = [p for h in found for f in found[h] for p in f[2]]
    kg.fetch_labels(preds + [kg.specific_type(ts) for ts in ex_types.values() if kg.specific_type(ts)])
    any_found = False
    for hops in (1, 2, 3):
        rows_ = sorted(found[hops], key=lambda f: -f[0])
        if not rows_:
            continue
        any_found = True
        print(" %d hop%s:" % (hops, "" if hops == 1 else "s"))
        for f in rows_[:args.top]:
            text = f[1]
            for p in set(f[2]):
                text = text.replace("<%s>" % p, kg.short(p))
            names = ", ".join(kg.labels.get(p) or kg.short(p) for p in f[2])
            node = ""
            if hops > 1 and f[3]:
                t = kg.specific_type(ex_types.get(f[3], set()))
                node = "; ?x e.g. a %s" % kg.term(t) if t else ""
            print("  [%d] %s   # %s%s" % (f[0], text, names, node))
    if not any_found:
        print("  no connection within %d hops%s" % (args.hops, "" if args.hops >= 3 else " - try --hops 3"))


def cmd_describe(args):
    kg = KG(args.endpoint)
    iri = kg.expand(args.iri) or args.iri
    _, outb = select(kg.ep, "SELECT DISTINCT ?p ?o WHERE { <%s> ?p ?o } LIMIT %d" % (iri, args.limit), 60)
    _, inb = select(kg.ep, "SELECT DISTINCT ?s ?p WHERE { ?s ?p <%s> } LIMIT %d" % (iri, args.limit), 60)
    kg.fetch_labels([iri] + [val(b, "p") for b in outb + inb] + [val(b, "o") for b in outb if b["o"]["type"] == "uri"]
                    + [val(b, "s") for b in inb])
    print("ENTITY %s" % kg.term(iri))
    for b in sorted(outb, key=lambda b: (val(b, "p") != RDF_TYPE, val(b, "p"))):
        o = kg.term(val(b, "o")) if b["o"]["type"] == "uri" else _lit(b, "o")
        print("  %s -> %s" % (kg.term(val(b, "p")), o))
    if inb:
        print("INCOMING")
        for b in inb:
            print("  %s -> %s -> this" % (kg.term(val(b, "s")), kg.term(val(b, "p"))))
    if len(outb) >= args.limit or len(inb) >= args.limit:
        print("(truncated at --limit %d)" % args.limit)


_PFX_DECL = re.compile(r"(?i)\bPREFIX\s+([A-Za-z][\w-]*)?\s*:")
# '/' may precede a prefixed name in a sequence path (a/obo:X); IRIs are blanked out before matching.
_PFX_USE = re.compile(r"(?<![\w:#?<\"'-])([A-Za-z][\w-]*)?:(?=[A-Za-z0-9_])")


def inject_prefixes(q, prefixes):
    body = re.sub(r"<[^<>\s]*>", "<>", q)
    body = re.sub(r"\"[^\"\n]*\"|'[^'\n]*'", '""', body)
    body = re.sub(r"#[^\n]*", "", body)
    declared = set(m or "" for m in _PFX_DECL.findall(q))
    used = set(m or "" for m in _PFX_USE.findall(body))
    missing = sorted(p for p in used - declared if p in prefixes)
    head = "".join("PREFIX %s: <%s>\n" % (p, prefixes[p]) for p in missing)
    return head + q, missing


def cmd_run(args):
    kg = KG(args.endpoint)
    if args.query:
        q = args.query
    elif args.file in (None, "-"):
        q = sys.stdin.read()
    else:
        with open(args.file, encoding="utf-8") as f:
            q = f.read()
    full, injected = inject_prefixes(q, kg.prefixes)
    t0 = time.time()
    try:
        data = sparql(kg.ep, full, args.timeout)
    except QueryError as e:
        print("ERROR: %s" % e)
        print("hint: check undeclared prefixes, braces and dots; on a timeout, constrain the pattern "
              "(VALUES, a FILTER on a label) before widening it again.")
        return 1
    dt = time.time() - t0
    if injected:
        print("(auto-declared %s - a final query must declare them; `run --final` prints it in full)"
              % ", ".join(p + ":" for p in injected))
    if "boolean" in data:
        print("ASK -> %s  (%.1fs)" % (data["boolean"], dt))
        return 0
    vars_ = data["head"]["vars"]
    bs = data["results"]["bindings"]
    keys = [tuple(val(b, v) for v in vars_) for b in bs]
    print("%d rows x %d columns  (%.1fs)" % (len(bs), len(vars_), dt))
    warn = []
    if not bs:
        warn.append("EMPTY. Usual causes: a class or property the data does not use (`search`, `class`), a wrong "
                    "edge direction (`paths`), a label FILTER that does not match the stored text (`search` "
                    "the name), or a required triple that only some instances have (make it OPTIONAL).")
    else:
        distinct = {v: len({val(b, v) for b in bs if v in b}) for v in vars_}
        unbound = {v: sum(1 for b in bs if v not in b) for v in vars_}
        if len(vars_) > 1 or len(bs) > 1:
            print("distinct per column: " + ", ".join(
                "?%s %d%s" % (v, distinct[v], " (%d unbound)" % unbound[v] if unbound[v] else "") for v in vars_))
        dup = len(keys) - len(set(keys))
        if dup:
            warn.append("%d duplicate rows - add DISTINCT (the store can hold one triple in several graphs)." % dup)
        m = re.search(r"(?i)\bLIMIT\s+(\d+)", q)
        if m and len(bs) == int(m.group(1)):
            warn.append("LIMIT %s reached - the answer may be cut off; drop LIMIT for 'all/list' questions." % m.group(1))
        elif not m and len(bs) in (1000, 5000, 10000, 50000, 100000):
            warn.append("row count equals a common server cap - results are probably truncated.")
        if len(vars_) > 1 and len(bs) > 20 and len(bs) > 2 * max(distinct.values()):
            warn.append("rows far exceed the distinct values of every column - probably a cross-product of "
                        "independent OPTIONALs or multi-valued paths; tie each OPTIONAL to its own node type, "
                        "or split the query. (Fine if the relation really is many-to-many.)")
        for v in vars_:
            if unbound[v] == len(bs):
                warn.append("?%s is never bound - its OPTIONAL never matches." % v)
    if re.search(r"(?i)COUNT\s*\(\s*(?!DISTINCT)", q):
        warn.append("COUNT without DISTINCT counts duplicate bindings, too.")
    for w in warn:
        print("WARNING: " + w)
    if bs:
        print(" | ".join("?" + v for v in vars_))
        for b in bs[:args.max_rows]:
            print(" | ".join(("-" if v not in b else kg.short(val(b, v)) if b[v]["type"] == "uri" else _lit(b, v))
                             for v in vars_))
        if len(bs) > args.max_rows:
            print("... %d more rows (--max-rows to show more)" % (len(bs) - args.max_rows))
    if args.final:
        print("\nFINAL QUERY (self-contained):\n" + full.strip())
    return 0


def main():
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure:                 # Windows consoles default to a legacy code page
        reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-e", "--endpoint", default=os.environ.get("KGQ_ENDPOINT"),
                    help="SPARQL endpoint (default: the last `connect`ed one)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("connect", help="remember an endpoint and print its overview")
    p.add_argument("url")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--top", type=int, default=50)
    p = sub.add_parser("overview", help="schema overview (cached)")
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--top", type=int, default=50)
    p = sub.add_parser("search", help="classes, properties and entities by label text")
    p.add_argument("text", nargs="+", help="one search per argument; quote multi-word names")
    p.add_argument("--limit", type=int, default=12)
    p = sub.add_parser("class", help="profile a class: outgoing, two-hop literal and incoming links")
    p.add_argument("cls")
    p.add_argument("--sample", type=int, default=300)
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--top-in", type=int, default=12)
    p.add_argument("--refresh", action="store_true")
    p = sub.add_parser("paths", help="how instances of A connect to B")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--hops", type=int, default=2, choices=[2, 3])
    p.add_argument("--top", type=int, default=8)
    p = sub.add_parser("describe", help="triples around one entity")
    p.add_argument("iri")
    p.add_argument("--limit", type=int, default=80)
    p = sub.add_parser("run", help="execute a query with diagnostics")
    p.add_argument("file", nargs="?", help="query file, or - for stdin")
    p.add_argument("-q", "--query", help="the query text itself")
    p.add_argument("--max-rows", type=int, default=15)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--final", action="store_true", help="also print the query with its prefixes declared")
    args = ap.parse_args()
    if args.cmd != "connect" and not args.endpoint:
        args.endpoint = _load("state.json", {}).get("endpoint")
        if not args.endpoint:
            sys.exit("no endpoint yet: run `kgq.py connect <URL>` first (or pass -e URL)")
        if KG(args.endpoint).ov is None and args.cmd != "overview":
            cmd_overview(argparse.Namespace(endpoint=args.endpoint, refresh=False, top=50))
            print()
    try:
        return {"connect": cmd_connect, "overview": cmd_overview, "search": cmd_search,
                "class": cmd_class, "paths": cmd_paths, "describe": cmd_describe,
                "run": cmd_run}[args.cmd](args) or 0
    except QueryError as e:
        print("ERROR: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
