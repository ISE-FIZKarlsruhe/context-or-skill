=== "A1"

    `a1`, the LLM-guided agent. The prompt lists the actions and the rules, and the model chooses every action; the task ends in `Begin with your first action.` It sees kgq's output as it is, gets no NOTE lines, no next step and no check, and a reply the parser cannot read gets:

    <div class="highlight"><pre><code style="white-space:pre-wrap;overflow-wrap:anywhere">OBSERVATION:&#10;No action found. Reply with one line of reasoning and exactly one action from the list, or FINAL: followed by a ```sparql block.</code></pre></div>

    A PATHS observation as A1 saw it (Qwen3.5 9B, question `cq_gq16_1`; the paper's records):

    ```text
    PATHS from msekg:1745329646955104 (entity) to nfdi:NFDI_0000030 "source code repository" (class); [n] = distinct starting instances
     1 hop:
      [1] ?a obo:IAO_0000235 ?b .   # denoted by
      [1] ?a nfdi:NFDI_0000226 ?b .   # is subject of
      [1] ?b obo:IAO_0000136 ?a .   # is about
      [1] ?b obo:IAO_0000219 ?a .   # denotes
    ```

=== "A1 with A2's observations"

    `a1_obs`: A1's prompt and task, no coach and no checks, with the three aids that are observations and diagnostics: PATHS and DESCRIBE observations written as triple patterns to copy; NOTE lines under a RUN that returned nothing or failed, saying what in the query cannot match, each checked on the endpoint; and the longer feedback on a reply the parser cannot read:

    <div class="highlight"><pre><code style="white-space:pre-wrap;overflow-wrap:anywhere">OBSERVATION:&#10;No action found. Reply with one line of reasoning and exactly one action from the list, or FINAL: followed by a ```sparql block. Write the action as a plain line, for example SEARCH: &lt;text&gt;, not as a function call.</code></pre></div>

    The same PATHS observation, written as triple patterns (`_bind_obs`): the entity end replaces its variable, so each line can be copied into a query.

    ```text
    PATHS from msekg:1745329646955104 (entity) to nfdi:NFDI_0000030 "source code repository" (class); [n] = distinct starting instances
     1 hop:
      [1] msekg:1745329646955104 obo:IAO_0000235 ?b .   # denoted by
      [1] msekg:1745329646955104 nfdi:NFDI_0000226 ?b .   # is subject of
      [1] ?b obo:IAO_0000136 msekg:1745329646955104 .   # is about
      [1] ?b obo:IAO_0000219 msekg:1745329646955104 .   # denotes
    ```

=== "A2, written method and observations"

    `a2_method`: the skill's method is the system prompt, with A2's observations, but without the coach and the checks. The prompt says `action, then stop: the system answers with an OBSERVATION.` where A2's says `action, then stop: the system answers with an OBSERVATION and names the next step.`; the task ends in `Begin with your first action.` instead of `Begin with step 2 of the method: SEARCH.`; an observation carries no next step, and a final query is taken as it is.

=== "A2 without the coach"

    `a2_nocoach`: `a2_method` with the final-answer checks. Each check fires at most once per episode, so a model can always insist. A final query given before any SEARCH, CLASS, PATHS or DESCRIBE has found something gets the first message; the same query, given again but never run, is run by the program, which shows its rows:

    <div class="highlight"><pre><code style="white-space:pre-wrap;overflow-wrap:anywhere">OBSERVATION:&#10;Not yet (steps 2-4): the method grounds every term in the endpoint before it runs or answers. SEARCH the question's concepts and names first, then CLASS the anchor class.&#10;&#10;OBSERVATION:&#10;1 rows x 1 columns  (0.1s)&#10;?x&#10;ex:S1&#10;&#10;That is the result of your FINAL query, which you had not RUN (step 5: read the warnings before you trust the rows). If it answers the question, reply FINAL with the same query; otherwise correct it and RUN it.</code></pre></div>

=== "A2 without the checks"

    `a2_nochecks`: `a2_method` with the next-step coach. The prompt says `action, then stop: the system answers with an OBSERVATION and names the next step.`, the task ends in `Begin with step 2 of the method: SEARCH.`, and every observation ends in the next step of the method; a final query is taken as it is. After a SEARCH:

    <div class="highlight"><pre><code style="white-space:pre-wrap;overflow-wrap:anywhere">OBSERVATION:&#10;"fortran": 1 matching labels&#10;  ENTITIES (type; incoming links)&#10;    ex:Fortran "Fortran"  a ex:Language&#10;&#10;Next (step 3): CLASS the anchor class (the things the question asks for), by the prefixed name SEARCH showed.</code></pre></div>

=== "A2"

    `a2`, the skill-guided agent: the skill's method, A2's observations, the coach and the checks. The checks send back a RUN or final query given before any SEARCH, CLASS, PATHS or DESCRIBE has found something, a final query never run (the program runs it and shows its rows) and a final query that returned nothing. The first two, as the model sees them:

    <div class="highlight"><pre><code style="white-space:pre-wrap;overflow-wrap:anywhere">OBSERVATION:&#10;Not yet (steps 2-4): the method grounds every term in the endpoint before it runs or answers. SEARCH the question's concepts and names first, then CLASS the anchor class.&#10;&#10;OBSERVATION:&#10;1 rows x 1 columns  (0.1s)&#10;?x&#10;ex:S1&#10;&#10;That is the result of your FINAL query, which you had not RUN (step 5: read the warnings before you trust the rows). If it answers the question, reply FINAL with the same query; otherwise correct it and RUN it.</code></pre></div>
