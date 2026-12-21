# TranslationHUB process map

[Open the interactive, offline process map](./TranslationHUB_Flow_Final.html). Each section below contains its editable Mermaid diagram. Diamonds mark decisions. Rounded endpoints show what the operator receives or where a run stops.

## Hub overview

Choose a workflow after the desktop app checks its required configuration. Canvas, Office and EdTech support Portuguese (PTBR), Spanish (SPA) and French (FRA). GitHub textbook translation currently runs in PTBR.

```mermaid
flowchart LR
    hub["Open TranslationHUB<br/>Complete required setup"]
    hub --> canvas["Canvas course"] --> package(["Localized IMSCC + dashboard"])
    hub --> office["Word and Excel"] --> documents(["Translated files + batch report"])
    hub --> edtech["EdTech book"] --> book(["Verified chapters in target shell"])
    hub --> github["GitHub textbook"] --> site(["Personal repository + Pages + report"])
    hub --> update["HUB update"] --> install(["Update status or restarted HUB"])
```

Implementation references include the [desktop workflows](./app/main_ui.py), [translation controller](./app/controller.py), [GitHub controller](./app/github_translation_controller.py) and [architecture contracts](./app/App_Architecture.json).

## Canvas course

Start with the English IMSCC export. Select the target language, declare whether the course is CSE, and optionally supply a course glossary. Enter both Canvas master URLs. If the English URL disagrees with the export, the operator decides whether to use the entered course.

```mermaid
flowchart TD
    input["Select course and both Canvas masters"] --> prep["Check source groups and prepare workspace<br/>Apply applicable PTBR W07 and Attention Messaging templates"]
    prep --> ids["Inventory logical items and assign stable IDs<br/>Check English Canvas and embed initial IDs except rubrics"]
    ids --> links["Collect files and resolve links"] --> work["Translate eligible files concurrently<br/>Retry failures one at a time"]
    work --> gate{"Failures after retry?"}
    gate -->|Other file types failed| stop(["Stop before packaging"])
    gate -->|Only XML or QTI failed| review["Retain English placeholders<br/>Flag files for manual correction"]
    gate -->|None| finalize
    review --> finalize["Restore bank titles and W07 references<br/>Embed and validate final IDs including rubrics"]
    finalize --> pack["Check archive paths and manifest references<br/>Build localized IMSCC and write dashboard"]
    pack --> imported{"Operator confirms Canvas import is complete?"}
    imported -->|Yes| target["Reconcile target IDs and refresh dashboard<br/>Migrate group sets and groups if present"]
    imported -->|Defer| checklist
    target --> checklist(["Post-import checklist and dashboard review"])
```

The localized package is written to `Courses to Translate/` and the dashboard to `Reports/`. After import, the operator sets the course language, checks rubric and gradebook settings, reviews the Setup Page and tutoring link, and follows up on flagged items.

### Translation IDs

Every new Canvas translation uses one registry for English, Portuguese, Spanish and French. The HUB checks the English course before link mapping and the target course after confirmed import. Each reconciliation uses the following flow.

```mermaid
flowchart TD
    registry["Load logical items and stable IDs for selected course and language"]
    registry --> rest["Inspect Canvas items via REST"]
    registry --> banks["Inspect Classic Question Banks via saved browser session"]
    rest --> match{"Item status and write eligibility?"}
    banks --> match
    match -->|Already correct| verified["Record verified presence"]
    match -->|Missing ID on eligible unique match| live{"Installation allows writes?"}
    match -->|Conflict, unavailable or ambiguous| review["Record evidence for review"]
    live -->|No| audit["Record audit-only result"]
    live -->|Yes| write["Save rollback evidence, apply eligible change<br/>and verify by reading back"]
    write -->|Verified| verified
    write -->|Failure| review
    verified --> save(["Save registry evidence for the Translation IDs sheet"])
    review --> save
    audit --> save
```

Canvas reconciliation errors are recorded independently of package generation. English rubric registration verifies scoring, associations, and linked assignment settings. Post-import target rubric writes require an allowed staging course. The package embeds IDs in supported content, including outer divs for pages, quiz instructions and syllabi. Canvas Files use display filenames.

