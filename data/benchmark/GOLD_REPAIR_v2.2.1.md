# Gold-query repair for MatWerk KG release v2.2.1

Verified on 2026-10-22 against `https://nfdi.fiz-karlsruhe.de/matwerk/sparql`. Machine-readable source of truth:
[`gold_repair_v2.2.1.json`](gold_repair_v2.2.1.json) (old and repaired query, row counts, reason per
question); the benchmark files are generated from it by `python scripts/apply_gold_repair.py --check`.

## Why

KG release v2.2.1 (2026-10-21; MWO 3.0.2, nfdicore-extension 3.0.5) changed the modelling under the
benchmark. Of the 44 gold queries (22 competency questions, `matwerk-kg.json`; 22 example questions,
`matwerk-kg-examples.json`):

| state of the old gold on v2.2.1 | n |
|---|---|
| returned no rows (every model scores F1 = 0) | 15 |
| returned rows but a wrong answer set (blow-ups, truncation, retired classes, unbound columns) | 16 |
| correct (possibly after adding DISTINCT) | 13 |

A non-empty result was not evidence of a correct gold: e.g. the facility question returned 1,134
rows for 8 facilities (each triple repeated once per named graph, with the facility name never
bound), and the project question hit the 10,000-row cap and lost 7 of 59 answers.

## Modelling changes behind the breakage

- **Affiliation** is a direct `obo:RO_0002350` (member of) edge for all 60 people; the 3-hop role
  reification chain (participates in / realizes / characteristic of) no longer exists.
- **Retired / re-pointed classes:** publications are `obo:IAO_0000311` (`NFDI_0000190` is obsolete),
  data collections `obo:IAO_0001000` (`NFDI_0000009` obsolete), software `obo:IAO_0000010`
  (`NFDI_0000121` now means *database software*); `NFDI_0001037` now means *digital object identifier*.
- Identifiers are typed nodes: ORCID `obo:IAO_0000708` (the orcid.org IRI itself), ROR `NFDI_0001013`.
- Names of facilities, data collections, software and collaborations sit on intermediate
  written-name / title nodes, not on the entity's `rdfs:label`.
- Instruments gained manufacturer modelling (`PMD_0000833` process, `NFDI_0001060` role); Zenodo is
  served as graph `zenodo_metadata`.

## Repair policy

1. Keep the question text (two exceptions below) and the projection (same variables, IRI vs label).
2. The gold answers the question on the **served default graph** — the union of all named graphs,
   including the reasoner's inferences — with the simplest query an expert would write. Inferred
   class members therefore count (organisations 145 = 56 asserted + 29 consortia + 60 MatWerk
   structural nodes; software 239; publications 280 incl. 45 Zenodo records; data collections 66;
   persons 65 incl. 5 placeholder agents; services 93 incl. 20 IUCs and 8 facilities).
3. DISTINCT everywhere (the union graph repeats triples); no truncating LIMIT. Three gold queries
   keep a non-truncating `LIMIT 999` because without it Virtuoso's cost estimator refuses them.
4. Independent OPTIONALs are tied to their node type, so they cannot cross-multiply.
5. Every repaired query was re-run and its row count recorded (`gold_rows` in the benchmark files;
   `scripts/check_gold.py` re-checks them — run it after every KG release).
6. Where the KG maintainers' own updated query (`docs/general_queries.md` in the matwerk repo) is
   correct it was adopted; where it is still wrong (11 of 20 shared items) the repair is kept.

## Question changes

- Label: "MSE-KG" / "MSE knowledge graph" → "MatWerk KG" / "MatWerk knowledge graph" in all question
  texts. Question **ids are unchanged** (stable keys into earlier result files).
- `cq_07` and `cq_16` named publications that no longer exist ('Materials Informatics',
  'Steel Design'); they now name existing ones (see below). All other questions are unchanged.
- `hop_depth` is now computed from the gold query (`scripts/gold_hops.py`): the longest
  shortest-path distance, in non-`rdf:type` edges, from the anchor variable to any variable of the
  pattern. Old values were hand labels.

## Decisions taken (reversible)

