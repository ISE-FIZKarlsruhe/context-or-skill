=== "System prompt"

    ```text
    You write one SPARQL query that answers a question over the MatWerk knowledge graph, whose classes and
    properties come from the MatWerk Ontology (MWO).
    
    Use the context the task gives you:
    - Schema elements: classes and properties with their IRIs. Use these (and the standard rdf:,
      rdfs:, owl:, xsd:, skos: terms); do not invent predicates or namespaces.
    - Example queries answer other questions over the same graph: copy their graph patterns and
      change only what this question changes. Entity IRIs in the examples belong to OTHER entities:
      never copy one, and never guess an entity IRI.
    - Graph patterns show how instances of a class are described; values often sit on an
      intermediate node (?x <p> ?node . ?node rdfs:label ?value).
    
    Find an entity the question names by its label, never by a guessed IRI. For a question about
    "Jane Doe":
      ?x rdfs:label ?name . FILTER(CONTAINS(LCASE(STR(?name)), "jane doe"))
    (where the context shows that names or titles sit on another property or node, filter on that one).
    
    Write SPARQL 1.1 that a strict parser accepts:
    - exactly one SELECT query; alternatives go inside WHERE as { ... } UNION { ... };
    - functions take their arguments in parentheses: CONTAINS(a, "b"), REGEX(a, "b", "i"), LCASE(a),
      STR(a); there is no LOWER() and no infix CONTAINS;
    - an aggregate needs GROUP BY over the other selected variables; to order by a count, name it:
      (COUNT(DISTINCT ?y) AS ?n) ... GROUP BY ?x ORDER BY DESC(?n);
    - a prefixed name has no '/' in its local part; otherwise write the full IRI in <...>;
    - read-only: no INSERT, DELETE, LOAD, CLEAR, CREATE, DROP or SERVICE.
    The final query must:
    - SELECT the variables that answer the question and no unrelated columns; for "how many",
      one COUNT(DISTINCT ...);
    - use DISTINCT, and no LIMIT when the question asks for all of something;
    - declare every prefix it uses.
    Return the query only: no explanation, no markdown fences.
    ```

