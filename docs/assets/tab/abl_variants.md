| variant | configurations | removes | actions left | stage of the default run |
|---|---|---|---|---|
| the full agents | `a1`, `a2` | – | SEARCH, CLASS, PATHS, DESCRIBE, RUN | core: run again as the baseline |
| without SEARCH | `a1_nosearch`, `a2_nosearch` | SEARCH | CLASS, PATHS, DESCRIBE, RUN | core |
| without CLASS | `a1_noclass`, `a2_noclass` | CLASS | SEARCH, PATHS, DESCRIBE, RUN | core |
| without PATHS | `a1_nopaths`, `a2_nopaths` | PATHS | SEARCH, CLASS, DESCRIBE, RUN | core |
| without DESCRIBE | `a1_nodescribe`, `a2_nodescribe` | DESCRIBE | SEARCH, CLASS, PATHS, RUN | core |
| without RUN | `a1_norun`, `a2_norun` | RUN | SEARCH, CLASS, PATHS, DESCRIBE | core |
| without CLASS and PATHS | `a1_noclasspaths`, `a2_noclasspaths` | CLASS and PATHS | SEARCH, DESCRIBE, RUN | core |
| without CLASS, PATHS and DESCRIBE | `a1_nostructure`, `a2_nostructure` | CLASS, PATHS and DESCRIBE | SEARCH, RUN | not in the default run |
| RUN alone | `a1_runonly`, `a2_runonly` | SEARCH, CLASS, PATHS and DESCRIBE | RUN | extra |