### Shared link mapping

Canvas packages and newly extracted EdTech chapters use this step before translation. The link workbook records mapped URLs, skips and operator comments. The focused [IMSCC link mapping diagram](./IMSCC_Link_Mapping_Flow.html) shows individual URL rules.

```mermaid
flowchart TD
    url["Read next URL in file and page context"] --> ignored{"Ignored domain or Canvas file?"}
    ignored -->|Yes| keep["Keep original reference"]
    ignored -->|No| normal["Normalize Google links and unwrap redirects"]
    normal --> route{"Which rule applies?"}
    route -->|Obsolete tool| flag["Keep URL and flag source course for repair"]
    route -->|Eligible automatic rule| auto["Apply localized scripture or supported CSE Pages URL"]
    route -->|Other URL| lookup["Check saved mapping for target language"]
    lookup --> known{"Existing target or prior skip?"}
    known -->|Mapped| replace["Substitute saved target URL"]
    known -->|Already localized or skipped| keep
    known -->|New URL| prompt{"Operator supplies a target?"}
    prompt -->|Yes| save["Merge mapping into local JSON store atomically"]
    save -->|Saved| replace
    save -->|Save failed| stop(["Stop link processing and report error"])
    prompt -->|Skip| skip["Keep original and remember skip for this run"]
    skip --> log["Record link action and optional comment"]
    replace --> log
    log --> next(["Continue scanning"])
    auto --> next
    keep --> next
    flag --> next
```

### File translation

During a Canvas run, the controller dispatches by format and runs up to three file workers. The same HTML path handles EdTech chapters. Setup Notes use bilingual table cells, Teaching Notes and EdTech chapters use chunked HTML, and Office documents use their package-specific bots.

```mermaid
flowchart TD
    file["Inspect file and applicable special rules"] --> route{"File handling"}
    route -->|Template, unsupported or already translated| skip(["Keep content and log action"])
    route -->|DOCX or XLSX| office["Translate eligible Office XML and verify rebuilt package"]
    route -->|HTML, XML, QTI or text| terms["Find relevant glossary terms and scripture references"]
    terms --> bot["Translate with format-specific Gemini agent<br/>Protect structure and retry invalid responses"]
    bot --> post["Apply page rules and eligible CSE glossary passes<br/>General, global software, then optional course terms"]
    post --> validate["Rewrite applicable links, validate and save"]
    office --> record(["Record file outcome for reporting"])
    validate --> record
```

### XML and QTI recovery

After a Canvas run flags XML/QTI placeholders, the review notice links to the file location and report. The separate recovery utility uses the current translation log, so its input must still describe the affected run.

```mermaid
flowchart TD
    notice["Review failed files in the Canvas dashboard"] --> action{"Recovery path?"}
    action -->|Manual review| manual(["Open affected file and report for correction"])
    action -->|Run recovery utility| log["Read unresolved XML and QTI failures from translation log"]
    log --> usable{"Failed paths identify a workspace and language?"}
    usable -->|No| stop(["Show log or workspace status and exit"])
    usable -->|Yes| retry["Initialize controller for recovered workspace<br/>Retry listed files that exist and report missing paths"]
    retry -->|Processing completes| package(["Recompress workspace as IMSCC"])
    retry -->|Processing raises an error| failure(["Stop recovery"])
```

## Word and Excel

Select 1–20 current-format documents. Word and Excel share an XML translation engine with Canvas, but this standalone batch publishes each successful file independently.

```mermaid
flowchart TD
    pick["Choose target language and files"] --> valid{"Supported formats, unique filenames<br/>and sources outside output folder?"}
    valid -->|No| error(["Show selection error or legacy conversion guidance"])
    valid -->|Yes| copy["Copy next source into a temporary output file"]
    copy --> type{"Document format?"}
    type -->|DOCX| word["Translate Word text in Office XML parts"]
    type -->|XLSX| excel["Translate cell text and tab names<br/>Update dependent sheet references"]
    word --> rebuild["Rebuild the document package and verify its structure"]
    excel --> rebuild
    rebuild --> check{"Package processing and validation succeeded?"}
    check -->|Yes, including no translatable text| publish["Atomically publish under original filename"]
    check -->|No| failed["Record error and preserve any earlier output"]
    publish --> more{"Another file?"}
    failed --> more
    more -->|Yes| copy
    more -->|No| report(["Batch workbook and translated, skipped, failed counts"])
```

