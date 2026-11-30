# MatWerk KG v2.2.1 — data and endpoint issues found during the gold repair

Found on 2026-10-22 against `https://nfdi.fiz-karlsruhe.de/matwerk/sparql` while repairing the
NL→SPARQL benchmark (see [GOLD_REPAIR_v2.2.1.md](GOLD_REPAIR_v2.2.1.md)). Deduplicated from 93 raw
notes in `gold_repair_v2.2.1.json` (`kg_issues`). `kg:` = `https://nfdi.fiz-karlsruhe.de/matwerk/msekg/`.
None of these was worked around in the gold queries unless the question required it.

## 1. Text corruption and labels

1. **A global "eu" → "Europe" find-and-replace corrupted ~105 literals**, e.g. *DEuropetsches
   Elektronen-Synchrotron* (Deutsches), *ZEuropethen* (Zeuthen), *NFAA-Europerope Pilot*, *EuropeNIS*,
   *Europeorpean University …*, and the URL `https://www.ionbeamcenters.Europe/ion-beam-facilities/`.
   Other typos: *NFDI-MatWerk Advisoy Board*, *Project collabration* (56 literals).
2. **Malformed predicates** `<http://www.w3.org/2000/01/rdf-schema#label@en>` (112 triples, 56 subjects)
   and `…#label@de` (50 triples, 25 subjects) are used instead of language-tagged `rdfs:label` literals.
3. **Generated keys as labels on value nodes** that differ from their `has value`: all 22 collaboration
   title nodes (`title "…"`), 6 event titles, 3 dataset titles, HPC's and the MatWerk Ontology's name
   nodes, `written name "CompositionSpace"`, `written name of <portal>` for contact names.
4. **Entities without their own `rdfs:label`**: the 30 dataset-tab data collections (2 have no title node
   either), all services, all data portals, the FDOs' parent dataset kg:17451425229679. Zenodo records'
   `rdfs:label` is the record URL; one Zenodo node has two titles.
5. The class label of `nfdi:NFDI_0001095` ("sparql endpoint") is tagged `@de` although it is English.

## 2. Duplicates and placeholders

6. **Duplicate person** *Prof. Birgit Skrotzki*: kg:17451394578444 and kg:174513945784457 share ORCID
   0000-0003-0727-5499 and the e-mail node kg:17451391999334 (BAM's member count becomes 5 instead of 4);
   that ORCID node is labelled *orcid 45*.
7. **5 placeholder agents** *TACoSpokesperson 1–5* (kg:17463804524161 … kg:17463804524165) are inferred to
   be persons through their co-spokesperson roles (65 persons served vs 60), with no name, e-mail, ORCID
   or affiliation.
8. **Service-provider roles** (`NFDI_0000230`) are borne by placeholder agents *InstrumentServiceProviderAgent
   1–8*, not by the providing organisations.
9. **Duplicate organisations / services**: NIMS (kg:17461154901201 as consortium, kg:17463841074141 as
   organisation), EMPA (CH) / Empa (ETH), two services named *Coscine - Web UI*
   (kg:174582959914651, kg:174582959914652).
10. **Duplicate publications**: 9 duplicate-title groups among the curated publications (10 extra
    entities); 8 Zenodo records duplicate curated publications without `owl:sameAs`; 3 DOI nodes are
    shared by publications with different titles (kg:17451658846304, kg:174516779743863, kg:174516779743849).

## 3. Typing

11. **Single institutions typed as consortium** (`NFDI_0000006`): NIST, CEA, NIMS, UC Berkeley, UC Santa
    Barbara, Uni Bologna, Uni Linköping, Uni Maastricht, UCL, Safran Tech, ETH, EMPA, Empa.
12. **Non-institutions served as organisations / datasets**: 56 MatWerk structural nodes
    (`TA-*/IUC*/PP*_organization`, typed `MWO_0001022`) and 3 MWO ontology individuals are organisations;
    the 5 named-graph registry nodes are typed data collection, so they appear in every "all datasets" query.
13. **FDOs** are typed `NFDI_0001037` *digital object identifier* (shared with 171 DOI value nodes) instead
    of `mwo:MWO_0001219` *fair digital object* (0 instances).
14. The metadata tab is still typed with the deprecated `NFDI_0001054`, which has no replacement term.
15. 142 URL value nodes typed *software repository* / *repository-hosting data portal* are inferred data
    portals, inflating the class from 62 to 204.
16. Software: *Web-based* (kg:174516220949011) is typed operating system; near-duplicate values *python* vs
    *python3.9* and two GPL v3 licence variants; `docs/patterns/software/pattern.md` says records are
    `NFDI_0000121` (database software), but they use 13 different software subclasses.
17. Event participants include the *number of participants* qualities (`has input` is a sub-property of
    `has participant`), so untyped participant patterns return them.

## 4. Wrong links

18. **Name references resolved to the wrong node**: 3 services (e.g. one points to the publication
    *Metadata Extraction and Mapping Service*); service kg:174582959914624 (Typed PID Maker) is named
    *846 (Zeitraum 10.04.2024-24.04.2024)*; 2 events and 4 ontologies are named by document-title nodes;
    the OPTIMADE metadata entry (kg:17453296656312) by the standard; portal kg:174530701030812 by
    *Open Materials Database Software*; eLabFTW and CompositionSpace by written-name instead of title nodes.
19. **Wrong-typed link nodes**: *service of CompositionSpace* is typed software repository; *DOI of
    https://nfdi-matwerk.de/* is a DOI node holding a website; the *User Journey: Indentation* repository
    link resolves to a dataset's DOI node.
20. Services' documentation and source-code links are bare IRIs (no value node, type or `has url`), so the
    two cannot be told apart.
21. 12 publications have no author list, only `has part` links to ORCID identifier IRIs; the ORCID IRI
    https://orcid.org/0000-0002-2691-6995 carries the label *Ebrahim Norouzi* (from `dcterms:creator` in the
    mwo/3.0.2 and endpoints graphs), so untyped name lookups hit the identifier.
