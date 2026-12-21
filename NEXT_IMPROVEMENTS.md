# TranslationHUB — Next Improvements

This is the single source of truth for planned improvements that are not yet complete. Agents must read this file at the start of every task, remind the user about unchecked items, and update it when work is completed or new follow-up work is discovered.

## Backlog

- [ ] Review the versioned `app/bots/playwright_profile/` data, preserve only authentication state that must remain portable, and ignore and stop tracking transient browser cache, metrics, and session artifacts; eight such tracked files are currently missing locally while other profile files change during browser use.
- [ ] Extend `ScriptureCheckBot` to recognize and resolve Bible references.
- [ ] Translate Excel formulas embedded in Canvas content into valid target-language formulas while preserving their calculations and references.
- [ ] Implement and approve Microsoft PowerPoint (`.pptx`) translation and repackaging.
- [ ] Implement localized image-file translation for JPG, PNG, GIF, and SVG assets; inline alt-text translation already exists.
- [ ] Migrate the translation bots from the deprecated `google.generativeai` SDK to `google.genai`, preserving and verifying the existing retry, validation, and successful-call tracking behavior.
- [ ] Exclude URLs and filesystem paths from Office/XML translation batches and unchanged-English validation so protected locator values do not emit BeautifulSoup warnings or falsely fail DOCX/XLSX translation.
- [ ] Protect platform-defined code identifiers such as MongoDB's `_id` during GitHub variable analysis so they are emitted as explicit no-op mappings and never require manual page recovery.
- [ ] Populate and approve `FRA` entries in `Glossary/glossary.json` so French translations receive the same curated terminology constraints as Portuguese and Spanish; the French runtime currently falls back to its approved agent prompts when no French glossary value exists.
- [ ] Populate and approve native Spanish and French translation columns in the Global Software Development Markdown glossary so CSE agents can use curated target-language values instead of deriving equivalents from labeled PT-BR references.
- [ ] Add a `Continue Previous Process` button that saves durable progress checkpoints during long-running workflows and safely resumes the most recent incomplete process from its last verified stopping point after the user leaves or closes the HUB.
- [ ] Surface source-course Canvas references during IMSCC link processing. The `instructure.com/api/` ignore rule silently drops `data-api-endpoint` URLs that still point at the source course ID, so stale cross-course references survive into the translated package without appearing in any report.
- [ ] Reconcile PTBR IMSCC auto-localization for BYUI-CSE GitHub Pages links with versioned source repositories (for example, `-course-v2`) and the actual translated Pages destination so supported CSE links do not prompt page-by-page or generate guessed invalid URLs.
- [ ] Add a safe multi-computer auto-update flow controlled by the public master Git repository. Provide an `Update Translation HUB` interface button (no separate batch file) that pulls `main`, shows update status in the HUB, and automatically restarts the application after a successful update. Send newly added links to the shared mapping database immediately after the user completes the link-mapping flow. When one English link has conflicting Portuguese links, show every candidate in that flow with a copy button and single-select checkbox, require exactly one selection, and permanently save the selected link as the correct mapping without losing unrelated mappings.
- [ ] Rework IMSCC translation-review reporting and dry-run inventories to group metadata and duplicate package members with their substantive logical-page counterparts, show an explicit exclusion reason instead of a misleading Yes/No flag, and omit W07 template-protected files from PT-BR translation candidates.
- [ ] Extend `CanvasTranslationIdReconciler` to discover, write, and verify Canvas New Quizzes (`is_quiz_lti_assignment`) through the New Quizzes REST API (`/api/quiz/v1/courses/:id/quizzes/:assignment_id`) alongside Classic Quizzes.
- [ ] Extend `CanvasQuestionBankRenamer` to disambiguate duplicate-titled or case-only-variant Classic Question Banks (such as multiple `Unfiled Questions` / `Unfiled questions` banks) by live bank ID, question count, and question content instead of blocking on normalized-name collisions.
- [ ] Implement the stable Translation ID lifecycle documented in `TRANSLATION_ID_IMPLEMENTATION_PLAN.md`: complete logical-item inventory, one language-neutral EN/PTBR/SPA/FRA registry, pre-link English-master REST registration, Canvas display-filename IDs, post-Gemini package embedding, post-import target reconciliation, one-row-per-ID auditing, and credential-safe source/target Playwright Question Bank verification and renaming for new translations.
  - Implementation is complete and all 272 repository tests pass as of 2026-11-23. Keep this open until the disposable Canvas staging-course verification succeeds and production write mode is approved.
  - Rubric package embedding and Canvas API reconciliation were implemented on 2026-11-30. Verified a title-only API rename on a disposable rubric and then added IDs to all eight rubrics in designated course 443308. Read-back confirmed unchanged criteria, ratings, points, and associations, and all seven linked assignments retained their grading settings. Production rollout remains separate from this course-specific verification.
  - Automatic ID generation and non-blocking Canvas reconciliation were verified with 282 repository tests and 15 subtests on 2026-11-30. Use the automatic Hub workflow for disposable-course verification.
  - Fixed false Canvas REST verification failures reproduced from course 443308's discussion and its target syllabus. Verified both saved Canvas responses, item-level failure isolation, target import matching, and 286 repository tests on 2026-11-30.
  - On 2026-12-07, pages, quiz instructions, and syllabi switched to an outer div ID in the package and Canvas REST writers. Verified all 16 applicable items in a temporary GS170 export and simulated Canvas migration and read-back.
  - [x] Recognize the saved Canvas HTML ID on subsequent runs. On 2026-12-16, a fresh Canvas API read verified all 114 writes in ACCTG180 English master 21537. Canvas removed the space after `TranslationID:` on 7 pages, 34 quizzes, and the syllabus. On 2026-12-17, the updated Hub verified all 42 against Canvas and regression tests checked placement and content.
  - On 2026-12-17, a course-specific approved run added IDs to all eight rubric titles in ACCTG180 English master 21537. Fresh API reads verified the titles, rubric criteria, ratings, points, associations, and grading settings on all seven linked assignments.
  - [x] Register eligible English rubric and question bank IDs before link mapping for every new IMSCC course. Completed 2026-12-17. The Hub supports BYU-I sign-in and the global account link, checks each bank's edit control (including Unfiled Questions), reloads saved titles, and verifies linked assignment grading data on rubric writes. The ACCTG180 read-only rerun recognized 122 REST items and all 27 banks. All 295 tests and 30 subtests passed. Post-import target rubric rollout remains open.

