import shutil
import sys
import unittest
import uuid
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch


APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# pyrefly: ignore[missing-import]
from core.canvas_translation_id_reconciler import (  # noqa: E402
    APPROVAL_PHRASE,
    CanvasTranslationIdError,
    CanvasTranslationIdReconciler,
    format_canvas_filename,
    trusted_canvas_domain_aliases,
)
# pyrefly: ignore[missing-import]
from core.html_translation_ids import with_content_div  # noqa: E402
# pyrefly: ignore[missing-import]
from core.translation_id_registry import (  # noqa: E402
    LANGUAGES,
    TranslationIdRegistry,
    empty_language_instance,
)


def registry_item(translation_id, item_type, title, stable_key, **extra):
    item = {
        "translation_id": translation_id,
        "short_id": translation_id.split("-", 1)[1],
        "item_type": item_type,
        "source_title": title,
        "stable_key": stable_key,
        "package_paths": [],
        "placement": "registry_only",
        "retired": False,
        "instances": {language: empty_language_instance(language) for language in LANGUAGES},
    }
    item["instances"]["EN"]["title"] = title
    item.update(extra)
    return item


class FakeResponse:
    def __init__(self, payload, status_code=200, links=None):
        self.payload = payload
        self.status_code = status_code
        self.links = links or {}

    def json(self):
        return self.payload


