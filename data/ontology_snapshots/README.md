# Ontology graphs served with MatWerk KG releases

`matwerk-kg-v2.2.1_ontologies.ttl` is the union of the ontology graphs that the live MatWerk KG
store served next to the v2.2.1 data on 2026-10-22, dumped with `scripts/fetch_ontology_graphs.py`
(paged SELECT; 7,768 distinct triples):

- `https://nfdi.fiz-karlsruhe.de/matwerk/mwo/3.0.2` (5,992 triples)
- `https://nfdi.fiz-karlsruhe.de/ontology/nfdicore-extension/3.0.5` (3,964)
- `https://nfdi.fiz-karlsruhe.de/matwerk/bfo-2020-without-some-all-times` (716)

The Zenodo release dumps contain only the data graphs. This file completes a pinned local
snapshot (`scripts/kg_snapshot.py fetch` copies it in as graph `.../matwerk/ontologies`) and
lets `scripts/rebuild_indexes.sh` build the term index without the live endpoint.