- `cq_03`:  Scope of 'organisations'. Kept 145, the served OBI_0000245 closure. Alternatives: add FILTER NOT EXISTS { ?org a nfdi:NFDI_0000006 } to get only the 56 asserted organisations, or FILTER NOT EXISTS { ?org a mwo:MWO_0001022 } to drop the MatWerk TA/IUC/PP structural units and the 3 ontology individuals, which gives 85. The examples question 'organizations present in the MSE-KG' follows the same choice.
- `cq_07`: new question: What is the DOI of the publication titled 'NFDI MatWerk / Materials Data Infrastructure'? Named entity missing. Proposed question text: What is the DOI of the publication titled 'NFDI MatWerk / Materials Data Infrastructure'? (answer https://doi.org/10.5445/IR/1000151571; thematically closest to 'Materials Informatics').
- `cq_09`:  (a) The served set includes the 5 graph-registry nodes, which are not curated datasets. (b) The 30 dataset-tab entries have no rdfs:label, so ?label is unbound for them. Using COALESCE(rdfs:label, title-node label) as in cq_20 keeps the same 74 rows and names 54 of 61 datasets instead of 26.
- `cq_13`:  Direct counts versus hierarchy-aware counts. Kept direct member-of (28 rows). Counting through parent organisations (?person ro:RO_0002350/nfdi:NFDI_0000182* ?org) gives 39 rows: it adds 11 parent organisations (Helmholtz-Gemeinschaft 7, Max-Planck-Gesellschaft 6, Fraunhofer-Gesellschaft 6, Leibniz-Gemeinschaft 5, RWTH Aachen University 2, ...) and raises the counts of CAU Kiel and Saarland University. That variant would match cq_14's hierarchy-aware reading, but researchers would be counted at…
- `cq_14`:  RWTH Aachen University has no direct members, so the question now needs a 2-hop answer (member of a sub-institute, which has RWTH as parent). Keep it as a hierarchy question, or swap the entity to keep a 1-hop affiliation question, for example 'Which persons are affiliated with the Max Planck Institute for Iron Research?' (6 direct members).
- `cq_15`:  Whether the 45 Zenodo-harvested publication records count as KG publications (280) or only the curated 235. Excluding them needs a graph- or IRI-based restriction that the NL question does not express. The same choice applies to cq_17, cq_18 and the publications example.
- `cq_16`: new question: What is the author list of the publication 'Intelligent-data-guided process design for fatigue-resistant steel components with bainitic microstructure (iBain)'? Named entity missing. Proposed question text: What is the author list of the publication 'Intelligent-data-guided process design for fatigue-resistant steel components with bainitic microstructure (iBain)'? (answer 'Chris Eberl'; contains both 'steel' and 'design'). Alternative: the Dual Phase Steel publication (answer 'Medghalchi, Setareh').
- `cq_18`:  280 (served) vs 235 (curated only); see cq_15.
- `cq_19`:  (a) Whether the 5 Zenodo records and 5 graph-registry nodes belong in 'all datasets'; the plain class query includes them. (b) Dataset-tab entries have no rdfs:label. COALESCE(rdfs:label, title-node label), as in cq_20, would name 59 of 66 instead of 31, with the same 66 rows.
- `cq_20`:  The COALESCE label fallback is a deliberate deviation from a literal port. The alternative is to project ?dataset in place of ?datasetLabel.
- `cq_22`:  The answer is degenerate: a single project. Participant projects, task areas and IUCs link only to organisations (the PPx/TA-x/IUCx organisations), never to persons, and no person is 'member of' those organisations. Keep it, or reword the question (e.g. 'Which researchers participate in the NFDI-MatWerk project?').
- `what_are_the_submitted_records_in_nfdi-matwerk_zenodo_community_present`:  ?recordsLabel_ stays rdfs:label as in the old gold and upstream, but that label is now the record URL (the title sits on the denoted-by node). Switching to the title would change every row.
- `what_are_the_softwares_present_in_the_mse-kg_what_are`:  Scope: the class query includes 26 SPARQL endpoints and 9 OS value nodes, all subclasses of software. Restricting to the 202 curated records (+2 Zenodo) needs FILTER NOT EXISTS on nfdi:NFDI_0001095 and nfdi:NFDI_0001047, giving 204 software and 233 rows (verified). Evaluation note: the cost-estimator refusal comes back as HTTP 200 with an 'error' JSON body, so any predicted query with many OPTIONALs silently scores as an empty result.
- `what_are_the_services_present_in_the_mse-kg_what_are`:  Inferred subclass members (20 IUCs + 8 large-scale facilities) are included (93 rows), by the scope rule used for every class question; the service tab alone has 65. The KG does not type documentation vs source-code links, so the github.com host split is a heuristic.
- `what_are_the_organizations_present_in_the_mse-kg_what_are`:  Making acronym OPTIONAL changes the answer from 29 to 145 rows. The organisation scope follows the cq_03 decision; with the 56-asserted scope it would be 56 rows.
- `what_are_the_sparql_endpoints_in_the_mse-kg_that_are`:  Keep the BFO-process reading (1 row), or also accept classes labelled 'process' (adds ORKG).
- `what_are_the_datasets_present_in_the_mse-kg_what_are`:  Same scope question as cq_19 (Zenodo records and graph-registry nodes included). Upstream's required title may be a deliberate restriction to curated, titled datasets; that would also drop the 4 endpoint datasets that do have creators.
- `what_are_the_data_portals_present_in_the_mse-kg_what`:  Uses a non-truncating LIMIT 999 without ORDER BY (86 rows). Without a LIMIT, Virtuoso's cost estimator rejects the query (estimate > 400 s), and ORDER BY+LIMIT is rejected too. Accept this exception to the no-LIMIT rule, or drop the contact/provider columns.
- `what_are_the_instruments_present_in_the_mse-kg_what_are`:  Uses a non-truncating LIMIT 999 without ORDER BY (17 rows). Without a LIMIT, Virtuoso's cost estimator rejects the query (estimate > 400 s), and ORDER BY+LIMIT is rejected too. Accept this exception to the no-LIMIT rule, or drop the contact/provider columns.
- `what_are_the_large_scale_facilities_present_in_the_mse-kg`:  Uses a non-truncating LIMIT 999 without ORDER BY (8 rows). Without a LIMIT, Virtuoso's cost estimator rejects the query (estimate > 400 s), and ORDER BY+LIMIT is rejected too. Accept this exception to the no-LIMIT rule, or drop the contact/provider columns.
- `what_are_the_present_metadata_in_the_mse-kg_what_are`:  NFDI_0001054 is deprecated with no 'term replaced by', and the 20 metadata rows have not been re-typed. Keep the obsolete class (as the gold does), or have the maintainers migrate the data to the class their upstream query uses (NFDI_0000206).
- `what_are_the_international_collaborations_present_in_the_mse-kg_what`:  This departs from the upstream label choice (has_value instead of rdfs:label). Every name differs between the two, so the choice flips all 23 rows.
- `what_are_the_publications_present_in_the_mse-kg_what_are`:  Zenodo publication records are included (see cq_15).

## Endpoint behaviour that affects any evaluation

- Form-encoded POST is mishandled (error, or silently a default query); GET and raw
  `application/sparql-query` POST work. `app/sparql.py` now posts the raw query.
- Refused queries (e.g. "estimated execution time … exceeds the limit of 400 (sec)") come back as
  HTTP 200 with an `{"error": ...}` body; `app/sparql.py` now raises instead of returning an empty
  result, so a refused prediction is no longer indistinguishable from an empty answer.
- `CONSTRUCT … GRAPH <g>` returns the same document for every graph (use SELECT).
- One triple appears in up to three graphs of the default union graph: COUNT needs DISTINCT.

## Per-question changes

CQ = `matwerk-kg.json`, EX = `matwerk-kg-examples.json`; rows = rows returned on v2.2.1 by the old →
repaired gold; hops = old hand label → computed depth.

| set | id | rows | hops | old gold | change |
|---|---|---|---|---|---|
| CQ | `cq_01` | 65 → 65 | 1 → 1 | ok | No change. The query is correct for the current ontology. The 65-vs-60 gap is a KG data issue (placeholders inferred as persons), so the gold is not… |
| CQ | `cq_02` | 6 → 1 | 1 → 1 | ok | Added DISTINCT to remove the graph-union duplicates. The answer is unchanged. |
| CQ | `cq_03` | 145 → 145 | 1 → 1 | ok | No change. Decision: 'all organisations' means every individual served as obo:OBI_0000245, which is 145. Consortia are organisations in nfdicore. The… |
| CQ | `cq_04` | 1 → 1 | 1 → 1 | ok | No change. The count is right for the served graph. |
| CQ | `cq_05` | 18 → 1 | 2 → 1 | ok | Added DISTINCT, and typed the identifier as obo:IAO_0000708 (ORCID identifier) so that a future non-ORCID external identifier cannot be returned. The… |
| CQ | `cq_06` | 46 → 46 | 2 → 1 | ok | Typed the identifier as obo:IAO_0000708 (ORCID identifier), because nfdi:NFDI_0001006 is the generic has-external-identifier property. The result is… |
| CQ | `cq_07` | 0 → 1 | 2 → 2 | empty | Replaced obsolete nfdi:NFDI_0000190 with obo:IAO_0000311 and added DISTINCT. The title filter now selects a replacement publication, because 'Materia… |
| CQ | `cq_08` | 54 → 1 | 2 → 2 | ok | Added DISTINCT, and typed the identifier node as nfdi:NFDI_0001013 (ROR identifier). The value is unchanged. |
| CQ | `cq_09` | 0 → 74 | 2 → 2 | empty | Replaced obsolete nfdi:NFDI_0000009 with obo:IAO_0001000 (data collection), which also covers reference datasets through inference. Projection and li… |
| CQ | `cq_10` | 0 → 1 | 3 → 2 | empty | Replaced the removed 3-hop role chain (participates in / has realization / characteristic of) with the direct obo:RO_0002350 member-of edge. |
| CQ | `cq_11` | 5 → 60 | 3 → 2 | wrong | Replaced the removed 3-hop role chain with the direct obo:RO_0002350 member-of edge. |
| CQ | `cq_12` | 0 → 4 | 3 → 2 | empty | Replaced the removed 3-hop role chain with the direct obo:RO_0002350 member-of edge, and dropped the unused obi: prefix. |
| CQ | `cq_13` | 5 → 28 | 3 → 2 | wrong | Replaced the removed 3-hop role chain with the direct obo:RO_0002350 member-of edge. It counts direct affiliations only, as the old gold did. |
| CQ | `cq_14` | 0 → 2 | 3 → 3 | empty | Replaced the removed role chain with member-of followed by has-parent-organization* to the RWTH node, because RWTH's people are affiliated through it… |
| CQ | `cq_15` | 0 → 280 | 2 → 1 | empty | Replaced obsolete nfdi:NFDI_0000190 with obo:IAO_0000311 and removed the truncating LIMIT 50. |
| CQ | `cq_16` | 0 → 1 | 2 → 2 | empty | Replaced obsolete nfdi:NFDI_0000190 with obo:IAO_0000311 and added DISTINCT. The loose 'steel' filter, which now matches 2 publications, is replaced… |
| CQ | `cq_17` | 0 → 137 | 2 → 2 | empty | Replaced obsolete nfdi:NFDI_0000190 with obo:IAO_0000311, removed the truncating LIMIT 20, and added DISTINCT (the store returns each triple once per… |
| CQ | `cq_18` | 1 → 1 | 2 → 1 | wrong | Replaced obsolete nfdi:NFDI_0000190 (0 instances, hence count 0) with obo:IAO_0000311. |
| CQ | `cq_19` | 0 → 66 | 2 → 1 | empty | Replaced obsolete nfdi:NFDI_0000009 with obo:IAO_0001000; projection unchanged. |
| CQ | `cq_20` | 0 → 27 | 2 → 2 | empty | Replaced obsolete nfdi:NFDI_0000009 with obo:IAO_0001000. The dataset label falls back to the title value node, because dataset-tab datasets have no… |
| CQ | `cq_21` | 1134 → 8 | 3 → 3 | wrong | Facilities have no rdfs:label, so the name now comes from the written-name node (denoted by -> IAO_0000590). The provider is reached facility -is out… |
| CQ | `cq_22` | 10000 → 59 | 1 → 2 | wrong | Added DISTINCT, plus a secondary ORDER BY ?personLabel. The old query had no DISTINCT, so union-graph triple copies multiplied the 60 pairs past the… |
| EX | `where_does_person_work_affiliation` | 5 → 60 | 3 → 2 | wrong | Replaced the 3-hop role chain with the direct member_of: (obo:RO_0002350) edge. Removed LIMIT 50, which had no ORDER BY and would truncate the 60-row… |
| EX | `which_persons_work_at_specific_organization` | 0 → 4 | 3 → 2 | empty | Replaced the 3-hop role chain with the direct member_of: (obo:RO_0002350) edge, and removed LIMIT 50. |
| EX | `what_are_the_submitted_records_in_nfdi-matwerk` | 0 → 280 | 2 → 2 | empty | Built on the upstream query. Upstream still types records as data collection only and so returns 5 of 52 records (205 rows). Records are typed by Zen… |
| EX | `what_are_the_fair_digital_objects_present_in_t` | 5 → 5 | 2 → 1 | ok | Adopted the upstream query (identical to the old gold), dropping only LIMIT 999, which had no ORDER BY and did not truncate. The old gold was already… |
| EX | `what_are_the_softwares_present_in_the_mse-kg_w` | 59 → 268 | 2 → 2 | wrong | Upstream (identical to the old gold apart from the publication class) still types software as nfdi:NFDI_0000121 (now database software, 12 instances)… |
| EX | `what_are_the_services_present_in_the_mse-kg_wh` | 93 → 93 | 2 → 2 | wrong | Every service-product member as served (93; 65 asserted services + 20 IUCs + 8 large-scale facilities inferred via subclassing, same scope rule as or… |
| EX | `what_are_the_organizations_present_in_the_mse-` | 29 → 145 | 2 → 2 | wrong | Made has_acronym OPTIONAL, since the question asks for all organisations and their acronym, city and ROR. Typed the identifier node as ROR identifier… |
| EX | `what_are_the_people_present_in_the_mse-kg_what` | 70 → 70 | 2 → 2 | ok | Typed the ORCID OPTIONAL as obo:IAO_0000708, since has_external_identifier is generic. Removed LIMIT 999 (no ORDER BY) and the unused has_url: prefix… |
| EX | `what_are_the_events_present_in_the_mse-kg_what` | 208 → 162 | 2 → 2 | wrong | Consortia are also typed organization, so the organisation OPTIONAL also bound consortia and cross-multiplied with the consortium OPTIONAL (208 raw /… |
| EX | `what_are_the_sparql_endpoints_in_the_mse-kg_th` | 0 → 1 | 2 → 2 | empty | Adopted upstream verbatim (class now IAO_0001000); it returns the same row as my tighter repair. Its ?sparql_endpoint_node is not typed nfdi:NFDI_000… |
| EX | `what_are_the_datasets_present_in_the_mse-kg_wh` | 0 → 83 | 2 → 2 | empty | Built on upstream (class already IAO_0001000). Upstream made the title a required pattern, which drops 38 of 66 datasets (the 26 SPARQL-endpoint data… |
| EX | `what_are_the_data_portals_present_in_the_mse-k` | 7 → 86 | 2 → 4 | wrong | The link is a has_url literal on the portal itself. The old query's two denoted_by/has_url patterns both bound the repository node, so only the 7 por… |
| EX | `what_are_the_instruments_present_in_the_mse-kg` | 159 → 17 | 2 → 4 | wrong | The name node is now typed written name; the untyped denoted_by also bound the description, model and serial-number nodes. participates_in is restric… |
| EX | `what_are_the_large_scale_facilities_present_in` | 5 → 8 | 2 → 4 | wrong | The acronym is now OPTIONAL; the required acronym dropped 3 facilities. The organisation and the role/website are decoupled, so HPC keeps its website… |
| EX | `what_are_the_present_metadata_in_the_mse-kg_wh` | 22 → 20 | 2 → 2 | wrong | The repository link is typed source code repository (NFDI_0000030). The untyped denoted_by/has_url also bound the 14 'documentation of ...' document… |
| EX | `what_are_the_ontologies_present_in_the_mse-kg_` | 214 → 214 | 2 → 2 | ok | Kept upstream (= old) unchanged and verified it. The LIMIT 999 is non-truncating (214 raw rows). |
| EX | `what_are_the_international_collaborations_pres` | 23 → 46 | 2 → 2 | wrong | The name is read from the title's has_value. Every title node's rdfs:label is a generated key 'title "..."' (22 of 22 differ from the value), so the… |
| EX | `what_are_the_publications_present_in_the_mse-k` | 0 → 280 | 2 → 2 | empty | Adopted the upstream query (class IAO_0000311), dropping only LIMIT 999, which had no ORDER BY and did not truncate. Its result set equals my indepen… |
| EX | `what_are_the_task_areas_in_matwerk_which_are_p` | 5 → 5 | 2 → 2 | ok | Kept upstream (= old) unchanged. On MWO_0001022 vs IAO_0000005: per the KG's matwerkta pattern, the task-area entity is the objective specification (… |
| EX | `what_are_the_infrastructure_use_cases_in_matwe` | 20 → 20 | 2 → 2 | ok | Kept upstream (= old) unchanged and verified it. The LIMIT 999 is non-truncating. |
| EX | `what_are_the_participant_projects_in_matwerk_w` | 31 → 31 | 2 → 2 | ok | Kept upstream (= old) unchanged and verified it. |
| EX | `what_are_the_sparql_endpoints_in_the_mse-kg` | 26 → 26 | 2 → 2 | wrong | Adopted upstream verbatim. The old gold's dataset OPTIONAL used obsolete nfdi:NFDI_0000009, so it returned 26 rows with ?dataset and ?datasetLabel ne… |

## KG data issues found during the repair

93 issues were recorded for the KG maintainers (duplicate entities, placeholder
agents typed as persons, labels corrupted by an "eu" → "Europe" find-and-replace, malformed
`rdfs:label@en` predicates, institutions typed as consortia, missing links, …); the full list is in
`gold_repair_v2.2.1.json` under `kg_issues`. None of them was "fixed" by bending a gold query; the gold
reflects the KG as served.
