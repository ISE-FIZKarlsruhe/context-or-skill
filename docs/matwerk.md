---
title: The MatWerk KG
---

<p class="kicker">Use case</p>

# The MatWerk Knowledge Graph

<p class="lead">The MatWerk Knowledge Graph (MatWerk KG) is the research data management index of
<a href="https://nfdi-matwerk.de">NFDI-MatWerk</a>, the materials science and engineering consortium of Germany's
National Research Data Infrastructure (NFDI). It links the consortium's people, organisations, projects,
publications, datasets, software, instruments and large-scale facilities, and points back to the repositories that
hold the data.</p>

## Where to find it

| access point | address | what it offers |
|---|---|---|
| Home page | [nfdi.fiz-karlsruhe.de/matwerk](https://nfdi.fiz-karlsruhe.de/matwerk/) | the KG's documentation: how data is added, the RDF dumps, the pipeline that builds each release, sample queries, patterns and SHACL shapes |
| Browser | [nfdi.fiz-karlsruhe.de/matwerk/spo](https://nfdi.fiz-karlsruhe.de/matwerk/spo) | browsing the graph's triples (SHMARQL), with a SPARQL query editor at [/matwerk/query](https://nfdi.fiz-karlsruhe.de/matwerk/query) |
| SPARQL endpoint | `https://nfdi.fiz-karlsruhe.de/matwerk/sparql` | the live graph for SPARQL 1.1 queries (Virtuoso) |
| Published SPARQL queries | [nfdi.fiz-karlsruhe.de/matwerk/general_queries](https://nfdi.fiz-karlsruhe.de/matwerk/general_queries/) | the maintainers' 22 worked example queries |
| Ontology design patterns | [nfdi.fiz-karlsruhe.de/matwerk/patterns](https://nfdi.fiz-karlsruhe.de/matwerk/patterns/) | the maintainers' 25 pattern pages, each shown on a curated record |
| Dashboard | [MatWerk KG dashboard](https://superset.ise.fiz-karlsruhe.de/superset/dashboard/matwerk-kg-dashboard/) | aggregated charts (Apache Superset) |
| Release v2.2.1 | [doi:10.5281/zenodo.23531121](https://doi.org/10.5281/zenodo.23531121) | the RDF dumps this study evaluates on, under the MIT licence (as on its Zenodo record) |
| Ontologies | [MatWerk Ontology (MWO)](https://github.com/ISE-FIZKarlsruhe/mwo), [NFDIcore](https://github.com/ISE-FIZKarlsruhe/nfdicore) | the vocabulary: MWO → NFDIcore → BFO |

Query builders such as [SPARKLIS](https://www.irisa.fr/LIS/ferre/sparklis/), which guides query construction in
controlled natural language, work against the public endpoint as well.

## What release v2.2.1 holds

Release v2.2.1 holds 209,998 triples in five named graphs: three with the content curated from the consortium's
spreadsheets, and two harvested from its Zenodo community and from the SPARQL endpoints registered in the graph.
Releases are built by an automated pipeline, validated with OWL reasoning and SHACL, and archived on Zenodo. The
evaluation runs on a pinned local copy of this release, served by the same engine (Virtuoso 7.2) with the same
limits as the live store, plus the three ontology graphs the live endpoint serves (217,766 triples in all).

--8<-- "docs/assets/fig/graph.html"

## Why it is hard for a language model

The graph is modelled on the Basic Formal Ontology (BFO) through NFDIcore and the MatWerk Ontology. Names,
identifiers and contact details are not literals on the entity but nodes of their own: an e-mail address is an
instance of *email address* (`obo:IAO_0000429`) that the person is linked to by *denoted by*
(`obo:IAO_0000235`). An LLM writes the vocabulary it expects instead. This is Qwen3.5 27B's query without
context (configuration S0), as recorded; the namespace it declares for `mwo:` is not the MatWerk Ontology's
(`http://purls.helmholtz-metadaten.de/mwo/`), and `mwo:hasEmail` exists under neither:

```sparql
PREFIX mwo: <http://matwerk.org/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>

SELECT ?email WHERE {
  ?person rdfs:label ?name .
  FILTER(CONTAINS(LCASE(STR(?name)), "stephan wulfinghoff"))
  ?person mwo:hasEmail ?emailNode .
  ?emailNode rdfs:label ?email .
}
```

The gold query of the benchmark question *What is the email address of Stephan Wulfinghoff?* walks two edges
from the person to the value:

```sparql
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX obo:  <http://purl.obolibrary.org/obo/>
PREFIX nfdi: <https://nfdi.fiz-karlsruhe.de/ontology/>

SELECT DISTINCT ?email WHERE {
  ?person a nfdi:NFDI_0000004 ;              # person
          rdfs:label ?personLabel .
  FILTER(STR(?personLabel) = "Prof. Dr.-Ing. Stephan Wulfinghoff")
  ?person obo:IAO_0000235 ?emailNode .        # denoted by
  ?emailNode a obo:IAO_0000429 ;              # email address
             rdfs:label ?email .
}
```

Other answers lie further out. The contact person of a data portal is five edges away from the portal's title:
title node ← portal → contacting process → contact point → written name → value. This is the gold query of
*Who is the contact person for the Atomistica data portal?*:

```sparql
PREFIX obo:  <http://purl.obolibrary.org/obo/>
PREFIX nfdi: <https://nfdi.fiz-karlsruhe.de/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT (STR(?contact_) AS ?contact) WHERE {
  ?p a nfdi:NFDI_0000123 ;                    # data portal
     obo:IAO_0000235 ?nn ;                    # denoted by: its title node
     obo:RO_0000056 ?cproc .                  # participates in: a contacting process
  ?nn a nfdi:NFDI_0001019 ; rdfs:label ?name .  # title
  FILTER(STR(?name) = "Atomistica")
  ?cproc a nfdi:NFDI_0000111 ;                # contacting process
         obo:RO_0000057 ?cp .                 # has participant
  ?cp a nfdi:NFDI_0001005 ;                   # contact point
      obo:IAO_0000235 ?cpn .                  # denoted by
  ?cpn a obo:IAO_0000590 ;                    # written name
       nfdi:NFDI_0001007 ?contact_ .          # has value
}
```

Both are faithful to the ontology, and neither is guessable. This is the gap that retrieved context and
exploration close (see [Method](method.md)).

## Try the endpoint

The endpoint answers SPARQL 1.1 over HTTP. Count the people the graph describes:

```bash
curl -s https://nfdi.fiz-karlsruhe.de/matwerk/sparql \
  -H "Accept: application/sparql-results+json" \
  --data-urlencode 'query=PREFIX nfdi: <https://nfdi.fiz-karlsruhe.de/ontology/>
SELECT (COUNT(DISTINCT ?p) AS ?people) WHERE { ?p a nfdi:NFDI_0000004 }'
```

!!! warning "Live graph and pinned release"
    The live store changes between releases, and its counts can differ from release v2.2.1. All results on this
    site are measured on the pinned release; [Reproduce](reproduce.md) shows how to serve it locally.