## Needs user details before implementation

- [ ] Update the special Setup Notes page flow so specified parts of its text remain dark red.
  - Do not implement until the user identifies the exact text segments and provides the required color/style rules.
- [ ] Implement the requested changes to Sergio's flow and merge the two report models into one standardized report that matches the shared process used for everyone.
  - [x] Apply each approved `Variable PT` identifier throughout the translated GitHub repository while preserving external environment keys and platform-defined identifiers.
    - Completed 2026-11-04: The GitHub flow now inventories protected identifiers repository-wide before analysis, seeds explicit no-op mappings for Node.js/deployment/environment contracts, applies ordinary Portuguese identifiers to every supported definition and reference, reports only the value actually applied, and blocks publication on inconsistent or unsafe mappings. Verified with 48 focused GitHub/variable/architecture tests, all 171 repository tests, and an in-memory audit of the 254-row CSE340 Variables report.
  - [x] Rename the `Images and Files` tab to `Resources`, and rename its first cell from `Images` to `Resources`.
    - Completed 2026-11-09: Future GitHub reports and the recovered CSE341 report now use `Resources` for both the worksheet and title cell.
  - [x] Remove the `In U.Images` column.
    - Completed 2026-11-09: The obsolete column was removed from the GitHub resource schema and regression coverage.
  - [x] Move the `Num` column so it is the first column.
    - Completed 2026-11-09: Resource rows are numbered sequentially in the first column.
  - [x] Add `Fix Link` as an option in the `Plan` column dropdown.
    - Completed 2026-11-09: The Plan validation list now includes `Fix Link` in every generated GitHub report.
  - [x] Add `Status` as the second report column, with a `To Do` / `Done` dropdown that defaults to `To Do`.
    - Completed 2026-11-09: Every resource row defaults to `To Do`, supports `To Do` / `Done`, and uses status-specific formatting.
  - The two report models are documented in `app/App_Architecture.json`: `DashboardGenerator` serves IMSCC/EdTech and `GitHubTranslationReportGenerator` serves GitHub. The explicit GitHub resource-layout standard is complete; consolidating the two generator implementations into one cross-flow model remains part of this parent improvement.