Published files are in `Word and Excel Translations/`. The batch workbook in `Reports/` records the outcome for each source document.

## EdTech book

The operator prepares a target-language shell containing the copied English book and enters that shell’s URL. Extraction and injection both use the target shell. The saved page mapping lets the HUB resume injection for that exact book.

```mermaid
flowchart TD
    shell["Confirm prepared shell and target language"] --> resume{"Complete verified translation<br/>for this exact shell URL?"}
    resume -->|Yes| inject
    resume -->|No| extract["Open table of contents in the browser<br/>Extract chapter HTML, titles and optional subtitles"]
    extract --> found{"Any pages extracted?"}
    found -->|No| abort(["Stop extraction"])
    found -->|Yes| map["Reset translation output and save page mapping"]
    map --> links["Apply URL rules and saved language mappings<br/>For new links, ask for a translation or skip"]
    links -->|Mapping save fails| linkError(["Stop link processing and report error"])
    links -->|Links processed| translate["Translate chapter HTML in chunks with glossary and scripture context<br/>Validate pages, retry failures and write Excel report"]
    translate --> ready{"Any successful pages?"}
    ready -->|No| finish
    ready -->|Yes| inject["Open each eligible chapter in the shell editor<br/>Write translated HTML, title and optional subtitle"]
    inject --> verify{"Saved chapter matches on reopen?"}
    verify -->|No| stop(["Stop injection and log verification failure"])
    verify -->|Yes| next{"Another eligible chapter?"}
    next -->|Yes| inject
    next -->|No| finish(["Show post-translation checklist"])
```

Failed translations stay out of injection. The workspace keeps the raw HTML, translated pages and `edtech_mapping.json`. A fresh translation writes the book report to `Reports/`.

For individual URL decisions, see the [shared link mapping diagram](#shared-link-mapping) used by Canvas and EdTech.

## GitHub textbook

Choose a repository or Pages URL, optionally supply a source branch and course glossary, then confirm publication to a new public repository in the authenticated personal account. The English repository is read-only throughout the run.

```mermaid
flowchart TD
    select["Confirm PTBR run and GitHub destination"] --> clone["Check account and source owner<br/>Clone source branch and locate Pages content"]
    clone --> scan["Inventory files and prepare a separate translated tree"]
    scan --> prose["Translate HTML, Markdown and text with glossary guidance<br/>Retry failed files sequentially"]
    prose --> normalize["Normalize titles and internal link text<br/>Recheck page structure"]
    normalize --> vars["Identify protected names and analyze code identifiers<br/>Classify API and technical setup instructions"]
    vars --> apply["Apply consistent variable mappings across the tree<br/>Check syntax and replacement counts"]
    apply --> inventory["Validate repository and resources<br/>Write review, variables and resources workbook"]
    inventory --> gate{"Any translation or validation failures?"}
    gate -->|Yes| blocked(["Keep workspace and failure report for review"])
    gate -->|No| push["Create numbered personal repository<br/>Push translated tree to main and configure Pages"]
    push --> result(["Repository URL, Pages URL and Excel report"])
```

## HUB update

The updater checks the configured GitHub remote and the local checkout before installing an update. The status is shown inside the HUB.

```mermaid
flowchart TD
    start["Choose Update Translation HUB"] --> valid{"Git checkout, expected remote owner<br/>and main branch?"}
    valid -->|No| blocked(["Show update error"])
    valid -->|Yes| fetch["Fetch origin/main"]
    fetch --> current{"Already at fetched revision?"}
    current -->|Yes| done(["Show up-to-date status"])
    current -->|No| safe{"Clean tracked files and<br/>fast-forward possible?"}
    safe -->|No| blocked
    safe -->|Yes| pull["Pull fast-forward only"]
    pull --> verify{"Installed revision matches fetched commit?"}
    verify -->|No| blocked
    verify -->|Yes| restart(["Restart the updated desktop app"])
```