=== "User prompt (question and retrieved context)"

    ```text
    Question:
    What is the email address of Stephan Wulfinghoff?
    
    Schema elements (classes and properties of the graph, retrieved for this question):
      [class] email address | IRI: <http://purl.obolibrary.org/obo/IAO_0000429> | curie: ns2:IAO_0000429
      [class] DDB organization identifier | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0001098> | curie: ns3:NFDI_0001098 | def: Identifikator für Institutionen, die bei der Deutschen Digitalen Bibliothek registriert sind
      [class] GND identifier | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0001009> | curie: ns3:NFDI_0001009 | def: A centrally registered identifier that is issued by the German National Library. The Integrated Authority File (GND) is 
      [class] BnF identifier | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0001069> | curie: ns3:NFDI_0001069 | def: The BnF Identifier refers to a unique identifier assigned to an authority record in the Bibliothèque nationale de France
      [class] author information textual entity | IRI: <http://purl.obolibrary.org/obo/IAO_0000608> | curie: ns2:IAO_0000608 | def: A textual entity expression information about an author of a document. This information may include biographical informa
      [class] support service | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0000214> | curie: ns3:NFDI_0000214 | def: Service with direct user contact for topics going beyond the support for specific single services.
      [class] NFDI consortium | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0001039> | curie: ns3:NFDI_0001039 | def: An NFDI Consortium is a collaborative organizational entity within the German National Research Data Infrastructure (NFD
      [class] contacting process | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0000111> | curie: ns3:NFDI_0000111 | def: A process in which the contact information of an entity is provided.
      [class] postal address | IRI: <http://purl.obolibrary.org/obo/IAO_0000422> | curie: ns2:IAO_0000422 | def: A textual entity that is used as directive to deliver something to a person, or organization
      [class] postal code | IRI: <https://nfdi.fiz-karlsruhe.de/ontology/NFDI_0001041> | curie: ns3:NFDI_0001041 | def: An identifier that denotes some postal delivery route, some aggregate of postal delivery routes or a geographical region
    
    Graph patterns of the knowledge graph's maintainers: how an instance of each class is
    described (one line per attribute; the share of instances that have it in brackets).
    Values often sit on an intermediate node. Prefixes:
      PREFIX mwo: <http://purls.helmholtz-metadaten.de/mwo/>
      PREFIX nfdi: <https://nfdi.fiz-karlsruhe.de/ontology/>
      PREFIX obo: <http://purl.obolibrary.org/obo/>
      PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    
      [person] people pattern: how a person is described
        ?person a nfdi:NFDI_0000004 .
        ?person rdfs:label ?label .  # label (100%)
        ?person obo:IAO_0000235 ?familyName . ?familyName a obo:IAO_0020017 ; rdfs:label ?familyNameValue .  # family name (92.3%)
        ?person obo:IAO_0000235 ?givenName . ?givenName a obo:IAO_0020016 ; rdfs:label ?givenNameValue .  # given name (92.3%)
        ?person obo:RO_0002350 ?organization . ?organization a obo:OBI_0000245 ; rdfs:label ?organizationValue .  # organization (92.3%)
        ?person obo:IAO_0000235 ?emailAddress . ?emailAddress a obo:IAO_0000429 ; rdfs:label ?emailAddressValue .  # email address (86.2%)
        ?person obo:RO_0002350 ?organization2 . ?organization2 a obo:OBI_0000245 ; nfdi:NFDI_0010015 ?organizationHasAcronymValue .  # organization: has acronym (80%)
        ?person nfdi:NFDI_0001006 ?orcidIdentifier .  # ORCID identifier (72.3%)
    
      [matwerk participant project] matwerkpp pattern: how a matwerk participant project is described
        ?matwerkParticipantProject a mwo:MWO_0001029 .
        ?matwerkParticipantProject rdfs:label ?label .  # label (100%)
        ?matwerkParticipantProject obo:IAO_0000235 ?textualEntity . ?textualEntity a obo:IAO_0000300 ; rdfs:label ?textualEntityValue .  # textual entity (100%)
        ?matwerkParticipantProject obo:IAO_0000235 ?writtenName . ?writtenName a obo:IAO_0000590 ; rdfs:label ?writtenNameValue .  # written name (100%)
        ?matwerkParticipantProject obo:IAO_0000235 ?objectiveSpecification . ?objectiveSpecification a obo:IAO_0000005 ; rdfs:label ?objectiveSpecificationValue .  # objective specification (96.8%)
        ?matwerkParticipantProject obo:IAO_0000235 ?textualDescription . ?textualDescription a nfdi:NFDI_0001018 ; rdfs:label ?textualDescriptionValue .  # textual description (96.8%)
    
      [organization] organization pattern: how a organization is described
        ?organization a obo:OBI_0000245 .
        ?organization rdfs:label ?label .  # label (100%)
        ?organization obo:IAO_0000235 ?institutionalIdentification . ?institutionalIdentification a obo:IAO_0000303 ; rdfs:label ?institutionalIdentificationVal .  # institutional identification (39.3%)
        ?organization obo:IAO_0000235 ?institutionalIdentification2 . ?institutionalIdentification2 a obo:IAO_0000303 ; nfdi:NFDI_0001007 ?institutionalIdentificationHas .  # institutional identification: has value (39.3%)
        ?organization obo:RO_0001025 ?country . ?country a nfdi:NFDI_0000119 ; rdfs:label ?countryV
    [... 4298 more characters]
    ```

=== "Reply"

    ```text
    PREFIX nfdi: <https://nfdi.fiz-karlsruhe.de/ontology/>
    PREFIX obo: <http://purl.obolibrary.org/obo/>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    
    SELECT DISTINCT ?email WHERE {
      ?person a nfdi:NFDI_0000004 .
      ?person obo:IAO_0000235 ?givenNameNode .
      ?givenNameNode a obo:IAO_0020016 ; rdfs:label ?givenNameValue .
      ?person obo:IAO_0000235 ?familyNameNode .
      ?familyNameNode a obo:IAO_0020017 ; rdfs:label ?familyNameValue .
      FILTER(CONTAINS(LCASE(STR(?givenNameValue)), "stephan") && CONTAINS(LCASE(STR(?familyNameValue)), "wulfinghoff"))
      ?person obo:IAO_0000235 ?emailNode .
      ?emailNode a obo:IAO_0000429 ; rdfs:label ?email .
    }
    ```