## Completed

- [x] Add a standalone UI flow for translating up to 20 mixed current-format Word and Excel documents.
  - Completed 2026-11-18: Added the `Translate Excel or Word Documents` option for PTBR, SPA, and FRA; routed `.docx` and `.xlsx` files through the existing controller bots and API calls; preserved originals; atomically published same-named files to the HUB-root `Word and Excel Translations` folder; continued after individual failures; generated a focused batch report; and explicitly rejected `.doc`/`.xls` with conversion guidance. Duplicate output filenames and sources inside the output folder are rejected before processing. Verified with 15 focused Office/UI tests and all 230 repository tests.

- [x] Extend `XLSXTranslationBot` to translate worksheet tab names and safely update every dependent formula, defined name, chart reference, and document-property title.
  - Completed 2026-11-18: XLSX runs now send worksheet titles through the configured XML translation agent with Excel-specific constraints, enforce valid unique 31-character names, and rewrite formula, defined-name, chart, validation, hyperlink, pivot-source, and document-property references before package verification. Verified with 14 focused Office/XML tests and all 224 repository tests.

- [x] Protect spreadsheet formulas in XML/QTI translation so formula-only `mattext` values are never translated or misreported as unchanged English prose.
  - Completed 2026-11-16: The XML agent now preserves `=`-prefixed formulas before batching. Verified with focused regression coverage and the recovered W05 question bank: all four formulas remained exact, all 15 items and scoring identifiers matched the source, no untranslated English prose remained, and all 219 repository tests passed.

- [x] Preserve every question bank's English name exactly as it appears in the original export package.
  - Completed 2026-11-16: XML/QTI agents no longer submit bank-title metadata or object-bank titles for translation, and the controller restores and verifies every bank name from the selected source IMSCC before packaging. Verified all 16 bank names in the recovered Applied Spreadsheets PT-BR package with zero mismatches, plus focused coverage and all 219 repository tests.

- [x] Preserve exact IMSCC archive member paths across Windows extraction and repackaging, including colon-containing names and case-only path variants, and fail preflight when any manifest-referenced member would be missing from the final archive.
  - Completed 2026-11-16: WorkspaceManager now rebuilds source archive names, restores distinct case-only members, rejects ambiguous modified collisions, adds new workspace files, validates every manifest reference, and atomically publishes the IMSCC. Verified 13 colon-containing paths, distinct `Gateway.png` and `gateway.png`, all 223 manifest references, zero missing members, focused packaging tests, and all 219 repository tests.

- [x] Stop tracking generated artifacts already covered by `.gitignore` while preserving local copies.
  - Completed 2026-11-11: Removed all 446 tracked artifacts under `Courses to Translate/`, `Reports/`, and `edtech_workspace/` from the Git index. Verified zero target paths remain tracked, all 446 removals were isolated for commit, and all 74 target paths that existed locally before cleanup remain present and ignored.

- [x] Add the CSE-only IMSCC glossary-agent flow with an optional course-specific Markdown glossary.
  - Completed 2026-11-11: `Select Course & Translate` now asks whether the course is CSE before opening the IMSCC picker; CSE runs independent General, Global Software Development, and optional course-specific agents in low-to-high priority for PTBR, SPA, and FRA. Each agent matches the English source, sends matched translations/context plus the English and current target page to Gemini, and applies only explicit visible-text replacements. Verified the attached 227-entry WDD 430 glossary in all three language flows and all 215 repository tests.

