=== "without SEARCH"

    `a1_nosearch` and `a2_nosearch` remove SEARCH; CLASS, PATHS, DESCRIBE, RUN and FINAL are left (stage *core* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: SEARCH. Skip what these instructions say about it.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | <code style="white-space:normal;overflow-wrap:anywhere">Begin with step <del class="critic">2</del><ins class="critic">3</ins> of the method: <del class="critic">SEARCH</del><ins class="critic">CLASS</ins>.</code> |
    | SEARCH, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: SEARCH. Use CLASS, PATHS, DESCRIBE, RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: SEARCH. Use CLASS, PATHS, DESCRIBE, RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 3): CLASS the anchor class (the things the question asks for), by its prefixed name in the schema overview.</code> |
    | A2's grounding check | – | <code style="white-space:normal;overflow-wrap:anywhere">Not yet (steps 2-4): the method grounds every term in the endpoint before it runs or answers. <del class="critic">SEARCH the question's concepts and names first, then </del>CLASS the anchor class<ins class="critic"> first</ins>.</code> |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the last line of the schema overview | <code style="white-space:normal;overflow-wrap:anywhere">NEXT:<del class="critic"> &#96;search &lt;words&gt;&#96; for the question's concepts and names;</del> &#96;class &lt;CLASS&gt;&#96; for how instances are described; &#96;paths &lt;A&gt; &lt;B&gt;&#96; for how two things connect.</code> |
    | kgq's warning under a RUN that returned nothing | <code style="white-space:normal;overflow-wrap:anywhere">WARNING: EMPTY. Usual causes: a class or property the data does not use (<del class="critic">&#96;search&#96;, </del>&#96;class&#96;), a wrong edge direction (&#96;paths&#96;), a label FILTER that does not match the stored text<del class="critic"> (&#96;search&#96; the name)</del>, or a required triple that only some instances have (make it OPTIONAL).</code> |
    | kgq, when CLASS or PATHS cannot resolve a class label | <code style="white-space:normal;overflow-wrap:anywhere">no class labelled 'programming language' among instantiated classes<del class="critic">; try &#96;search programming language&#96;</del></code> |
    | kgq, when CLASS profiles a class without instances | <code style="white-space:normal;overflow-wrap:anywhere">ex:Empty "empty class" has no instances. <del class="critic">Use &#96;search&#96; to find the class</del><ins class="critic">The schema overview lists the classes</ins> the data <del class="critic">actually </del>uses.</code> |
    | kgq, when CLASS or PATHS resolves a class label | <code style="white-space:normal;overflow-wrap:anywhere">resolved 'softw' -&gt; ex:Software "software" (239 instances)<del class="critic">; also: ex:SoftwareTitle "software title" (214)</del></code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a class without instances | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:C has no instances in this graph: no node is a ex:C (<del class="critic">SEARCH or </del>CLASS shows the classes the data uses).</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          CLASS: <class>                 how instances of a class are described: each outgoing predicate,
                                         the type of node it reaches, literal values one hop further,
                                         and incoming links
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity),
                                         in 1-2 hops (or 3)
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: SEARCH. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          CLASS: <class>                 how instances of a class are described
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity)
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: SEARCH. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "without CLASS"

    `a1_noclass` and `a2_noclass` remove CLASS; SEARCH, PATHS, DESCRIBE, RUN and FINAL are left (stage *core* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Skip what these instructions say about it.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with step 2 of the method: SEARCH.</code> |
    | CLASS, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Use SEARCH, PATHS, DESCRIBE, RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Use SEARCH, PATHS, DESCRIBE, RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 2): SEARCH the question's concepts and names, and their synonyms.</code> |
    | A2's grounding check | – | <code style="white-space:normal;overflow-wrap:anywhere">Not yet (steps 2-4): the method grounds every term in the endpoint before it runs or answers. SEARCH the question's concepts and names first<del class="critic">, then CLASS the anchor class</del>.</code> |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the last line of the schema overview | <code style="white-space:normal;overflow-wrap:anywhere">NEXT: &#96;search &lt;words&gt;&#96; for the question's concepts and names; &#96;<del class="critic">class &lt;CLASS&gt;&#96; for how instances are described; &#96;</del>paths &lt;A&gt; &lt;B&gt;&#96; for how two things connect.</code> |
    | kgq's warning under a RUN that returned nothing | <code style="white-space:normal;overflow-wrap:anywhere">WARNING: EMPTY. Usual causes: a class or property the data does not use (&#96;search<del class="critic">&#96;, &#96;class</del>&#96;), a wrong edge direction (&#96;paths&#96;), a label FILTER that does not match the stored text (&#96;search&#96; the name), or a required triple that only some instances have (make it OPTIONAL).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a class without instances | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:C has no instances in this graph: no node is a ex:C (SEARCH <del class="critic">or CLASS </del>shows the classes the data uses).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a declared property the data never uses | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:p &lt;http://ex.org/p&gt; is never used as a property in this graph: it is a property the ontology declares, but no triple of the data uses it: use a property <del class="critic">CLASS or </del>PATHS shows.</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity),
                                         in 1-2 hops (or 3)
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: CLASS. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity)
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: CLASS. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "without PATHS"

    `a1_nopaths` and `a2_nopaths` remove PATHS; SEARCH, CLASS, DESCRIBE, RUN and FINAL are left (stage *core* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: PATHS. Skip what these instructions say about it.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with step 2 of the method: SEARCH.</code> |
    | PATHS, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: PATHS. Use SEARCH, CLASS, DESCRIBE, RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: PATHS. Use SEARCH, CLASS, DESCRIBE, RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 2): SEARCH the question's concepts and names, and their synonyms.</code> |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the last line of the schema overview | <code style="white-space:normal;overflow-wrap:anywhere">NEXT: &#96;search &lt;words&gt;&#96; for the question's concepts and names; &#96;class &lt;CLASS&gt;&#96; for how instances are described<del class="critic">; &#96;paths &lt;A&gt; &lt;B&gt;&#96; for how two things connect</del>.</code> |
    | kgq's warning under a RUN that returned nothing | <code style="white-space:normal;overflow-wrap:anywhere">WARNING: EMPTY. Usual causes: a class or property the data does not use (&#96;search&#96;, &#96;class&#96;), a wrong edge direction<del class="critic"> (&#96;paths&#96;)</del>, a label FILTER that does not match the stored text (&#96;search&#96; the name), or a required triple that only some instances have (make it OPTIONAL).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a declared property the data never uses | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:p &lt;http://ex.org/p&gt; is never used as a property in this graph: it is a property the ontology declares, but no triple of the data uses it: use a property CLASS <del class="critic">or PATHS </del>shows.</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          CLASS: <class>                 how instances of a class are described: each outgoing predicate,
                                         the type of node it reaches, literal values one hop further,
                                         and incoming links
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: PATHS. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          CLASS: <class>                 how instances of a class are described
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: PATHS. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "without DESCRIBE"

    `a1_nodescribe` and `a2_nodescribe` remove DESCRIBE; SEARCH, CLASS, PATHS, RUN and FINAL are left (stage *core* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: DESCRIBE. Skip what these instructions say about it.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with step 2 of the method: SEARCH.</code> |
    | DESCRIBE, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: DESCRIBE. Use SEARCH, CLASS, PATHS, RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: DESCRIBE. Use SEARCH, CLASS, PATHS, RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 2): SEARCH the question's concepts and names, and their synonyms.</code> |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          CLASS: <class>                 how instances of a class are described: each outgoing predicate,
                                         the type of node it reaches, literal values one hop further,
                                         and incoming links
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity),
                                         in 1-2 hops (or 3)
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: DESCRIBE. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          CLASS: <class>                 how instances of a class are described
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity)
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: DESCRIBE. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "without RUN"

    `a1_norun` and `a2_norun` remove RUN; SEARCH, CLASS, PATHS, DESCRIBE and FINAL are left (stage *core* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: RUN. Skip what these instructions say about it.</code> | *the same* |
    | the entry of FINAL | *unchanged* | <code style="white-space:normal;overflow-wrap:anywhere">your answer: the &#96;&#96;&#96;sparql block of <del class="critic">a query you have RUN</del><ins class="critic">your query</ins>, then one sentence</code> |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with step 2 of the method: SEARCH.</code> |
    | RUN, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: RUN. Use SEARCH, CLASS, PATHS, DESCRIBE or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: RUN. Use SEARCH, CLASS, PATHS, DESCRIBE or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 2): SEARCH the question's concepts and names, and their synonyms.</code> |
    | a draft or a final query | nothing runs: the model writes its final query without seeing a result | nothing runs, neither the model's drafts nor A2's run of a final query the model never ran; of the three checks only the grounding check is left |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the schema overview's prefix header | <code style="white-space:normal;overflow-wrap:anywhere">PREFIXES (<del class="critic">auto-declared by &#96;run&#96;; </del>declare them yourself in a final query):</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          CLASS: <class>                 how instances of a class are described: each outgoing predicate,
                                         the type of node it reaches, literal values one hop further,
                                         and incoming links
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity),
                                         in 1-2 hops (or 3)
          DESCRIBE: <IRI>                every triple around one entity
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: RUN. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          CLASS: <class>                 how instances of a class are described
          PATHS: <A> ; <B> [; 3]         how instances of class A connect to B (a class or one entity)
          DESCRIBE: <IRI>                every triple around one entity
          FINAL:                         your answer: the ```sparql block of your query, then one sentence
        Not available in this task: RUN. Skip what these instructions say about it.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "without CLASS and PATHS"

    `a1_noclasspaths` and `a2_noclasspaths` remove CLASS and PATHS; SEARCH, DESCRIBE, RUN and FINAL are left (stage *core* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS, PATHS. Skip what these instructions say about them.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with step 2 of the method: SEARCH.</code> |
    | CLASS, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Use SEARCH, DESCRIBE, RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Use SEARCH, DESCRIBE, RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 2): SEARCH the question's concepts and names, and their synonyms.</code> |
    | A2's grounding check | – | <code style="white-space:normal;overflow-wrap:anywhere">Not yet (steps 2-4): the method grounds every term in the endpoint before it runs or answers. SEARCH the question's concepts and names first<del class="critic">, then CLASS the anchor class</del>.</code> |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the last line of the schema overview | <code style="white-space:normal;overflow-wrap:anywhere">NEXT: &#96;search &lt;words&gt;&#96; for the question's concepts and names<del class="critic">; &#96;class &lt;CLASS&gt;&#96; for how instances are described; &#96;paths &lt;A&gt; &lt;B&gt;&#96; for how two things connect</del>.</code> |
    | kgq's warning under a RUN that returned nothing | <code style="white-space:normal;overflow-wrap:anywhere">WARNING: EMPTY. Usual causes: a class or property the data does not use (&#96;search&#96;<del class="critic">, &#96;class&#96;</del>), a wrong edge direction<del class="critic"> (&#96;paths&#96;)</del>, a label FILTER that does not match the stored text (&#96;search&#96; the name), or a required triple that only some instances have (make it OPTIONAL).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a class without instances | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:C has no instances in this graph: no node is a ex:C (SEARCH <del class="critic">or CLASS </del>shows the classes the data uses).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a declared property the data never uses | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:p &lt;http://ex.org/p&gt; is never used as a property in this graph: it is a property the ontology declares, but no triple of the data uses it: use a property <del class="critic">CLASS or PATHS</del><ins class="critic">the evidence</ins> shows.</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: CLASS, PATHS. Skip what these instructions say about them.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          DESCRIBE: <IRI>                every triple around one entity
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: CLASS, PATHS. Skip what these instructions say about them.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "without CLASS, PATHS and DESCRIBE"

    `a1_nostructure` and `a2_nostructure` remove CLASS, PATHS and DESCRIBE; SEARCH, RUN and FINAL are left (defined in the code, not in the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS, PATHS, DESCRIBE. Skip what these instructions say about them.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with step 2 of the method: SEARCH.</code> |
    | CLASS, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Use SEARCH, RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: CLASS. Use SEARCH, RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 2): SEARCH the question's concepts and names, and their synonyms.</code> |
    | A2's grounding check | – | <code style="white-space:normal;overflow-wrap:anywhere">Not yet (steps 2-4): the method grounds every term in the endpoint before it runs or answers. SEARCH the question's concepts and names first<del class="critic">, then CLASS the anchor class</del>.</code> |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the last line of the schema overview | <code style="white-space:normal;overflow-wrap:anywhere">NEXT: &#96;search &lt;words&gt;&#96; for the question's concepts and names<del class="critic">; &#96;class &lt;CLASS&gt;&#96; for how instances are described; &#96;paths &lt;A&gt; &lt;B&gt;&#96; for how two things connect</del>.</code> |
    | kgq's warning under a RUN that returned nothing | <code style="white-space:normal;overflow-wrap:anywhere">WARNING: EMPTY. Usual causes: a class or property the data does not use (&#96;search&#96;<del class="critic">, &#96;class&#96;</del>), a wrong edge direction<del class="critic"> (&#96;paths&#96;)</del>, a label FILTER that does not match the stored text (&#96;search&#96; the name), or a required triple that only some instances have (make it OPTIONAL).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a class without instances | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:C has no instances in this graph: no node is a ex:C (SEARCH <del class="critic">or CLASS </del>shows the classes the data uses).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a declared property the data never uses | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:p &lt;http://ex.org/p&gt; is never used as a property in this graph: it is a property the ontology declares, but no triple of the data uses it: use a property <del class="critic">CLASS or PATHS</del><ins class="critic">the evidence</ins> shows.</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: CLASS, PATHS, DESCRIBE. Skip what these instructions say about them.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          SEARCH: <text> [; <text> ...]  classes, properties and entities whose label contains each text
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: CLASS, PATHS, DESCRIBE. Skip what these instructions say about them.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

=== "RUN alone"

    `a1_runonly` and `a2_runonly` remove SEARCH, CLASS, PATHS and DESCRIBE; RUN and FINAL are left (stage *extra* of the default run). Everything else is the full agent's: the question, the retrieved context, the schema overview, the rules and the reply budget. What changes for the model, as `app/agent.py` writes it (struck: what the full agent shows and this variant does not; marked: what this variant shows instead):

    | what the model sees | A1 | A2 |
    |---|---|---|
    | after the list of actions | <code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: SEARCH, CLASS, PATHS, DESCRIBE. Skip what these instructions say about them.</code> | *the same* |
    | the task's last line | *unchanged:* <code style="white-space:normal;overflow-wrap:anywhere">Begin with your first action.</code> | <code style="white-space:normal;overflow-wrap:anywhere">Begin with step <del class="critic">2</del><ins class="critic">5</ins> of the method: <del class="critic">SEARCH</del><ins class="critic">RUN</ins>.</code> |
    | SEARCH, written anyway | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: SEARCH. Use RUN or FINAL.</code> | <code style="white-space:normal;overflow-wrap:anywhere">OBSERVATION:</code><br><code style="white-space:normal;overflow-wrap:anywhere">Not available in this task: SEARCH. Use RUN or FINAL.</code><br><code style="white-space:normal;overflow-wrap:anywhere">Next (step 5): RUN a draft query built from the schema overview and the retrieved context.</code> |
    | A2's grounding check | – | never fires: no action that grounds a term is left |

    A refused action runs nothing: the reply is spent (it counts against the ten), and `blocked_actions` counts it.

    The program's other texts name only the actions that are left: kgq's messages and the NOTE lines, as they read in this variant (example terms):

    | where the model sees it | the text |
    |---|---|
    | the last line of the schema overview | <code style="white-space:normal;overflow-wrap:anywhere"><del class="critic">NEXT: &#96;search &lt;words&gt;&#96; for the question's concepts and names; &#96;class &lt;CLASS&gt;&#96; for how instances are described; &#96;paths &lt;A&gt; &lt;B&gt;&#96; for how two things connect.</del></code> |
    | kgq's warning under a RUN that returned nothing | <code style="white-space:normal;overflow-wrap:anywhere">WARNING: EMPTY. Usual causes: a class or property the data does not use<del class="critic"> (&#96;search&#96;, &#96;class&#96;)</del>, a wrong edge direction<del class="critic"> (&#96;paths&#96;)</del>, a label FILTER that does not match the stored text<del class="critic"> (&#96;search&#96; the name)</del>, or a required triple that only some instances have (make it OPTIONAL).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a class without instances | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:C has no instances in this graph: no node is a ex:C (<del class="critic">SEARCH or CLASS shows</del><ins class="critic">the schema overview lists</ins> the classes the data uses).</code> |
    | NOTE line under a RUN that returned nothing (A2, a1_obs): a declared property the data never uses | <code style="white-space:normal;overflow-wrap:anywhere">NOTE: ex:p &lt;http://ex.org/p&gt; is never used as a property in this graph: it is a property the ontology declares, but no triple of the data uses it: use a property <del class="critic">CLASS or PATHS</del><ins class="critic">the evidence</ins> shows.</code> |

    ??? example "The list of actions in the system prompt: A1, then A2"

        ```text
        Actions:
          RUN:                           execute the query in a ```sparql block under this line; returns
                                         row count, distinct values per column, warnings, first rows
          FINAL:                         your answer: the ```sparql block whose result answers the
                                         question, then one sentence
        Not available in this task: SEARCH, CLASS, PATHS, DESCRIBE. Skip what these instructions say about them.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```

        ```text
        Actions:
          RUN:                           execute the query in a ```sparql block under this line
          FINAL:                         your answer: the ```sparql block of a query you have RUN, then
                                         one sentence
        Not available in this task: SEARCH, CLASS, PATHS, DESCRIBE. Skip what these instructions say about them.
        Classes and entities can be given as full IRIs, prefixed names from the overview, or labels.
        ```
