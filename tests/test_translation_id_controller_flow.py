import inspect
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch


APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from controller import TranslationController  # noqa: E402
from core.canvas_question_bank_renamer import CanvasQuestionBankError  # noqa: E402
from core.translation_id_registry import TranslationIdRegistry  # noqa: E402
from main_ui import CourseTranslationHubUI  # noqa: E402
from scripts.migrate_groups import normalize_canvas_domain_url  # noqa: E402


class TranslationIdControllerFlowTests(unittest.TestCase):
    def test_imscc_ui_makes_translation_ids_mandatory_without_checkbox(self):
        init_source = inspect.getsource(CourseTranslationHubUI.__init__)
        run_source = inspect.getsource(CourseTranslationHubUI.run_translation)

        self.assertNotIn("Enable Translation IDs", init_source)
        self.assertNotIn("translation_ids_var", init_source)
        self.assertIn("enable_translation_ids = True", run_source)
        self.assertNotIn("Translation ID Course Code", run_source)
        self.assertFalse(hasattr(CourseTranslationHubUI, "_request_translation_id_interaction"))

    def test_canvas_domain_normalizer_uses_explicit_course_host(self):
        self.assertEqual(
            normalize_canvas_domain_url("byui.instructure.com"),
            "https://byui.instructure.com",
        )
        self.assertEqual(
            normalize_canvas_domain_url("https://byupw.instructure.com/"),
            "https://byupw.instructure.com",
        )

    def _controller(self, *, write_enabled):
        controller = TranslationController.__new__(TranslationController)
        controller.enable_translation_ids = True
        controller.source_course_url = "https://canvas.test/courses/123"
        controller.hub_dir = str(APP_DIR.parent)
        controller.translation_id_registry_path = "registry.json"
        controller.translation_id_registry = Mock()
        controller.translation_id_registry.items = []
        controller.translation_id_live_writes_enabled = write_enabled
        controller._log = Mock()
        return controller

    def test_source_reconciliation_applies_without_prompt_when_enabled(self):
        controller = self._controller(write_enabled=True)
        bank = {
            "item_type": "Question Bank", "translation_id": "GS170-QB-001",
            "instances": {"EN": {"id_status": "pending"}},
        }
        controller.translation_id_registry.items = [bank]
        plan = {"summary": {"Unmatched": 2, "Missing": 1}, "changes": []}
        with patch("controller.CanvasTranslationIdReconciler") as rest, patch(
            "controller.CanvasQuestionBankRenamer"
        ) as banks:
            rest.return_value.plan.return_value = plan
            banks.return_value.reconcile_saved_session.side_effect = CanvasQuestionBankError("Login expired")
            result = controller.register_source_canvas_ids()

        rest.return_value.apply_verified_matches.assert_called_once_with(plan)
        banks.return_value.reconcile_saved_session.assert_called_once_with(write_enabled=True, allow_login=True)
        self.assertEqual(result["question_banks"]["status"], "needs_review")
        controller.translation_id_registry.save.assert_called_once_with("registry.json")

    def test_disabled_writes_still_report_matches(self):
        controller = self._controller(write_enabled=False)
        with patch("controller.CanvasTranslationIdReconciler") as rest:
            rest.return_value.plan.return_value = {
                "summary": {"Missing": 1},
                "changes": [{"status": "Missing", "translation_id": "GS170-PG-001"}],
            }
            controller.register_source_canvas_ids()
        rest.return_value.apply_verified_matches.assert_not_called()
        self.assertEqual(
            controller.translation_id_registry.update_instance.call_args.kwargs["id_status"],
            "audit only",
        )

    def test_english_rubrics_and_banks_finish_before_link_mapping(self):
        controller = self._controller(write_enabled=True)
        controller.workspace = Mock()
        controller.translation_id_registry.items = [{"item_type": "Question Bank"}]
        controller.manual_review_failures = []
        controller.link_processor = Mock()
        for name in (
            "_prepare_attention_messaging_package", "_prepare_w07_template_assignment",
            "build_translation_id_registry", "embed_translation_ids", "translate_files",
            "_preserve_question_bank_titles", "_enforce_w07_template_references",
        ):
            setattr(controller, name, Mock())
        events = []
        controller.link_processor.pre_process_links.side_effect = lambda log: events.append("links")
        with patch("controller.CanvasTranslationIdReconciler") as rest, patch("controller.CanvasQuestionBankRenamer") as banks:
            rest.return_value.plan.return_value = {"summary": {"Missing": 1}, "changes": []}
            def apply(plan):
                events.append("rest")
                return {"results": []}
            def register_banks(*, write_enabled, allow_login):
                self.assertTrue(write_enabled and allow_login)
                events.append("banks")
                return {"summary": {"Rename": 1}}
            rest.return_value.apply_verified_matches.side_effect = apply
            banks.return_value.reconcile_saved_session.side_effect = register_banks
            controller.process_directory()
        self.assertEqual(events, ["rest", "banks", "links"])

    def test_canvas_failure_still_produces_the_package(self):
        controller = self._controller(write_enabled=True)
        controller.workspace = Mock(output_dir="test-output")
        controller.link_processor = Mock()
        controller.manual_review_failures = []
        for name in (
            "_prepare_attention_messaging_package", "_prepare_w07_template_assignment",
            "build_translation_id_registry", "embed_translation_ids", "translate_files",
            "_preserve_question_bank_titles", "_enforce_w07_template_references",
        ):
            setattr(controller, name, Mock())
        with patch("controller.CanvasTranslationIdReconciler", side_effect=RuntimeError("API unavailable")):
            controller.process_directory()
        controller.workspace.compress_to_imscc.assert_called_once()
        self.assertEqual(controller.embed_translation_ids.call_count, 2)
        self.assertTrue(any("API unavailable" in call.args[0] for call in controller._log.call_args_list))

    def test_automatic_code_reuses_legacy_registry_and_handles_missing_metadata(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as directory:
            controller = self._controller(write_enabled=False)
            controller.hub_dir = directory
            controller.translation_id_course_code = None
            controller.workspace = Mock(course_code="GS 170")
            expected = Path(directory) / "Translation ID Registries" / "CUSTOM123.json"
            TranslationIdRegistry("CUSTOM123", "123", []).save(expected)
            path, registry = controller._translation_id_registry_location("123")
            self.assertEqual(path, expected)
            self.assertEqual(registry.course_code, "CUSTOM123")
            controller.workspace.course_code = "UNKNOWN"
            path, registry = controller._translation_id_registry_location("456")
            self.assertEqual(path.stem, "CANVAS456")
            self.assertIsNone(registry)


if __name__ == "__main__":
    unittest.main()