class CanvasTranslationIdReconcilerTests(unittest.TestCase):
    def setUp(self):
        self.rollback_root = Path.cwd() / "tests" / f"_translation_id_rollback_{uuid.uuid4().hex}"
        self.registry = TranslationIdRegistry(
            "GS170",
            "123",
            [
                registry_item(
                    "GS170-PG-001",
                    "Page",
                    "Teaching Notes",
                    "manifest:page-1",
                    package_paths=["wiki_content/teaching-notes.html"],
                    placement="html_body_end",
                ),
                registry_item(
                    "GS170-FI-001",
                    "File",
                    "Study Guide.docx",
                    "manifest:file-1",
                    placement="canvas_display_filename",
                ),
                registry_item(
                    "GS170-MO-001",
                    "Module Header",
                    "Midweek",
                    "module-item:header-1",
                    placement="module_meta_audit",
                ),
            ],
        )

    def tearDown(self):
        shutil.rmtree(self.rollback_root, ignore_errors=True)

    def reconciler(self, request_func=None, mode="source-register", language="EN"):
        return CanvasTranslationIdReconciler(
            self.registry,
            "https://canvas.test/courses/123" if mode == "source-register" else "https://canvas.test/courses/456",
            language,
            mode,
            token="secret-token",
            api_url="https://canvas.test",
            request_func=request_func,
            rollback_root=self.rollback_root,
        )

    def test_selected_instructure_alias_is_authoritative_api_origin(self):
        reconciler = CanvasTranslationIdReconciler(
            self.registry,
            "https://byui.instructure.com/courses/123",
            "EN",
            "source-register",
            token="secret-token",
            api_url="https://byupw.instructure.com",
            rollback_root=self.rollback_root,
        )

        self.assertTrue(
            trusted_canvas_domain_aliases(
                "byupw.instructure.com",
                "byui.instructure.com",
            )
        )
        self.assertEqual(reconciler.api_origin, "https://byui.instructure.com")

    def test_unrelated_configured_domain_mismatch_is_rejected(self):
        with self.assertRaisesRegex(
            CanvasTranslationIdError,
            "not trusted Instructure aliases",
        ):
            CanvasTranslationIdReconciler(
                self.registry,
                "https://canvas.other.edu/courses/123",
                "EN",
                "source-register",
                token="secret-token",
                api_url="https://byupw.instructure.com",
                rollback_root=self.rollback_root,
            )

    def inventory(self, page_body="<p>Notes</p>", filename="Study Guide.docx"):
        return {
            "Course": [{"id": 123, "name": "GS 170", "syllabus_body": ""}],
            "Page": [{
                "page_id": 11,
                "url": "teaching-notes",
                "title": "Teaching Notes",
                "body": page_body,
                "html_url": "https://canvas.test/courses/123/pages/teaching-notes",
            }],
            "Assignment": [],
            "Quiz": [],
            "Discussion": [],
            "Announcement": [],
            "File": [{
                "id": 22,
                "display_name": filename,
                "filename": filename,
                "folder_id": 9,
                "url": "https://canvas.test/files/22/download",
            }],
            "Module": [{
                "id": 3,
                "items": [{"id": 33, "title": "Teaching Notes", "type": "Page"}],
            }],
        }

    def test_dry_run_classifies_missing_without_writes(self):
        reconciler = self.reconciler()
        plan = reconciler.plan(self.inventory())
        changes = {change["translation_id"]: change for change in plan["changes"]}

        self.assertEqual(changes["GS170-PG-001"]["status"], "Missing")
        self.assertEqual(
            changes["GS170-PG-001"]["proposed_value"],
            '<div id="TranslationID: GS170-PG-001"><p>Notes</p></div>',
        )
        self.assertEqual(changes["GS170-FI-001"]["status"], "Missing")
        self.assertEqual(
            changes["GS170-FI-001"]["proposed_value"],
            "Study Guide [GS170-FI-001].docx",
        )
        self.assertEqual(changes["GS170-MO-001"]["status"], "Not API Managed")
        self.assertEqual(plan["summary"], {"Missing": 2, "Not API Managed": 1})

    def test_dry_run_is_idempotent_and_detects_conflicts(self):
        correct = self.inventory(
            page_body='<div id="TranslationID: GS170-PG-001"><p>Notes</p></div>',
            filename="Study Guide [GS170-FI-001].docx",
        )
        plan = self.reconciler().plan(correct)
        statuses = {change["translation_id"]: change["status"] for change in plan["changes"]}
        self.assertEqual(statuses["GS170-PG-001"], "Correct")
        self.assertEqual(statuses["GS170-FI-001"], "Correct")

        conflict = self.inventory(page_body="TranslationID: GS170-PG-999")
        plan = self.reconciler().plan(conflict)
        page = next(change for change in plan["changes"] if change["item_type"] == "Page")
        self.assertEqual(page["status"], "Conflict")

    def test_title_matching_treats_export_underscore_as_canvas_colon(self):
        self.assertEqual(
            CanvasTranslationIdReconciler._normalize_title(
                "W01 Quiz_ Syllabus Clock.PNG"
            ),
            CanvasTranslationIdReconciler._normalize_title(
                "W01 Quiz: Syllabus Clock.PNG"
            ),
        )

    def test_html_item_payloads_migrate_legacy_markers_and_verify_placement(self):
        inventory = self.inventory()
        for mode, language in (("source-register", "EN"), ("target-reconcile", "PTBR")):
            for kind, code, api_field in (
                ("Quiz", "QZ", "quiz[description]"),
                ("Syllabus", "SY", "course[syllabus_body]"),
                ("Assignment", "AS", "assignment[description]"),
                ("Discussion", "DI", "message"),
                ("Announcement", "AN", "message"),
            ):
                with self.subTest(mode=mode, kind=kind):
                    tid = f"GS170-{code}-004"
                    entry = registry_item(tid, kind, "Instructions", "instructions")
                    self.registry = TranslationIdRegistry("GS170", "123", [entry])
                    original = '<div class="byui gs170"><ul><li>Read</li></ul></div>'
                    legacy = original + f"<p>TranslationID: {tid}</p>"
                    expected = original.replace("<div ", f'<div id="TranslationID: {tid}" ')
                    title = "Instructions" if language == "EN" else "Consignes"
                    inventory["Quiz"] = [{"id": 10, "title": title, "description": legacy}]
                    inventory["Assignment"] = [{"id": 11, "name": title, "description": legacy}]
                    inventory["Discussion"] = [{"id": 12, "title": title, "message": legacy, "is_announcement": False}]
                    inventory["Announcement"] = [{"id": 13, "title": title, "message": legacy, "is_announcement": True}]
                    inventory["Course"][0]["syllabus_body"] = legacy
                    reconciler = self.reconciler(mode=mode, language=language)
                    change = reconciler.plan(inventory)["changes"][0]
                    self.assertEqual(change["status"], "Missing")
                    self.assertEqual(change["payload"], {api_field: expected})
                    self.assertEqual(change["rollback_payload"], {api_field: legacy})
                    verify = reconciler._is_verified_value
                    self.assertTrue(verify(kind, tid, expected, expected))
                    self.assertTrue(verify(kind, tid, expected.replace("TranslationID: ", "TranslationID:"), expected))
                    for wrong in (original, legacy, expected + f"<p>TranslationID: {tid}</p>",
                                  expected.replace("<div", "<section").replace("</div>", "</section>")):
                        self.assertFalse(verify(kind, tid, wrong, wrong))

    def test_repeat_run_recognizes_canvas_div_and_case_variant_file_ids(self):
        tid = "GS170-PG-001"
        saved = f'<div id="TranslationID:{tid}"><p>Notes</p></div>'
        expected = saved.replace("TranslationID:", "TranslationID: ")
        inventory = self.inventory(page_body=saved, filename="Study Guide [GS170-FI-001].docx")
        inventory["File"].append({"id": 23, "display_name": "study guide [GS170-FI-002].docx"})
        rec = self.reconciler()
        changes = rec.plan(inventory)["changes"]
        self.assertEqual([row["status"] for row in changes[:2]], ["Correct", "Correct"])
        self.assertTrue(rec._is_verified_value("Page", tid, saved, expected))
        self.assertFalse(rec._is_verified_value("Page", tid, saved.replace("Notes", "Different"), expected))

    def test_multiple_or_conflicting_div_ids_block_page_write(self):
        for content in ('<div id="TranslationID: GS170-PG-002">Other</div>',
                        '<div id="TranslationID: GS170-PG-001">Text</div><p>TranslationID: GS170-PG-001</p>'):
            page = self.reconciler().plan(self.inventory(page_body=content))["changes"][0]
            self.assertEqual(page["status"], "Conflict")

    def test_assignment_discussions_are_added_to_discussion_inventory(self):
        responses = {
            "/api/v1/courses/123": {"id": 123},
            "/api/v1/courses/123/permissions": {
                "manage_wiki_update": True,
                "manage_files_edit": True,
            },
            "/api/v1/courses/123/pages": [],
            "/api/v1/courses/123/assignments": [{
                "id": 50,
                "name": "W01 Share",
                "discussion_topic": {
                    "id": 70,
                    "title": "W01 Share",
                    "message": "Discuss",
                },
            }],
            "/api/v1/courses/123/quizzes": [],
            "/api/v1/courses/123/discussion_topics": [],
            "/api/v1/courses/123/files": [],
            "/api/v1/courses/123/modules": [],
        }

        def request(method, url, **kwargs):
            path = url.split("canvas.test", 1)[1]
            return FakeResponse(responses[path])

        inventory = self.reconciler(request_func=request).discover()

        self.assertEqual(len(inventory["Discussion"]), 1)
        self.assertEqual(inventory["Discussion"][0]["id"], 70)
        self.assertEqual(inventory["Discussion"][0]["assignment_id"], 50)

    def test_file_collision_blocks_rename(self):
        inventory = self.inventory()
        inventory["File"].append({
            "id": 23,
            "display_name": "Study Guide [GS170-FI-001].docx",
            "folder_id": 9,
        })
        plan = self.reconciler().plan(inventory)
        file_change = next(change for change in plan["changes"] if change["item_type"] == "File")
        self.assertEqual(file_change["status"], "Conflict")
        self.assertIn("collide", file_change["detail"])

    def test_apply_requires_exact_approval_and_verifies_each_write(self):
        live_page = self.inventory()["Page"][0]
        live_file = self.inventory()["File"][0]

        def request(method, url, **kwargs):
            if method == "PUT" and "/pages/" in url:
                live_page["body"] = kwargs["data"]["wiki_page[body]"]
                return FakeResponse(dict(live_page))
            if method == "GET" and "/pages/" in url:
                return FakeResponse(dict(live_page))
            if method == "PUT" and "/files/" in url:
                live_file["display_name"] = kwargs["data"]["name"]
                live_file["filename"] = kwargs["data"]["name"]
                return FakeResponse(dict(live_file))
            if method == "GET" and "/files/" in url:
                return FakeResponse(dict(live_file))
            raise AssertionError((method, url, kwargs))

        reconciler = self.reconciler(request_func=request)
        plan = reconciler.plan(self.inventory())
        with self.assertRaisesRegex(CanvasTranslationIdError, "exact approval phrase"):
            reconciler.apply(plan, "yes")

        result = reconciler.apply(plan, APPROVAL_PHRASE)
        self.assertTrue(Path(result["rollback_directory"]).is_dir())
        self.assertEqual(live_page["body"].count("TranslationID:"), 1)
        self.assertEqual(live_file["display_name"], "Study Guide [GS170-FI-001].docx")
        self.assertTrue((Path(result["rollback_directory"]) / "registry-before.json").is_file())
        self.assertTrue((Path(result["rollback_directory"]) / "final-results.json").is_file())
        self.assertEqual(
            self.registry.items[0]["instances"]["EN"]["id_status"],
            "verified",
        )

    def test_apply_stops_on_failed_read_after_write(self):
        def request(method, url, **kwargs):
            if method == "PUT":
                return FakeResponse({})
            if "/pages/" in url:
                return FakeResponse(self.inventory()["Page"][0])
            if "/files/" in url:
                return FakeResponse(self.inventory()["File"][0])
            raise AssertionError((method, url))

        reconciler = self.reconciler(request_func=request)
        plan = reconciler.plan(self.inventory())
        with self.assertRaisesRegex(CanvasTranslationIdError, "write run stopped"):
            reconciler.apply(plan, APPROVAL_PHRASE)

    def test_automatic_apply_skips_unmatched_rows_and_preserves_concurrent_edits(self):
        self.registry.items.append(registry_item("GS170-QZ-001", "Quiz", "Missing quiz", "manifest:quiz"))
        inventory = self.inventory()
        page = dict(inventory["Page"][0], body="<p>New course edit</p>")
        file = dict(inventory["File"][0])
        writes = []

        def request(method, url, **kwargs):
            if "/pages/" in url:
                self.assertEqual(method, "GET")
                return FakeResponse(page)
            self.assertTrue(url.endswith("/files/22"))
            if method == "PUT":
                file["display_name"] = kwargs["data"]["name"]
                writes.append(url)
            return FakeResponse(file)

        reconciler = self.reconciler(request_func=request)
        plan = reconciler.plan(inventory)
        result = reconciler.apply_verified_matches(plan)
        statuses = {row["translation_id"]: row["write_result"] for row in result["results"]}
        self.assertEqual(statuses["GS170-QZ-001"], "Skipped")
        self.assertEqual(statuses["GS170-PG-001"], "Skipped")
        self.assertEqual(statuses["GS170-FI-001"], "Verified")
        self.assertEqual(len(writes), 1)
        self.assertEqual(self.registry.items[-1]["instances"]["EN"]["id_status"], "unmatched")

    def test_automatic_plan_blocks_two_ids_claiming_one_canvas_page(self):
        self.registry.items.append(registry_item("GS170-PG-002", "Page", "Teaching Notes", "manifest:duplicate"))
        reconciler = self.reconciler()
        plan = reconciler.plan(self.inventory())
        self.assertEqual([row["status"] for row in plan["changes"] if row["item_type"] == "Page"], ["Conflict", "Conflict"])

    def test_canvas_html_verification_ignores_attribute_order_and_only_known_syllabus_script(self):
        verify = CanvasTranslationIdReconciler._is_verified_value
        discussion_id = "GS170-DI-001"
        sent = f'<div id="TranslationID: {discussion_id}"><p><img loading="lazy" src="/files/23" alt="Guide"></p></div>'
        saved = f'<div id="TranslationID:{discussion_id}"><p><img alt="Guide" src="/files/23" loading="lazy" /></p></div>'
        self.assertTrue(verify("Discussion", discussion_id, saved, sent))
        for changed in (
            saved.replace("/files/23", "/files/99"),
            saved.replace('alt="Guide"', 'alt="Different"'),
            saved.replace("<img", "<video"),
            '<p><img alt="Guide" src="/files/23" loading="lazy" /></p>',
            f'<p><img alt="Guide" src="/files/23" loading="lazy" /></p><p>TranslationID: {discussion_id}</p>',
            saved + f"<p>TranslationID: {discussion_id}</p>",
        ):
            with self.subTest(changed=changed):
                self.assertFalse(verify("Discussion", discussion_id, changed, sent))

        syllabus_id = "GS170-SY-001"
        title = f'<div id="TranslationID: {syllabus_id}"></div>'
        mobile_script = (
            '<script src="https://instructure-uploads.s3.amazonaws.com/'
            'account_123/attachments/456/mobile.js"></script>'
        )
        self.assertTrue(verify("Syllabus", syllabus_id, title + mobile_script, title))
        self.assertTrue(CanvasTranslationIdReconciler._is_restoration_verified("Syllabus", mobile_script, ""))
        self.assertFalse(verify("Page", syllabus_id, title + mobile_script, title))
        self.assertFalse(verify("Syllabus", syllabus_id, title + mobile_script.replace("mobile.js", "other.js"), title))
        self.assertFalse(verify("Syllabus", syllabus_id, title + mobile_script + mobile_script, title))
        self.assertFalse(verify("Syllabus", syllabus_id, title + mobile_script, title + "<p>Course policy</p>"))

    def test_automatic_verification_failure_keeps_evidence_and_continues_other_items(self):
        inventory = self.inventory()
        page = dict(inventory["Page"][0])
        file = dict(inventory["File"][0])
        writes = []

        def request(method, url, **kwargs):
            if method == "PUT":
                writes.append(url)
            if "/pages/" in url:
                return FakeResponse(page)  # Canvas never persists this marker.
            if method == "PUT":
                file["display_name"] = kwargs["data"]["name"]
            return FakeResponse(file)

        reconciler = self.reconciler(request_func=request)
        result = reconciler.apply_verified_matches(reconciler.plan(inventory))
        rows = {row["translation_id"]: row for row in result["results"]}
        self.assertEqual(rows["GS170-PG-001"]["write_result"], "Failed")
        self.assertTrue(Path(rows["GS170-PG-001"]["rollback_artifact"]).is_file())
        self.assertEqual(rows["GS170-FI-001"]["write_result"], "Verified")
        self.assertEqual(len(writes), 2)
        self.assertEqual(self.registry.items[0]["instances"]["EN"]["id_status"], "write failed")

    def test_target_requires_evidence_of_import_before_the_only_syllabus_write(self):
        self.registry.items.append(registry_item("GS170-SY-001", "Syllabus", "Course Syllabus", "course:syllabus"))
        reconciler = self.reconciler(
            mode="target-reconcile", language="PTBR",
            request_func=lambda *args, **kwargs: self.fail("Empty target should receive no requests"),
        )
        empty_course = [{"id": 456, "name": "Target", "syllabus_body": ""}]
        plan = reconciler.plan({"Course": empty_course})
        self.assertTrue(plan["target_content_missing"])
        syllabus = next(row for row in plan["changes"] if row["item_type"] == "Syllabus")
        self.assertEqual(syllabus["status"], "Audit Only")
        reconciler.apply_verified_matches(plan)

        tagged_page = {
            "page_id": 81, "title": "New title", "url": "new-slug",
            "body": "<p>TranslationID: GS170-PG-001</p>",
        }
        plan = reconciler.plan({"Course": empty_course, "Page": [tagged_page]})
        self.assertFalse(plan["target_content_missing"])
        self.assertEqual(plan["changes"][0]["status"], "Missing")
        tagged_page["body"] = plan["changes"][0]["proposed_value"]
        self.assertEqual(reconciler.plan({"Course": empty_course, "Page": [tagged_page]})["changes"][0]["status"], "Correct")

    def test_case_distinct_files_match_their_exact_canvas_names(self):
        entries = [
            registry_item("GS170-FI-010", "File", "gateway.png", "file:lower"),
            registry_item("GS170-FI-011", "File", "Gateway.png", "file:upper"),
        ]
        self.registry = TranslationIdRegistry("GS170", "123", entries)
        plan = self.reconciler().plan({"File": [
            {"id": 91, "display_name": "Gateway.png", "folder_id": 1},
            {"id": 92, "display_name": "gateway.png", "folder_id": 1},
        ]})
        self.assertEqual([row["live_id"] for row in plan["changes"]], ["92", "91"])
        self.assertEqual(plan["summary"], {"Missing": 2})

    def test_target_mode_only_updates_selected_language_instance(self):
        reconciler = self.reconciler(mode="target-reconcile", language="PTBR")
        inventory = self.inventory()
        inventory["Page"][0]["title"] = "Notas de Ensino"
        self.registry.items[0]["instances"]["PTBR"]["title"] = "Notas de Ensino"
        plan = reconciler.plan(inventory)
        self.assertEqual(plan["language"], "PTBR")
        self.assertEqual(self.registry.items[0]["instances"]["EN"]["course_id"], None)
        self.assertEqual(self.registry.items[0]["instances"]["PTBR"]["course_id"], "456")
        self.assertEqual(self.registry.items[0]["instances"]["FRA"]["course_id"], None)

    def test_filename_and_content_helpers_are_idempotent_and_fail_closed(self):
        self.assertEqual(
            format_canvas_filename("Guide.final.docx", "GS170-FI-001"),
            "Guide.final [GS170-FI-001].docx",
        )
        self.assertEqual(
            format_canvas_filename("Guide [GS170-FI-001].docx", "GS170-FI-001"),
            "Guide [GS170-FI-001].docx",
        )
        with self.assertRaises(CanvasTranslationIdError):
            format_canvas_filename("Guide [GS170-FI-002].docx", "GS170-FI-001")
        self.assertEqual(
            format_canvas_filename(
                "Guide [GS170-FI-002].docx",
                "GS170-FI-001",
                retired_ids=["GS170-FI-002"],
            ),
            "Guide [GS170-FI-001].docx",
        )
        self.assertEqual(
            with_content_div("<body>Text</body>", "GS170-PG-001"),
            '<body><div id="TranslationID: GS170-PG-001">Text</div></body>',
        )
        self.assertEqual(
            with_content_div(
                "<body>Text<p>TranslationID: GS170-PG-002</p></body>",
                "GS170-PG-001",
                retired_ids=["GS170-PG-002"],
            ),
            '<body><div id="TranslationID: GS170-PG-001">Text</div></body>',
        )
        self.assertEqual(
            with_content_div(
                '<p>Overview</p><script src="mobile.js"></script>',
                "GS170-AS-001",
            ),
            '<div id="TranslationID: GS170-AS-001"><p>Overview</p></div><script src="mobile.js"></script>',
        )
        self.assertEqual(
            with_content_div(
                '<body><p>Overview</p><script src="mobile.js"></script></body>',
                "GS170-PG-001",
            ),
            '<body><div id="TranslationID: GS170-PG-001"><p>Overview</p></div><script src="mobile.js"></script></body>',
        )

    def test_apply_verifies_with_trailing_script(self):
        live_page = self.inventory()["Page"][0]
        live_page["body"] = '<p>Overview</p><script src="mobile.js"></script>'
        live_file = self.inventory()["File"][0]

        def request(method, url, **kwargs):
            if method == "PUT" and "/pages/" in url:
                live_page["body"] = (
                    '<div id="TranslationID: GS170-PG-001"><p>Overview</p></div><script src="mobile.js"></script>'
                )
                return FakeResponse(dict(live_page))
            if method == "GET" and "/pages/" in url:
                return FakeResponse(dict(live_page))
            if method == "PUT" and "/files/" in url:
                live_file["display_name"] = kwargs["data"]["name"]
                live_file["filename"] = kwargs["data"]["name"]
                return FakeResponse(dict(live_file))
            if method == "GET" and "/files/" in url:
                return FakeResponse(dict(live_file))
            raise AssertionError((method, url, kwargs))

        reconciler = self.reconciler(request_func=request)
        plan = reconciler.plan(self.inventory(page_body='<p>Overview</p><script src="mobile.js"></script>'))
        result = reconciler.apply(plan, APPROVAL_PHRASE)
        self.assertIn("rollback_directory", result)
        self.assertEqual(
            self.registry.items[0]["instances"]["EN"]["id_status"],
            "verified",
        )

    def test_plan_and_apply_replaces_retired_ids_without_conflict(self):
        retired_item = {
            "item_type": "File",
            "source_title": "Old Guide.docx",
            "stable_key": "path:old-guide.docx",
            "package_paths": ["old-guide.docx"],
            "placement": "canvas_display_filename",
            "translation_id": "GS170-FI-099",
            "short_id": "FI-099",
            "retired": True,
            "instances": {
                "EN": {"course_id": "123", "content_id": None, "presence": "missing", "id_status": "not_checked"},
                "PTBR": {"course_id": None, "content_id": None, "presence": "not_translated", "id_status": "not_checked"},
                "SPA": {"course_id": None, "content_id": None, "presence": "not_translated", "id_status": "not_checked"},
                "FRA": {"course_id": None, "content_id": None, "presence": "not_translated", "id_status": "not_checked"},
            },
        }
        self.registry.items.append(retired_item)
        inventory = self.inventory()
        inventory["File"][0]["display_name"] = "Study Guide [GS170-FI-099].docx"
        inventory["File"][0]["filename"] = "Study Guide [GS170-FI-099].docx"

        live_file = inventory["File"][0]
        live_page = inventory["Page"][0]

        def request(method, url, **kwargs):
            if method == "PUT" and "/files/" in url:
                live_file["display_name"] = kwargs["data"]["name"]
                live_file["filename"] = kwargs["data"]["name"]
                return FakeResponse(dict(live_file))
            if method == "GET" and "/files/" in url:
                return FakeResponse(dict(live_file))
            if method == "PUT" and "/pages/" in url:
                live_page["body"] = kwargs["data"]["wiki_page[body]"]
                return FakeResponse(dict(live_page))
            if method == "GET" and "/pages/" in url:
                return FakeResponse(dict(live_page))
            raise AssertionError((method, url, kwargs))

        reconciler = self.reconciler(request_func=request)
        plan = reconciler.plan(inventory)
        file_change = next(change for change in plan["changes"] if change["translation_id"] == "GS170-FI-001")
        self.assertEqual(file_change["status"], "Missing")
        self.assertEqual(file_change["proposed_value"], "Study Guide [GS170-FI-001].docx")

        retired_change = next(change for change in plan["changes"] if change["translation_id"] == "GS170-FI-099")
        self.assertEqual(retired_change["status"], "Retired")

        result = reconciler.apply(plan, APPROVAL_PHRASE)
        self.assertIn("rollback_directory", result)
        self.assertEqual(live_file["display_name"], "Study Guide [GS170-FI-001].docx")

    def test_domain_and_source_course_mismatches_block_initialization(self):
        with self.assertRaisesRegex(CanvasTranslationIdError, "domain"):
            CanvasTranslationIdReconciler(
                self.registry,
                "https://other.test/courses/123",
                "EN",
                "source-register",
                token="token",
                api_url="https://canvas.test",
            )
        with self.assertRaisesRegex(CanvasTranslationIdError, "source course ID"):
            CanvasTranslationIdReconciler(
                self.registry,
                "https://canvas.test/courses/999",
                "EN",
                "source-register",
                token="token",
                api_url="https://canvas.test",
            )


    def test_english_rubric_api_discovery_approval_verification_and_rollback(self):
        entry = registry_item("GS170-RU-001", "Rubric", "Project", "rubric:one")
        self.registry = TranslationIdRegistry("GS170", "123", [entry])
        live = {
            "id": 55, "title": "Project", "context_type": "Course", "context_id": 123,
            "read_only": False, "points_possible": 4,
            "data": [{"id": "criterion", "points": 4, "ratings": [{"id": "rating", "points": 4}]}],
            "associations": [{"id": 2, "association_id": 123, "association_type": "Course", "purpose": "bookmark"}],
        }
        writes = []
        corrupt_criteria = False
        assignment = {"id": 77, "points_possible": 4, "rubric_settings": {"id": 55, "use_for_grading": True}}

        def request(method, url, **kwargs):
            if url.endswith("/courses/123"):
                return FakeResponse({"id": 123})
            if url.endswith("/permissions"):
                self.assertEqual(kwargs["params"]["permissions[]"], ["manage_rubrics"])
                return FakeResponse({"manage_rubrics": True})
            if url.endswith("/rubrics"):
                return FakeResponse([{"id": 55, "title": live["title"]}])
            if url.endswith("/assignments"):
                return FakeResponse([deepcopy(assignment)])
            if url.endswith("/assignments/77"):
                return FakeResponse(deepcopy(assignment))
            if url.endswith("/rubrics/55"):
                if method == "PUT":
                    payload = kwargs["data"]
                    writes.append(payload)
                    self.assertEqual(set(payload), {
                        "rubric[title]", "rubric[skip_updating_points_possible]", "skip_updating_points_possible",
                    })
                    live["title"] = payload["rubric[title]"]
                    if corrupt_criteria:
                        live["data"] = []
                        live["points_possible"] = 0
                    return FakeResponse({"rubric": {"id": 55}})
                self.assertEqual(kwargs["params"], {"include[]": "associations"})
                return FakeResponse(deepcopy(live))
            self.assertEqual(method, "GET")
            return FakeResponse([])

        with patch.dict("os.environ", {"TRANSLATION_ID_RUBRIC_STAGING_COURSE_IDS": ""}):
            reconciler = self.reconciler(request)
        plan = reconciler.plan()
        change = plan["changes"][0]
        self.assertEqual(change["status"], "Missing")
        self.assertEqual(change["proposed_value"], "Project — TranslationID: GS170-RU-001")
        with self.assertRaises(CanvasTranslationIdError):
            reconciler.apply(plan, "")
        live["title"] = "Concurrent edit"
        with self.assertRaisesRegex(CanvasTranslationIdError, "changed after planning"):
            reconciler.apply(plan, APPROVAL_PHRASE)
        self.assertEqual(writes, [])
        live["title"] = "Project"
        assignment["points_possible"] = 7
        with self.assertRaisesRegex(CanvasTranslationIdError, "changed after planning"):
            reconciler.apply(plan, APPROVAL_PHRASE)
        self.assertFalse(writes)
        assignment["points_possible"] = 4
        result = reconciler.apply(plan, APPROVAL_PHRASE)
        self.assertEqual(result["results"][0]["write_result"], "Verified")
        instance = self.registry.items[0]["instances"]["EN"]
        self.assertEqual((instance["content_id"], instance["id_status"]), ("55", "verified"))
        self.assertTrue(instance["url"].endswith("/courses/123/rubrics/55"))
        self.assertEqual(reconciler.plan()["summary"], {"Correct": 1})
        reconciler.restore_change(change, APPROVAL_PHRASE)
        self.assertEqual(live["title"], "Project")

        corrupt_criteria = True
        with self.assertRaisesRegex(CanvasTranslationIdError, "did not verify"):
            reconciler.apply(reconciler.plan(), APPROVAL_PHRASE)
        self.assertTrue(list(self.rollback_root.glob("*/failed-verification.json")))

    def test_target_rubrics_match_duplicate_titles_using_assignment_links(self):
        records = []
        for index in (1, 2):
            assignment_key = f"manifest:assignment-{index}"
            records.append(registry_item(
                f"GS170-AS-00{index}", "Assignment", f"Assignment {index}", assignment_key,
            ))
            rubric = registry_item(
                f"GS170-RU-00{index}", "Rubric", "Project", f"rubric:{index}",
                rubric_assignment_keys=[assignment_key],
            )
            rubric["instances"]["PTBR"]["title"] = "Projeto"
            records.append(rubric)
        self.registry = TranslationIdRegistry("GS170", "123", records)
        inventory = {
            "Assignment": [
                {"id": 1, "name": "Assignment 1", "rubric_settings": {"id": 91}},
                {"id": 2, "name": "Assignment 2", "rubric_settings": {"id": 92}},
            ],
            "Rubric": [
                {"id": 92, "title": "Projeto", "context_type": "Account", "context_id": 456},
                {"id": 91, "title": "Projeto", "context_type": "Course", "context_id": 456, "read_only": True},
            ],
        }
        reconciler = self.reconciler(mode="target-reconcile", language="PTBR")
        for marked in (False, True):
            if marked:
                inventory["Rubric"][1]["title"] += " — TranslationID: GS170-RU-001"
            plan = reconciler.plan(inventory)
            rubrics = {change["translation_id"]: change for change in plan["changes"] if change["item_type"] == "Rubric"}
            self.assertEqual(rubrics["GS170-RU-001"]["live_id"], "91")
            self.assertEqual(rubrics["GS170-RU-001"]["status"], "Correct" if marked else "Audit Only")
            self.assertEqual(rubrics["GS170-RU-002"]["live_id"], "92")
            self.assertEqual(rubrics["GS170-RU-002"]["status"], "Audit Only")
            self.assertNotIn("payload", rubrics["GS170-RU-002"])


if __name__ == "__main__":
    unittest.main()