- [x] Separate API-related instructions from general technical setup instructions in GitHub Resources reports.
  - Completed 2026-11-11: Added `Technical Setup Instruction` to the Package dropdown; defined `API Setting` as instructions that configure, expose, test, document, secure, store data for, or deploy an API; defined the new category for general tooling, repository, linting, project-setup, and workflow guidance; added model classification plus deterministic legacy fallback; and regenerated the CSE341 report with 161 API Setting and 29 Technical Setup Instruction rows. Verified all 208 repository tests.

- [x] Include public links and page-used CSS assets in GitHub Resources reports with accurate package and page-link classifications.
  - Completed 2026-11-11: GitHub report inventory now includes public hyperlinks, GitHub/GitHub Pages, Canvas destinations, and CSS images only on pages whose linked stylesheet selector uses them, while excluding internal navigation, fragments, localhost examples, unused files, and shared BYUI logo references. Regenerated the CSE341 report with 224 rows (190 API Setting, 13 External, 12 GitHub, and 9 Image) and verified all 47 GitHub tests plus all 205 repository tests.

- [x] Make GitHub embedded-code syntax validation baseline-aware and normalize standalone indentation so source-authored Python and JSON examples are not misreported as translation damage.
  - Completed 2026-11-09: Standalone Python snippets are dedented before parsing, and translated snippet errors are reported only when the corresponding source snippet parsed successfully. Verified against all four CSE 341 source-baseline failures, all 41 GitHub tests, and all 199 repository tests.

- [x] Preserve source-exact third-party product interface labels during GitHub translation, including `Database and Network Access`, without triggering unchanged-English failures.
  - Completed 2026-11-09: Approved product UI labels are excluded from translation batches and unchanged-English detection while surrounding instructional prose remains translatable. Verified against the exact CSE 341 MongoDB instruction, focused HTML bot coverage, and the full repository suite.

- [x] Restrict GitHub variable analysis and application to identifier-bearing code contexts so prose-only TXT reflection templates and ordinary English words are never treated as variables.
  - Completed 2026-11-09: TXT mappings now apply only inside explicit fenced/inline code or files with strong raw-code syntax. Verified with the failed run's 211-entry mapping across all seven CSE 341 reflection files with zero replacement-count mismatches, plus focused and full-suite tests.

- [x] Make GitHub variable-analysis retries preserve the source identifier's naming style deterministically instead of repeating invalid lower/camel-case suggestions.
  - Completed 2026-11-09: Model suggestions are normalized to the source identifier convention before validation, single-word lowercase targets are accepted as valid camelCase, and retry prompts include the prior validation error. Verified against the failed `database` and `lastName` suggestions, collision-free integration with the prior report mapping, and all 199 repository tests.

- [x] Fix GitHub HTML validation so the approved target-language `<html lang>` localization is not rejected as protected-attribute drift, with regression coverage for the normalizer-to-validator handoff.
  - Completed 2026-11-09: Root HTML language localization is driven by shared language metadata (`pt-BR` for PTBR, `es` for future SPA, and `fr` for future FRA) and excluded narrowly from generic protected-attribute equality, while nested language and other attribute changes remain blocked. Verified with all 38 GitHub tests, all 191 repository tests, and a scan of all 58 HTML files in the cancelled CSE 341 workspace with zero false structural failures.

- [x] Apply the IMSCC link-mapping and commented-link reporting flow to EdTech book translation.
  - Completed 2026-11-04: EdTech now runs the shared `LinkProcessor` against every extracted HTML file before translation and uses the same unmapped-link dialog, persistent mapping store, automatic rewrites, skip/comment behavior, logging, save-failure handling, and dedicated `Commented Links` report tab as IMSCC. The tab includes both mapped links with comments and skipped links with comments. Verified with 34 focused EdTech/report tests and all 169 repository tests.