22. Zenodo files carry a leaked local harvester path as external identifier
    (`file:///data/runs/harvester_zenodo/...`).

## 5. Identifiers and URLs

23. Only 48 of the 133 publication "DOI" nodes hold doi.org URLs (72 publisher pages, 12 Zenodo pages,
    1 arXiv); malformed URLs `https://https://zenodo.org//…` (5 nodes, plus a record link) and
    `https://doi.org/https://zenodo.org/records/13823873` (atomRDF).
24. RWTH Aachen University (kg:174513943908634) has no direct members and no ROR of its own; its ROR
    04xfq0f34 sits on two sub-institutes, and 6 ROR values are each shared by two organisations.

## 6. Missing data

25. Harald Sack has a fiz-karlsruhe.de e-mail but is recorded only as a member of KIT (possibly a missing
    FIZ affiliation).
26. Facilities: HPC (kg:17453262240812) has no provider organisation; 3 facilities have no acronym
    (Irradiation facilities, Ion Beam facilities, SPHERES); no facility has a provider e-mail.
27. Instruments: the Powder X-ray diffractometer (kg:17453262143193) has no manufacturer; 7 of 11 have no
    contact; Procon CT-alpha and Procon XRM-II share one contact-name node.
28. Coverage gaps: only 14 of 148 events have a URL and description; institution lists exist for 7 of 280
    publications; 8 ontologies have no repository link; 2 of 23 portal contact points have a name; no
    researcher is linked to a participant project, task area or IUC (only to *the matwerk project*);
    only 9 of 26 SPARQL-endpoint datasets carry VoID class partitions.
29. Author and creator lists are free-text literals (e.g. *(a) Birgit Skrotzki; (a) Sina Schriever*), not
    links to person entities.

## 7. Endpoint behaviour

30. **Form-encoded POST is mishandled**: without a charset it errors (*Bad character '%'*), with a charset
    it silently runs a default `?s ?p ?o` query. GET and raw `application/sparql-query` POST work.
31. **Refused queries are reported as HTTP 200** with an `{"error": ...}` JSON body, e.g. the cost estimator
    (*estimated execution time 7830 (sec) exceeds the limit of 400 (sec)* for a 5-OPTIONAL query whose
    real result is 268 rows). Queries that hit the 60 s execution limit silently return partial results.
32. `CONSTRUCT { ?s ?p ?o } WHERE { GRAPH <g> { ?s ?p ?o } }` returns the same document for every graph.
33. The default graph is the union of all named graphs and repeats triples (COUNT(*) of persons = 190 vs
    65 distinct); `SELECT DISTINCT` can still return duplicate rows when a literal is stored both plain
    and as `xsd:string`.
