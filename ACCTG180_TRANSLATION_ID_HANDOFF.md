# ACCTG180 Translation ID handoff

Verified December 17, 2026. The English master has 149 verified live IDs. The Portuguese development course has eight verified assignment IDs. All eight English assignments have exactly one Portuguese counterpart in Canvas. Eight additional Portuguese assignments have no English assignment ID. [English master](https://byupw.instructure.com/courses/21537) · [Portuguese development course](https://byupw.instructure.com/courses/41304)

## Start here

Use the canonical [ACCTG180 registry](<Translation ID Registries/ACCTG180.json>) for all languages. The course exports are [ACCTG180 English](<SideQuests/Translation IDs/EN/ACCTG180.imscc>) and [ACCTG180 Portuguese](<SideQuests/Translation IDs/PT/ACCTG180-PT.imscc>). Both predate the live writes. Use them for course structure and provenance, then reread Canvas for current titles, publication state, and IDs. On another computer, obtain the registry, exports, and relevant rollback directories from the pilot workspace. These local artifacts are ignored by Git.

## What was completed in English

| Canvas item | Verified | Placement |
|---|---:|---|
| Files | 62 | Display filename |
| Quizzes | 34 | Outer HTML div in quiz instructions |
| Assignments | 8 | Final paragraph in the description |
| Pages | 7 | Outer HTML div in page content |
| Discussions | 2 | Final paragraph in the message |
| Syllabus | 1 | Outer HTML div in syllabus content |
| Rubrics | 8 | Rubric title suffix |
| Classic question banks | 27 | Bank title suffix, including Unfiled Questions |

The English registry inventories 223 logical items. The other 74 are modules, module headers, external URLs, assignment groups, grading standards, and course or package metadata. The Hub tracks these types in the registry. A read-only rerun recognized all 122 REST-managed IDs and all 27 bank IDs. Canvas removed the space after `TranslationID:` in 42 outer div IDs. The updated Hub recognizes the saved form and checks the surrounding HTML. [Original REST read-back](<Translation ID Rollbacks/ACCTG180-source-register-EN-20261216-145338-566130/read-back-audit.json>)

The rubric run verified criteria, ratings, points, and associations before and after title updates. The seven linked assignments retained their grading settings. The question-bank run used each row's side edit button and verified the titles after reloading. Canvas bank 140478 exposed an enabled edit control for Unfiled Questions and now carries `ACCTG180-QB-027`. [Rubric verification](<Translation ID Rollbacks/ACCTG180-rubric-verification-20261217-133928-804358/verification.json>) · [Final 27-bank read-back](<Translation ID Rollbacks/ACCTG180-question-banks-source-register-EN-20261217-134923-258989/read-back-audit.json>)

## Portuguese assignment crosswalk

The comparison used the Hub's logical `Assignment` type. Canvas also returns quizzes from its assignments endpoint. The Hub gives those separate `QZ` IDs. Each match below had the corresponding weekly module, assignment purpose, points, and submission type in the exports and live courses. A fresh Canvas read confirmed each ID appeared on exactly one Portuguese assignment, its description matched the expected edit, and its grading and submission settings matched the pre-write values. [Portuguese write and read-back records](<Translation ID Rollbacks/ACCTG180-target-reconcile-PTBR-20261217-140053-024643/final-results.json>)

| Translation ID | English assignment | Portuguese assignment | Points |
|---|---|---|---:|
| ACCTG180-AS-001 | [W01 Case Study](https://byupw.instructure.com/courses/21537/assignments/469727) | [S01 Estudo de Caso](https://byupw.instructure.com/courses/41304/assignments/754212) | 50 |
| ACCTG180-AS-002 | [W02 Case Study](https://byupw.instructure.com/courses/21537/assignments/318939) | [S02 Estudo de Caso](https://byupw.instructure.com/courses/41304/assignments/754256) | 50 |
| ACCTG180-AS-003 | [W03 Case Study](https://byupw.instructure.com/courses/21537/assignments/417898) | [S03 Estudo de Caso](https://byupw.instructure.com/courses/41304/assignments/754264) | 50 |
| ACCTG180-AS-004 | [W04 Case Study](https://byupw.instructure.com/courses/21537/assignments/417899) | [S04 Estudo de Caso](https://byupw.instructure.com/courses/41304/assignments/754270) | 50 |
| ACCTG180-AS-005 | [W05 Case Study](https://byupw.instructure.com/courses/21537/assignments/417900) | [S05 Estudo de Caso](https://byupw.instructure.com/courses/41304/assignments/754276) | 50 |
| ACCTG180-AS-006 | [W06 Case Study](https://byupw.instructure.com/courses/21537/assignments/417901) | [S06 Estudo de Caso](https://byupw.instructure.com/courses/41304/assignments/754282) | 50 |
| ACCTG180-AS-007 | [W07 End-of-Course Evaluation](https://byupw.instructure.com/courses/21537/assignments/318946) | [S07 Avaliação de Final da Disciplina](https://byupw.instructure.com/courses/41304/assignments/754284) | 1 |
| ACCTG180-AS-008 | [W07 Final Exam](https://byupw.instructure.com/courses/21537/assignments/417902) | [S07 Prova Final](https://byupw.instructure.com/courses/41304/assignments/754285) | 100 |

### Eight Portuguese-only records

- Seven zero-point upload assignments are named `S01` through `S07 Tarefa: [Add Title]`. None appeared in a course module. Their Canvas IDs in week order are **617716, 617717, 617719, 617720, 617721, 617722, 617724**. The live course showed S01 as published and S02–S07 as unpublished. Their descriptions remained unchanged.
- [S07 Avaliação de Final de Curso, 617723](https://byupw.instructure.com/courses/41304/assignments/617723) is also published and launches an external tool for one point. It has English survey instructions and no module placement. The matched evaluation, 754284, has Portuguese instructions and occupies position 4 in Semana 07, corresponding to position 4 in English Week 07. Only 754284 received `ACCTG180-AS-007`.

## How to continue

1. Read the repository instructions and `NEXT_IMPROVEMENTS.md`. Confirm the authorized course, language, and item types. Read `course_settings/context.xml` and `course_settings/course_settings.xml` from each export. Verify Canvas host, course ID, title, and course code against a live GET. English is 21537 and Portuguese is 41304 for this pair.
2. For a new English IMSCC translation use the Hub's normal course flow. It builds or reuses the language-neutral registry and registers eligible English items before link mapping. Canvas writes use `TRANSLATION_ID_LIVE_WRITES_ENABLED`. For an English-only backfill, use the Hub's registry builder and source registration for the selected course. Reuse its established prefix and registry. The English registration work does not require running Gemini or importing a package. [Hub controller](app/controller.py)
3. For English banks, use the dedicated Hub browser profile. The verified sign-in sequence is the [BYU-I login](https://byui.instructure.com/login/canvas), the exact [success page](https://byui.instructure.com/?login_success=1), then the [BYU-I global account link](https://byui.instructure.com/accounts/270930000000000139). Let Canvas redirect to BYU-PW account 139 before opening the course and its Question Banks page. Check the live row's edit button for every bank, including Unfiled Questions. Verify the exact title and numeric bank ID after reload. [Bank renamer](app/core/canvas_question_bank_renamer.py)
4. For an existing translated course, compare export assignments and module metadata with both live inventories. Paginate the assignments, modules, and module items. Use week, assignment purpose, points, submission type, linked rubric or launch behavior, and module placement to establish each pair. Titles and Canvas content IDs differ across languages. Record EN-only, PT-only, ambiguous, and conflicting rows separately. A matching translation of the title alone is insufficient when candidates compete.
5. For a scoped PT write, load a working registry containing the approved English items and their existing IDs. Set each verified Portuguese counterpart's local title in its working `PTBR` instance. Use `CanvasTranslationIdReconciler` with the explicit target URL, `PTBR`, and `target-reconcile`. Inspect `plan()` against the crosswalk. Check each proposed live ID and endpoint, existing markers across the course, and the proposed payload. For assignments, the only writable field should be `assignment[description]`. Apply verified matches, retaining the Hub's before-values and rollback records. [Canvas reconciler](app/core/canvas_translation_id_reconciler.py)
6. Reread Canvas independently. Check exact marker uniqueness, expected HTML, unchanged grading and submission settings, and the excluded records. Merge only verified `PTBR` instances back into the **full** canonical registry with the actual target course, content ID, module item ID, title, and URL. Preserve every unrelated registry row and language. If a run was interrupted, inspect the rollback evidence and reread the live objects before retrying.

**Resume point.** Portuguese assignments are complete. Other Portuguese content types have not been reconciled in this pilot. The assignment endpoint listed 35 Portuguese quiz-backed rows and 34 English ones. Those counts do not identify which quizzes correspond. If Portuguese quizzes are requested next, start a separate `QZ` comparison. Production target rubric writes still have their own staging restriction. [Project backlog](NEXT_IMPROVEMENTS.md)