- [x] Update the production EdTech extraction and injection flow for the current books.byui.edu TOC and editor controls.
  - Completed 2026-11-04: The Translation Hub now fetches through the live TOC, visible Edit link, HTML role button, and complete CodeMirror clipboard source; repopulation uses the current title, Save, and Close controls, refreshes stale chapter slugs with title validation, and reopens every saved page for persisted HTML/title verification. It also opens the optional current subtitle accordion during extraction, repopulation, and verification. The established Google login flow was left unchanged. Verified with 30 focused EdTech tests, the full repository suite, and the same selector sequence that completed the live 28/28 BUS115-PT recovery.

- [x] Exempt legitimate source-language bibliography citations from unchanged-English failure detection so an untranslated publication title does not fail an otherwise valid HTML translation.
  - Completed 2026-11-04: Explicitly marked bibliography/reference nodes are preserved outside HTML translation batches, while unchanged-English validation remains active for instructional content. Verified with focused bot tests, successful regeneration of the previously failed BUS115-PT Chapter 1 translation, and live save/reopen verification during the 28-page EdTech recovery.

- [x] Add an interactive recovery flow when an XML/QTI file still fails after three translation attempts (for example, `Unable to translate XML batch after 3 attempts`). Do not terminate the translation run or immediately abandon IMSCC creation. Show the failed file and error, prompt the user to translate or correct that file manually, and then offer an option to validate the corrected file and continue the remaining translation and packaging workflow.
  - Completed 2026-11-02: Isolated XML/QTI failures from hard aborts during translation retries; failed XML/QTI files retain the English source placeholder, allow IMSCC repackaging and translation to complete uninterrupted, are recorded in the Translation Review dashboard report with `Failed` status and error details, and are presented in a non-blocking recovery window with direct folder and report actions. Verified with unit and flow tests; all 163 repository tests pass.

- [x] Add a special flow for the `W07 End of Course Evaluation` assignment: fetch the approved Portuguese version from the PT template through the Canvas API instead of translating the English assignment. Every course should receive the template version; when the assignment exists in the English package, ignore that source file and replace it with the fetched version.
  - Completed 2026-11-02: Added tolerant W07 matching and live Canvas API retrieval from course 11564 assignment 816997; the PT title, description, settings, and LTI launch replace the English package files while course-specific IMSCC linkage is preserved. Verified against a disposable copy of the tracked sample and all 146 repository tests pass.
- [x] Investigate and fix why the link-mapping flow does not save user-added Portuguese external links to the database.
  - Completed 2026-11-02: Reproduced stale full-file rewrites erasing mappings from overlapping flows; user-added links now merge with the latest mapping store under a write lock, save through atomic replacement, and fail visibly on persistence errors. Regression coverage added; all 141 repository tests pass.
- [x] Implement and approve an Office XML round-trip translation flow for Microsoft Word (`.docx`) and Excel (`.xlsx`) files: convert or extract their translatable content to XML, route that XML through the translation pipeline, and rebuild each file in its original DOCX or XLSX format while preserving its structure, formatting, formulas, and other non-translatable data. Include every processed file and its outcome in the final translation report.
  - Completed 2026-11-02: Added controller-called DOCX/XLSX bots backed by the configured XML agent, protected package reconstruction and atomic replacement, Office outcome reporting, failure-report generation, architecture contracts, and round-trip coverage; all 139 repository tests pass.
- [x] Limit every XML/QTI Gemini content package to at most 600 source lines while retaining the existing 8,000-character batching target and safely splitting and reassembling oversized individual nodes.
  - Completed 2026-11-02: Verified the 600-line boundary, multiline-node reassembly, fail-closed payload guard, and all 133 repository tests.

## Watch conditions

- If bots begin using different Gemini API keys or projects, add an actionable backlog item to replace global `genai.configure()` state with per-bot client instances before enabling concurrent calls. This is not currently actionable while all bots share one key.

## Maintenance rules

- Use `[ ]` for open work and `[x]` only after the change has been implemented and verified.
- Keep entries short, actionable, and free of implementation details that belong in `app/App_Architecture.json` or a dedicated design document.
- Add a brief indented completion note with the verification date when closing an item.
- Do not delete completed items; move them to a `Completed` section so the project keeps a lightweight history.
