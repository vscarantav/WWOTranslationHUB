import os
import argparse
import concurrent.futures
import hashlib
import shutil
import tempfile
from tqdm import tqdm
import json
import re
import threading
from datetime import datetime
from bs4 import BeautifulSoup
from dotenv import load_dotenv

env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env')
load_dotenv(env_path)

from bots.html_bot import HTMLTranslationBot
from bots.xml_bot import XMLTranslationBot
from bots.txt_bot import TextTranslationBot
from bots.docx_bot import DOCXTranslationBot
from bots.xlsx_bot import XLSXTranslationBot
from bots.auditor_bot import GlossaryAuditBot
from bots.scripturecheck_bot import ScriptureCheckBot
from bots.api_utils import track_successful_gemini_calls

from core.workspace_manager import WorkspaceManager
from core.link_processor import LinkProcessor
from core.dashboard_generator import DashboardGenerator
from core.canvas_assignment_template import W07AssignmentTemplateInstaller
from core.cse_glossary import CSEGlossaryStack
from core.language_config import (
    SUPPORTED_TARGET_LANGUAGES,
    language_config,
    normalize_language_code,
)
from core.translation_id_registry import (
    TranslationIdRegistry,
    TranslationIdRegistryBuilder,
    normalize_course_code,
)
from core.translation_id_embedder import TranslationIdEmbedder
from core.canvas_translation_id_reconciler import (
    APPROVAL_PHRASE,
    CanvasTranslationIdReconciler,
)
from core.canvas_question_bank_renamer import CanvasQuestionBankRenamer

class TranslationController:
    MAX_STANDALONE_OFFICE_DOCUMENTS = 20
    SUPPORTED_STANDALONE_OFFICE_EXTENSIONS = {".docx", ".xlsx"}
    LEGACY_STANDALONE_OFFICE_EXTENSIONS = {".doc", ".xls"}
    STANDALONE_OFFICE_OUTPUT_DIRECTORY = "Word and Excel Translations"
    ATTENTION_PAGE_FILENAME = "attention-messaging-instructors-and-graders.html"
    ATTENTION_PAGE_EN_TITLE = "Attention: Messaging Instructors and Graders"
    ATTENTION_PAGE_PTBR_TITLE = "Atenção: Mensagens para instrutores e avaliadores"
    ATTENTION_IMAGE_SPECS = (
        (
            "atencao mensagens para instrutores e avaliadores 1.png",
            "attention-messaging-instructors-graders-ptbr-1.png",
        ),
        (
            "atencao mensagens para instrutores e avaliadores 2.png",
            "attention-messaging-instructors-graders-ptbr-2.png",
        ),
    )
    INSTRUCTOR_EVALUATION_ACCORDION_TITLE = (
        "Course Considerations for Instructor Evaluation"
    )
    RELEASE_NOTES_TRANSLATIONS = {
        "PTBR": {
            "title": "Notas de versão",
            "content": (
                "As Notas de Versão resumem as mudanças mais importantes feitas "
                "no curso a cada projeto de melhoria. (As notas de versão mais "
                "recentes devem ser inseridas no topo da lista.)"
            ),
        },
        "SPA": {
            "title": "Notas de la versión",
            "content": (
                "Las notas de la versión resumen los cambios más importantes "
                "realizados en el curso con cada proyecto de mejora. (Las notas "
                "de la versión más recientes deben insertarse al principio de la "
                "lista.)"
            ),
        },
        "FRA": {
            "title": "Notes de version",
            "content": (
                "Les notes de version résument les changements les plus importants "
                "apportés au cours lors de chaque projet d’amélioration. (Les notes "
                "de version les plus récentes doivent être insérées en haut de la liste.)"
            ),
        },
    }

    def __init__(
        self,
        target_language="PTBR",
        input_dir=None,
        imscc_path=None,
        link_prompt_callback=None,
        target_course_id=None,
        is_cse_course=False,
        course_glossary_path=None,
        enable_translation_ids=False,
        translation_id_course_code=None,
        source_course_id=None,
        source_course_url=None,
        target_course_url=None,
        translation_id_interaction_callback=None,
        translation_id_live_writes_enabled=None,
        initialize_workspace=True,
    ):
        self.target_language = normalize_language_code(target_language)
        self.link_prompt_callback = link_prompt_callback
        self.target_course_id = target_course_id
        self.is_cse_course = bool(is_cse_course)
        self.course_glossary_path = course_glossary_path
        self.enable_translation_ids = bool(enable_translation_ids)
        self.translation_id_course_code = (
            normalize_course_code(translation_id_course_code)
            if translation_id_course_code
            else None
        )
        self.source_course_id = str(source_course_id).strip() if source_course_id else None
        self.source_course_url = str(source_course_url).strip() if source_course_url else None
        self.target_course_url = str(target_course_url).strip() if target_course_url else None
        self.translation_id_interaction_callback = translation_id_interaction_callback
        if translation_id_live_writes_enabled is None:
            translation_id_live_writes_enabled = os.getenv(
                "TRANSLATION_ID_LIVE_WRITES_ENABLED", ""
            ).strip().casefold() in {"1", "true", "yes", "on"}
        self.translation_id_live_writes_enabled = bool(
            translation_id_live_writes_enabled
        )
        self.translation_id_registry = None
        self.translation_id_registry_path = None
        self._attention_package_prepared = False
        self._attention_page_present = False
        self._gemini_translation_pages = {}
        self._gemini_translation_pages_lock = threading.Lock()
        self._w07_template_installation = None
        self._w07_template_paths = set()
        self.manual_review_failures = []
        self.app_dir = os.path.dirname(os.path.abspath(__file__))
        self.hub_dir = os.path.dirname(self.app_dir)
        self.instructions = self._load_instructions()
        self._clear_logs()
        
        self.log_lock = threading.Lock()
        
        self.auditor = GlossaryAuditBot(target_language=self.target_language, hub_dir=self.hub_dir, log_lock=self.log_lock)
        self.scripture_checker = ScriptureCheckBot(target_language=self.target_language, hub_dir=self.hub_dir, log_lock=self.log_lock)
        
        self.log_filepath = os.path.join(self.app_dir, "bots", "translation_log.txt")
        with open(self.log_filepath, "a", encoding="utf-8") as f:
            f.write(f"\n--- New Session (Target: {self.target_language}) ---\n")
            
        self.workspace = WorkspaceManager(self.target_language, self.hub_dir, input_dir, imscc_path)
        default_root = self.instructions.get("project_overview", {}).get("root_directory", "career-development-english-master-export")
        workspace_dir = None
        if initialize_workspace and self.workspace.setup_workspace(default_root):
            self.workspace.extract_course_info(self._log)
            workspace_dir = self.workspace.output_dir
            
        xml_bot = XMLTranslationBot(
            target_language=self.target_language,
            log_lock=self.log_lock,
            workspace_dir=workspace_dir,
        )
        self.bots = {
            "html": HTMLTranslationBot(target_language=self.target_language, log_lock=self.log_lock, workspace_dir=workspace_dir),
            "xml": xml_bot,
            "qti": XMLTranslationBot(target_language=self.target_language, log_lock=self.log_lock, workspace_dir=workspace_dir), 
            "txt": TextTranslationBot(target_language=self.target_language, log_lock=self.log_lock),
            "docx": DOCXTranslationBot(xml_bot, log_func=self._log),
            "xlsx": XLSXTranslationBot(xml_bot, log_func=self._log),
        }

        self.cse_glossary_agents = []
        if self.is_cse_course:
            from bots.cse_glossary_agent import CSEGlossaryAgent

            glossary_stack = CSEGlossaryStack.load(
                self.hub_dir,
                self.target_language,
                self.course_glossary_path,
            )
            self.cse_glossary_agents = [
                CSEGlossaryAgent(
                    layer,
                    self.target_language,
                    log_func=self._log,
                )
                for layer in glossary_stack.layers
            ]
            self._log(
                "[CSE Glossary] Enabled agents in priority order: "
                + " -> ".join(agent.layer.name for agent in self.cse_glossary_agents)
            )
        
        self._apply_custom_prompts()
            
        self.link_processor = LinkProcessor(self.target_language, self.app_dir, [], self.link_prompt_callback)
        self.w07_template_installer = W07AssignmentTemplateInstaller()

    def build_translation_id_registry(self):
        """Build/reconcile and atomically save the package-wide ID registry."""
        if not getattr(self, "enable_translation_ids", False):
            return None
        if not self.workspace.output_dir:
            raise RuntimeError("Translation ID inventory requires an extracted IMSCC workspace.")
        course_code = self.translation_id_course_code or normalize_course_code(
            getattr(self.workspace, "course_code", "")
        )
        source_course_id = self.source_course_id or getattr(
            self.workspace, "source_course_id", None
        )
        registry_dir = os.path.join(self.hub_dir, "Translation ID Registries")
        registry_path = os.path.join(registry_dir, f"{course_code}.json")
        persisted_registry = (
            TranslationIdRegistry.load(registry_path)
            if os.path.exists(registry_path)
            else None
        )
        source_registry = TranslationIdRegistryBuilder(
            self.workspace.original_dir,
            course_code,
            source_course_id=source_course_id,
            existing_registry=persisted_registry,
        ).build()
        existing_registry = persisted_registry or source_registry
        registry = TranslationIdRegistryBuilder(
            self.workspace.output_dir,
            course_code,
            source_course_id=source_course_id,
            existing_registry=existing_registry,
        ).build()
        source_keys = {
            item["stable_key"]
            for item in source_registry.items
            if not item.get("retired")
        }
        for item in registry.items:
            source_present = item["stable_key"] in source_keys
            item["source_present"] = source_present
            if not source_present:
                item["instances"]["EN"]["presence"] = "missing"
                item["instances"]["EN"]["id_status"] = "not_applicable"
        self.translation_id_registry_path = registry.save(registry_path)
        self.translation_id_registry = registry
        active_count = sum(not item.get("retired", False) for item in registry.items)
        retired_count = len(registry.items) - active_count
        self._log(
            "[Translation IDs] Registry reconciled: "
            f"{active_count} active logical item(s), {retired_count} retired item(s), "
            f"{self.translation_id_registry_path}"
        )
        return registry

    def embed_translation_ids(self, *, include_rubrics=True):
        """Embed package IDs, with rubric titles finalized after translation."""
        if not getattr(self, "enable_translation_ids", False):
            return None
        if self.translation_id_registry is None:
            raise RuntimeError("Translation ID registry was not built before embedding.")
        result = TranslationIdEmbedder(
            self.workspace.output_dir,
            self.translation_id_registry,
            language=self.target_language,
            target_course_id=self.target_course_id,
        ).embed_all(include_rubrics=include_rubrics)
        self.translation_id_registry.save(self.translation_id_registry_path)
        self._log(
            "[Translation IDs] Local embedding verified: "
            f"{result['embedded']} inserted, {result['already_present']} already present, "
            f"{result['skipped']} skipped by design."
        )
        return result

    def _translation_id_interaction(self, kind, **payload):
        if self.translation_id_interaction_callback is None:
            raise RuntimeError(
                "Translation ID live work requires an interactive approval callback."
            )
        return self.translation_id_interaction_callback({"kind": kind, **payload})

    def _question_bank_login_checkpoint(self, payload):
        return bool(
            self._translation_id_interaction(
                "canvas_login_checkpoint",
                checkpoint=payload,
            )
        )

    def _require_translation_id_live_writes(self):
        if getattr(self, "translation_id_live_writes_enabled", False):
            return
        raise RuntimeError(
            "Translation ID live writes are disabled until the disposable-course "
            "staging verification is complete. Set "
            "TRANSLATION_ID_LIVE_WRITES_ENABLED=true only for that controlled "
            "verification or after it has been approved for production."
        )

    def _plan_question_bank_registration(self, course_url, language, mode, stage):
        expected_banks = [
            item
            for item in self.translation_id_registry.items
            if item.get("item_type") == "Question Bank" and not item.get("retired")
        ]
        if not expected_banks:
            self._log(f"[Translation IDs] {stage}: no Question Banks to register.")
            return None, {"status": "not_applicable", "changes": []}
        renamer = CanvasQuestionBankRenamer(
            self.translation_id_registry,
            course_url,
            language,
            mode,
            rollback_root=os.path.join(self.hub_dir, "Translation ID Rollbacks"),
        )
        live_banks = renamer.discover(self._question_bank_login_checkpoint)
        plan = renamer.plan(live_banks)
        return renamer, plan

    def _approve_question_bank_plan(self, plan, stage):
        if plan.get("status") == "not_applicable":
            return APPROVAL_PHRASE
        return self._translation_id_interaction(
            "question_bank_plan",
            stage=stage,
            plan=plan,
            approval_phrase=APPROVAL_PHRASE,
        )

    def _apply_question_bank_registration(self, renamer, plan, stage):
        if renamer is None:
            return {"status": "not_applicable"}
        result = renamer.apply(
            plan,
            APPROVAL_PHRASE,
            self._question_bank_login_checkpoint,
        )
        self.translation_id_registry.save(self.translation_id_registry_path)
        self._log(f"[Translation IDs] {stage}: Question Bank writes verified.")
        return result

    def _request_question_bank_approval(self, plan, stage, mode):
        approval = self._approve_question_bank_plan(plan, stage)
        if approval != APPROVAL_PHRASE:
            if mode == "source-register":
                raise RuntimeError(
                    "English Question Bank registration was not approved; translation stopped before link mapping."
                )
            self._log(f"[Translation IDs] {stage}: Question Bank changes deferred.")
            return False
        return True

    def register_source_canvas_ids(self):
        """Register and verify English REST objects and Question Banks."""
        if not getattr(self, "enable_translation_ids", False):
            return None
        if not self.source_course_url:
            raise RuntimeError("English Canvas course URL is required for Translation IDs.")
        reconciler = CanvasTranslationIdReconciler(
            self.translation_id_registry,
            self.source_course_url,
            "EN",
            "source-register",
            rollback_root=os.path.join(self.hub_dir, "Translation ID Rollbacks"),
        )
        rest_plan = reconciler.plan()
        bank_renamer, bank_plan = self._plan_question_bank_registration(
            self.source_course_url,
            "EN",
            "source-register",
            "English master registration",
        )
        self.translation_id_registry.save(self.translation_id_registry_path)
        rest_approval = self._translation_id_interaction(
            "rest_plan",
            stage="English master registration",
            plan=rest_plan,
            approval_phrase=APPROVAL_PHRASE,
        )
        if rest_approval != APPROVAL_PHRASE:
            raise RuntimeError(
                "English master registration was not approved; translation stopped before link mapping."
            )
        self._request_question_bank_approval(
            bank_plan,
            "English master registration",
            "source-register",
        )
        self._require_translation_id_live_writes()
        if bank_renamer is not None:
            bank_renamer.validate_plan_for_apply(bank_plan)
        rest_result = reconciler.apply(rest_plan, rest_approval)
        self.translation_id_registry.save(self.translation_id_registry_path)
        bank_result = self._apply_question_bank_registration(
            bank_renamer,
            bank_plan,
            "English master registration",
        )
        return {"rest": rest_result, "question_banks": bank_result}

    def reconcile_target_canvas_ids(self):
        """Verify/repair the imported target course after the import checkpoint."""
        if not getattr(self, "enable_translation_ids", False):
            return None
        if not self.target_course_url:
            raise RuntimeError("Target Canvas course URL is required for Translation IDs.")
        reconciler = CanvasTranslationIdReconciler(
            self.translation_id_registry,
            self.target_course_url,
            self.target_language,
            "target-reconcile",
            rollback_root=os.path.join(self.hub_dir, "Translation ID Rollbacks"),
        )
        rest_plan = reconciler.plan()
        bank_renamer, bank_plan = self._plan_question_bank_registration(
            self.target_course_url,
            self.target_language,
            "target-reconcile",
            f"{self.target_language} target reconciliation",
        )
        self.translation_id_registry.save(self.translation_id_registry_path)
        rest_approval = self._translation_id_interaction(
            "rest_plan",
            stage=f"{self.target_language} target reconciliation",
            plan=rest_plan,
            approval_phrase=APPROVAL_PHRASE,
        )
        if rest_approval != APPROVAL_PHRASE:
            self._log("[Translation IDs] Target REST changes deferred by the user.")
            return {"status": "deferred", "rest_plan": rest_plan, "question_bank_plan": bank_plan}
        if not self._request_question_bank_approval(
            bank_plan,
            f"{self.target_language} target reconciliation",
            "target-reconcile",
        ):
            return {"status": "deferred", "rest_plan": rest_plan, "question_bank_plan": bank_plan}
        self._require_translation_id_live_writes()
        if bank_renamer is not None:
            bank_renamer.validate_plan_for_apply(bank_plan)
        rest_result = reconciler.apply(rest_plan, rest_approval)
        self.translation_id_registry.save(self.translation_id_registry_path)
        bank_result = self._apply_question_bank_registration(
            bank_renamer,
            bank_plan,
            f"{self.target_language} target reconciliation",
        )
        return {"rest": rest_result, "question_banks": bank_result}

    def _clear_logs(self):
        log_files = ["translation_log.txt"]
        for log_file in log_files:
            log_path = os.path.join(self.app_dir, "bots", log_file)
            if os.path.exists(log_path):
                try:
                    os.remove(log_path)
                except Exception as e:
                    print(f"[Controller] Could not clear log {log_file}: {e}")

    def _log(self, message: str):
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.log_lock:
            with open(self.log_filepath, "a", encoding="utf-8") as f:
                f.write(f"[{timestamp}] {message}\n")

    def _record_gemini_translation_page(self, title: str, filepath: str):
        """Record a saved IMSCC item whose translation used Gemini."""
        normalized_path = os.path.abspath(filepath)
        with self._gemini_translation_pages_lock:
            self._gemini_translation_pages[normalized_path] = {
                "title": title,
                "filepath": normalized_path,
            }

    @staticmethod
    def _is_translation_review_candidate(filepath: str) -> bool:
        """Keep reviewable content, excluding metadata-only translations."""
        path = os.path.abspath(filepath)
        extension = os.path.splitext(path)[1].lower()
        basename = os.path.basename(path).lower()
        if basename == "canvas_export.txt":
            return False
        if extension in (".html", ".htm") and "setup-notes" in basename:
            return False
        if extension in (".html", ".htm", ".txt", ".docx", ".xlsx"):
            return True
        if extension not in (".xml", ".qti") or basename == "imsmanifest.xml":
            return False

        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as content_file:
                soup = BeautifulSoup(content_file.read(), "xml")
        except OSError:
            return False

        # Basic LTI files configure external Canvas navigation/tools. Their
        # titles and boilerplate descriptions are not reviewable course pages.
        if soup.find("cartridge_basiclti_link"):
            return False

        # Standalone QTI assessments duplicate quizzes represented by their
        # assessment_meta/assessment_qti XML files. Object banks are distinct
        # Canvas Question Banks and belong in the review report.
        if extension == ".qti" and not soup.find("objectbank"):
            return False

        # XML title tags, item title attributes, and bank_title field entries
        # are navigation/metadata labels rather than substantive page content.
        for tag in soup.find_all(("mattext", "description", "long_description", "text")):
            content = tag.decode_contents().strip()
            if not content:
                continue
            if tag.name == "mattext" and tag.get_text(strip=True) in ("True", "False"):
                continue
            return True
        if extension == ".qti" and soup.find("objectbank"):
            for field_entry in soup.find_all("fieldentry"):
                field_label = field_entry.find_previous_sibling("fieldlabel")
                if (
                    field_label
                    and field_label.get_text(strip=True) == "bank_title"
                    and field_entry.get_text(strip=True)
                ):
                    return True
        return False

    def _extract_title_from_filepath(self, filepath: str) -> str:
        """Extract a readable title from an XML, QTI, or HTML file, falling back to basename."""
        extension = os.path.splitext(filepath)[1].lower().lstrip(".")
        title_filepath = filepath
        if os.path.basename(filepath).lower() == "assessment_qti.xml":
            sibling_meta = os.path.join(
                os.path.dirname(filepath),
                "assessment_meta.xml",
            )
            if os.path.exists(sibling_meta):
                title_filepath = sibling_meta
                extension = "xml"
        try:
            with open(title_filepath, "r", encoding="utf-8", errors="ignore") as title_file:
                translated_title = self._extract_page_title(
                    title_file.read(),
                    extension,
                )
                if translated_title:
                    return translated_title
        except OSError:
            pass
        return os.path.basename(filepath)

    def get_gemini_translation_pages(self):
        """Return a stable list of items actually sent through Gemini."""
        with self._gemini_translation_pages_lock:
            pages = [
                dict(page)
                for page in self._gemini_translation_pages.values()
                if self._is_translation_review_candidate(page.get("filepath", ""))
            ]
        for page in pages:
            filepath = str(page.get("filepath", ""))
            extension = os.path.splitext(filepath)[1].lower().lstrip(".")
            if extension in ("docx", "xlsx"):
                continue
            extracted = self._extract_title_from_filepath(filepath)
            if extracted and extracted != os.path.basename(filepath):
                page["title"] = extracted
        expanded_pages = []
        for page in pages:
            filepath = str(page.get("filepath", ""))
            if os.path.basename(filepath).lower() != "rubrics.xml":
                expanded_pages.append(page)
                continue
            try:
                with open(filepath, "r", encoding="utf-8", errors="ignore") as rubric_file:
                    rubric_soup = BeautifulSoup(rubric_file.read(), "xml")
                rubric_titles = []
                for rubric in rubric_soup.find_all("rubric"):
                    title_tag = rubric.find("title", recursive=False)
                    if title_tag and title_tag.get_text(strip=True):
                        rubric_titles.append(title_tag.get_text(strip=True))
                if rubric_titles:
                    for rubric_title in rubric_titles:
                        rubric_page = dict(page)
                        rubric_page["title"] = rubric_title
                        expanded_pages.append(rubric_page)
                    continue
            except OSError:
                pass
            expanded_pages.append(page)
        pages = expanded_pages

        for failed_filepath, exc in getattr(self, "manual_review_failures", []):
            filepath = os.path.abspath(failed_filepath)
            extracted_title = self._extract_title_from_filepath(filepath)
            pages.append({
                "title": extracted_title,
                "filepath": filepath,
                "status": "Failed",
                "details": f"Manual review required: {exc}",
            })

        return sorted(
            pages,
            key=lambda page: (
                str(page.get("title", "")).casefold(),
                str(page.get("filepath", "")).casefold(),
            ),
        )

    def _load_instructions(self) -> dict:
        filenames = (
            "App_Architecture.json",
            # Backward-compatible fallback for workspaces created before the rename.
            "Course_Translation_Hub_ArchitectureAndInstructions.json",
        )
        for filename in filenames:
            filepath = os.path.join(self.app_dir, filename)
            if os.path.exists(filepath):
                with open(filepath, "r", encoding="utf-8") as f:
                    return json.load(f)
        raise FileNotFoundError(
            "Translation instructions are required, but neither "
            "App_Architecture.json nor its legacy filename was found in the app directory."
        )

    def _apply_custom_prompts(self):
        prompts = self.instructions.get("bot_instructions", {}).get("agent_prompts", {})
        missing = []
        for ext, bot_key in [
            ("html", "HTMLTranslationAgent"),
            ("xml", "XMLTranslationAgent"),
            ("qti", "QTITranslationAgent"),
            ("txt", "TextTranslationAgent"),
        ]:
            prompt_key = f"{bot_key}_{self.target_language}"
            prompt = prompts.get(prompt_key)
            if not prompt:
                missing.append(prompt_key)
                continue
            self.bots[ext].set_system_prompt(prompt)
        if missing:
            raise RuntimeError(
                "Required translation prompts are missing from App_Architecture.json: "
                + ", ".join(missing)
            )

    def process_directory(self):
        msg = f"Starting batch processing for directory: {self.workspace.output_dir}"
        print(f"\n[Controller] {msg}")
        self._log(msg)

        # This must happen before file collection and concurrent translation.
        # imsmanifest.xml is one of the translated files, so modifying it from
        # the attention-page worker would create a write race.
        self._prepare_attention_messaging_package()
        self._prepare_w07_template_assignment()

        self.build_translation_id_registry()
        self.register_source_canvas_ids()
        self.embed_translation_ids(include_rubrics=False)

        self.filepaths = self.workspace.collect_files(self._log)
        self.link_processor.filepaths = self.filepaths
        self.link_processor.pre_process_links(self._log)
        self.translate_files()
        if self.manual_review_failures:
            count = len(self.manual_review_failures)
            self._log(
                f"[System] {count} file(s) require manual review before the "
                "translated IMSCC can be considered complete. The IMSCC has been "
                "created with the untranslated file(s) in place as a placeholder."
            )
            print(
                f"\n[Controller] {count} file(s) could not be auto-translated and "
                "require manual correction. See the recovery dialog."
            )
        self._preserve_question_bank_titles()
        self._enforce_w07_template_references()
        self.embed_translation_ids()
        self.workspace.compress_to_imscc(self._log)
        

        
    def translate_files(self):
        msg = "Starting Phase 2: LLM Translation (Concurrent)"
        print(f"\n[Controller] {msg}")
        self._log(msg)
        failures = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            futures = {
                executor.submit(self.process_file, path): path
                for path in self.filepaths
            }
            for future in tqdm(concurrent.futures.as_completed(futures), total=len(futures), desc="Translating", unit="file"):
                filepath = futures[future]
                try:
                    future.result()
                except Exception as exc:
                    failures.append((filepath, exc))
                    self._log(f"[System] Error: Translation failed for {filepath}: {exc}")

        if failures:
            self._log(
                f"[System] Retrying {len(failures)} failed translation file(s) sequentially."
            )
            print(
                f"\n[Controller] Retrying {len(failures)} failed translation "
                "file(s) one at a time..."
            )
            retry_failures = []
            for filepath, _first_error in failures:
                try:
                    self.process_file(filepath)
                    self._log(f"[System] Retry succeeded for {filepath}")
                except Exception as exc:
                    retry_failures.append((filepath, exc))
                    self._log(f"[System] Retry failed for {filepath}: {exc}")

            if retry_failures:
                # XML/QTI files that still fail after all retries are routed to
                # the manual-review recovery flow so the run can continue.
                # All other failure types (HTML, DOCX, XLSX, etc.) still abort
                # immediately because they represent unexpected bot errors.
                xml_qti_failures = [
                    (fp, exc)
                    for fp, exc in retry_failures
                    if os.path.splitext(fp)[1].lower() in (".xml", ".qti")
                ]
                hard_failures = [
                    (fp, exc)
                    for fp, exc in retry_failures
                    if os.path.splitext(fp)[1].lower() not in (".xml", ".qti")
                ]

                if xml_qti_failures:
                    for filepath, exc in xml_qti_failures:
                        self.manual_review_failures.append((filepath, exc))
                        self._log(
                            f"[System] ManualReviewRequired: {os.path.basename(filepath)} "
                            f"could not be translated after all retries and will require "
                            f"manual correction. Error: {exc}"
                        )

                if hard_failures:
                    failure_details = "; ".join(
                        f"{os.path.basename(filepath)}: {exc}"
                        for filepath, exc in hard_failures
                    )
                    office_failure_report = ""
                    if any(
                        os.path.splitext(filepath)[1].lower() in (".docx", ".xlsx")
                        for filepath, _exc in hard_failures
                    ):
                        try:
                            office_failure_report = self.update_excel_dashboard() or ""
                            if office_failure_report:
                                self._log(
                                    "[System] Office failure report generated: "
                                    f"{office_failure_report}"
                                )
                        except Exception as report_exc:
                            self._log(
                                "[System] Error: Could not generate Office failure report: "
                                f"{report_exc}"
                            )
                    is_imscc_run = bool(
                        getattr(getattr(self, "workspace", None), "imscc_path", None)
                    )
                    outcome = (
                        "The IMSCC package was not created"
                        if is_imscc_run
                        else "The translated output was not completed"
                    )
                    raise RuntimeError(
                        f"Translation failed for {len(hard_failures)} file(s) after retry. "
                        f"{outcome}. Failed file details: {failure_details}"
                        + (
                            f". Office outcome report: {office_failure_report}"
                            if office_failure_report
                            else ""
                        )
                    )

    def _is_teaching_notes_page(self, filepath: str) -> bool:
        filename = os.path.basename(filepath).lower()
        return filename.endswith(".html") and "teaching-notes" in filename

    @staticmethod
    def _question_bank_title_entry(soup):
        for field_entry in soup.find_all("fieldentry"):
            field_label = field_entry.find_previous_sibling("fieldlabel")
            if (
                field_label
                and field_label.get_text(strip=True) == "bank_title"
            ):
                return field_entry
        return None

    def _preserve_question_bank_titles(self):
        """Restore every Canvas question-bank name from the English export."""
        output_dir = getattr(self.workspace, "output_dir", None)
        if not output_dir or not os.path.isdir(output_dir):
            self._log(
                "[Controller] Question-bank name verification skipped because "
                "the translated workspace is unavailable."
            )
            return 0

        restored = 0
        verified = 0
        for root, _dirs, files in os.walk(output_dir):
            for filename in files:
                if not filename.lower().endswith(".qti"):
                    continue

                target_path = os.path.join(root, filename)
                with open(target_path, "r", encoding="utf-8-sig") as target_file:
                    target_content = target_file.read()
                target_soup = BeautifulSoup(target_content, "xml")
                if not target_soup.find("objectbank"):
                    continue

                relative_path = os.path.relpath(target_path, output_dir).replace(
                    os.sep,
                    "/",
                )
                source_content = self.workspace._read_source_text(relative_path)
                if source_content is None:
                    raise RuntimeError(
                        "Cannot verify the English question-bank name because "
                        f"the source archive member is missing: {relative_path}"
                    )

                source_soup = BeautifulSoup(source_content, "xml")
                source_entry = self._question_bank_title_entry(source_soup)
                target_entry = self._question_bank_title_entry(target_soup)
                if source_entry is None:
                    continue
                if target_entry is None:
                    raise RuntimeError(
                        "Translated question bank is missing its bank_title "
                        f"metadata: {relative_path}"
                    )

                source_title = source_entry.get_text()
                target_title = target_entry.get_text()
                verified += 1
                if target_title == source_title:
                    continue

                target_entry.clear()
                target_entry.append(source_title)
                with open(target_path, "w", encoding="utf-8") as target_file:
                    target_file.write(str(target_soup))
                restored += 1

        self._log(
            "[Controller] Verified source-exact English names for "
            f"{verified} question bank(s); restored {restored}."
        )
        return restored

    def _prepare_w07_template_assignment(self):
        if self.target_language != "PTBR":
            return

        self._log(
            "[Controller] Fetching the approved W07 Portuguese assignment "
            "from Canvas template course 11564, assignment 816997."
        )
        installation = self.w07_template_installer.install(
            self.workspace.output_dir
        )
        self._w07_template_installation = installation
        self._w07_template_paths = {
            os.path.abspath(str(path)) for path in installation.protected_paths
        }
        self._log(
            "[Controller] Installed approved Canvas template assignment "
            f"'{installation.title}' for IMSCC resource "
            f"{installation.identifier}."
        )

    def _enforce_w07_template_references(self):
        if not self._w07_template_installation:
            return
        updated_files = self.w07_template_installer.enforce_package_references(
            self.workspace.output_dir,
            self._w07_template_installation,
        )
        if updated_files < 1:
            raise RuntimeError(
                "The W07 Portuguese assignment was installed, but no IMSCC "
                "module or manifest reference could be updated."
            )
        self._log(
            "[Controller] Enforced the approved W07 Portuguese title and "
            f"launch behavior in {updated_files} package metadata file(s)."
        )

    def _is_attention_messaging_page(self, filepath: str, content: str = "") -> bool:
        if self.target_language != "PTBR":
            return False

        filename = os.path.basename(filepath).lower()
        if filename == self.ATTENTION_PAGE_FILENAME:
            return True

        if not content:
            return False

        try:
            title = BeautifulSoup(content, "html.parser").find("title")
            title_text = title.get_text(strip=True) if title else ""
            return title_text.casefold() in {
                self.ATTENTION_PAGE_EN_TITLE.casefold(),
                self.ATTENTION_PAGE_PTBR_TITLE.casefold(),
            }
        except Exception:
            return False

    def _find_attention_messaging_pages(self) -> list:
        wiki_dir = os.path.join(self.workspace.output_dir, "wiki_content")
        if not os.path.isdir(wiki_dir):
            return []

        matches = []
        for filename in os.listdir(wiki_dir):
            if not filename.lower().endswith(".html"):
                continue
            filepath = os.path.join(wiki_dir, filename)
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    content = f.read()
            except OSError:
                continue
            if self._is_attention_messaging_page(filepath, content):
                matches.append(filepath)
        return matches

    def _register_attention_images_in_manifest(self, manifest_path: str):
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = f.read()

        existing_hrefs = {
            match.group(2)
            for match in re.finditer(
                r"\bhref\s*=\s*(['\"])(.*?)\1",
                manifest,
                flags=re.IGNORECASE,
            )
        }
        missing_entries = []
        for _source_name, packaged_name in self.ATTENTION_IMAGE_SPECS:
            href = f"web_resources/Uploaded Media/{packaged_name}"
            if href in existing_hrefs:
                continue
            identifier = "g" + hashlib.sha1(href.encode("utf-8")).hexdigest()
            missing_entries.append(
                f'    <resource type="webcontent" identifier="{identifier}" href="{href}">\n'
                f'      <file href="{href}"/>\n'
                f'    </resource>'
            )

        if not missing_entries:
            return

        closing_tag = re.search(
            r"^[ \t]*</(?:[A-Za-z_][\w.-]*:)?resources\s*>",
            manifest,
            flags=re.IGNORECASE | re.MULTILINE,
        )
        if not closing_tag:
            raise RuntimeError(
                "Could not package the Portuguese attention-page images because "
                "imsmanifest.xml has no closing <resources> element."
            )

        insertion = "\n".join(missing_entries) + "\n"
        manifest = (
            manifest[:closing_tag.start()]
            + insertion
            + manifest[closing_tag.start():]
        )
        with open(manifest_path, "w", encoding="utf-8") as f:
            f.write(manifest)

    def _prepare_attention_messaging_package(self) -> bool:
        if self.target_language != "PTBR":
            return False
        if getattr(self, "_attention_package_prepared", False):
            return getattr(self, "_attention_page_present", False)

        page_paths = self._find_attention_messaging_pages()
        if not page_paths:
            self._attention_package_prepared = True
            self._attention_page_present = False
            return False

        common_images_dir = os.path.join(self.hub_dir, "Common Course Images")
        missing_images = [
            source_name
            for source_name, _packaged_name in self.ATTENTION_IMAGE_SPECS
            if not os.path.isfile(os.path.join(common_images_dir, source_name))
        ]
        if missing_images:
            raise FileNotFoundError(
                "Cannot build the Portuguese attention page. Missing common course "
                f"image(s): {', '.join(missing_images)}"
            )

        manifest_path = os.path.join(self.workspace.output_dir, "imsmanifest.xml")
        if not os.path.isfile(manifest_path):
            raise FileNotFoundError(
                "Cannot package the Portuguese attention-page images because "
                f"imsmanifest.xml was not found at {manifest_path}"
            )

        media_dir = os.path.join(
            self.workspace.output_dir,
            "web_resources",
            "Uploaded Media",
        )
        os.makedirs(media_dir, exist_ok=True)
        for source_name, packaged_name in self.ATTENTION_IMAGE_SPECS:
            shutil.copy2(
                os.path.join(common_images_dir, source_name),
                os.path.join(media_dir, packaged_name),
            )

        self._register_attention_images_in_manifest(manifest_path)
        self._attention_package_prepared = True
        self._attention_page_present = True
        self._log(
            "[Controller] Packaged Portuguese images for "
            f"{self.ATTENTION_PAGE_FILENAME}"
        )
        return True

    def _build_attention_messaging_page(self, original_content: str) -> str:
        first_image = self.ATTENTION_IMAGE_SPECS[0][1]
        second_image = self.ATTENTION_IMAGE_SPECS[1][1]
        body_html = f'''<p>Estudantes que t&ecirc;m d&uacute;vidas sobre a pontua&ccedil;&atilde;o ou notas das tarefas devem contatar a equipe de avalia&ccedil;&atilde;o atrav&eacute;s da caixa "Adicionar um Coment&aacute;rio" ao trabalhar na &aacute;rea de envio de suas tarefas.&nbsp;</p>
<p><img src="$IMS-CC-FILEBASE$/Uploaded%20Media/{first_image}" alt="Captura de tela da p&aacute;gina de tarefas do Canvas mostrando a op&ccedil;&atilde;o de adicionar um coment&aacute;rio. No topo, o t&iacute;tulo 'Adicionar um Coment&aacute;rio:' seguido por uma grande caixa de texto vazia. Abaixo, os links 'Coment&aacute;rio de M&iacute;dia' (com um &iacute;cone de &aacute;udio ao lado) e 'Anexar Arquivo'. Na parte inferior, h&aacute; um bot&atilde;o azul com a palavra 'Salvar'" width="334" height="243" /></p>
<p><span data-teams="true">Os avaliadores <i><strong>n&atilde;o podem responder a perguntas</strong></i> enviadas aos "Assistentes de Ensino" por meio da Caixa de Entrada do curso ou da aba Comunica&ccedil;&otilde;es. Al&eacute;m disso, este curso <i><strong>n&atilde;o</strong></i> utiliza Assistentes de Ensino (AEs).</span></p>
<p><span>Os estudantes <em><strong>devem usar o recurso Inbox para se comunicar com o instrutor</strong></em> sobre quest&otilde;es pessoais ou outras d&uacute;vidas sobre o curso ou conte&uacute;do do curso. Eles podem se comunicar com o instrutor escolhendo a op&ccedil;&atilde;o "Instrutores" na lista suspensa "Para" ao compor uma mensagem no Inbox.&nbsp;</span></p>
<p><img src="$IMS-CC-FILEBASE$/Uploaded%20Media/{second_image}" alt="Captura de tela do cabe&ccedil;alho da janela de emails do Canvas com o t&iacute;tulo &quot;Compor mensagem&quot;. O campo &quot;Curso&quot; est&aacute; preenchido com o curso referido. O campo &quot;Para *&quot; exibe um menu suspenso com op&ccedil;&otilde;es de destinat&aacute;rios. Sobrepostas &agrave; imagem, h&aacute; anota&ccedil;&otilde;es em vermelho para orientar o usu&aacute;rio: uma seta com a palavra &quot;SIM&quot; aponta para a op&ccedil;&atilde;o &quot;Instrutores&quot; (que est&aacute; destacada em amarelo), indicando a escolha correta. Outra seta com a palavra &quot;N&Atilde;O&quot; aponta para a op&ccedil;&atilde;o &quot;Assistentes&quot;, indicando que ela n&atilde;o deve ser selecionada." width="429" height="239" /></p>
<p>&nbsp;</p>
<p>&nbsp;</p>'''

        title_html = "Aten&ccedil;&atilde;o: Mensagens para instrutores e avaliadores"
        title_pattern = re.compile(r"<title\b[^>]*>.*?</title\s*>", re.IGNORECASE | re.DOTALL)
        if title_pattern.search(original_content):
            updated = title_pattern.sub(f"<title>{title_html}</title>", original_content, count=1)
        else:
            head_close = re.search(r"</head\s*>", original_content, flags=re.IGNORECASE)
            if not head_close:
                raise RuntimeError(
                    "Cannot build the Portuguese attention page because its HTML "
                    "contains neither a <title> nor a closing <head> element."
                )
            updated = (
                original_content[:head_close.start()]
                + f"<title>{title_html}</title>\n"
                + original_content[head_close.start():]
            )

        body_pattern = re.compile(
            r"(<body\b[^>]*>).*?(</body\s*>)",
            re.IGNORECASE | re.DOTALL,
        )
        if not body_pattern.search(updated):
            raise RuntimeError(
                "Cannot build the Portuguese attention page because its HTML has "
                "no complete <body> element."
            )
        return body_pattern.sub(
            lambda match: f"{match.group(1)}\n{body_html}\n{match.group(2)}",
            updated,
            count=1,
        )

    def _enforce_teaching_notes_title(self, content: str) -> str:
        title_translations = {
            "PTBR": {
                "Teaching Notes and Student Outreach": "Plano de Aula e de Contato Com Os Estudantes",
                "Teaching Notes": "Notas de Ensino",
            },
            "SPA": {
                "Teaching Notes and Student Outreach": "Notas de enseñanza y contacto con los estudiantes",
                "Teaching Notes": "Notas de enseñanza",
            },
            "FRA": {
                "Teaching Notes and Student Outreach": "Notes pédagogiques et suivi des étudiants",
                "Teaching Notes": "Notes pédagogiques",
            },
        }
        translations = title_translations.get(self.target_language)
        if not translations:
            return content

        content = content.replace(
            "Teaching Notes and Student Outreach",
            translations["Teaching Notes and Student Outreach"],
        )

        # The short name is common prose, so only replace it when it is a
        # standalone element value or an exact title attribute.
        short_title = translations["Teaching Notes"]
        content = re.sub(
            r"(?<=>)(\s*)Teaching Notes(\s*)(?=<)",
            lambda match: f"{match.group(1)}{short_title}{match.group(2)}",
            content,
        )
        content = re.sub(
            r"(\btitle\s*=\s*['\"])Teaching Notes(['\"])",
            lambda match: f"{match.group(1)}{short_title}{match.group(2)}",
            content,
            flags=re.IGNORECASE,
        )
        return content

    def _apply_teaching_notes_accordion_rules(
        self,
        original_content: str,
        translated_content: str,
    ) -> str:
        """Install canonical Release Notes and preserve evaluation guidance."""
        release_notes = self.RELEASE_NOTES_TRANSLATIONS.get(self.target_language)
        if not release_notes:
            return translated_content

        original_soup = BeautifulSoup(original_content, "html.parser")
        translated_soup = BeautifulSoup(translated_content, "html.parser")
        original_details = original_soup.find_all("details")
        translated_details = translated_soup.find_all("details")

        for index, original_tag in enumerate(original_details):
            if index >= len(translated_details):
                break
            original_summary = original_tag.find("summary", recursive=False)
            if not original_summary:
                continue

            original_title = original_summary.get_text(" ", strip=True).casefold()
            translated_tag = translated_details[index]

            if original_title == "release notes":
                translated_summary = translated_tag.find("summary", recursive=False)
                if not translated_summary:
                    continue

                summary_strings = list(translated_summary.find_all(string=True))
                if summary_strings:
                    summary_strings[0].replace_with(release_notes["title"])
                    for extra_string in summary_strings[1:]:
                        extra_string.extract()
                else:
                    translated_summary.append(release_notes["title"])

                for child in list(translated_tag.children):
                    if child is not translated_summary:
                        child.extract()

                source_container = original_tag.find("div", recursive=False)
                container = translated_soup.new_tag("div")
                if source_container:
                    container.attrs = dict(source_container.attrs)
                paragraph = translated_soup.new_tag("p")
                paragraph.string = release_notes["content"]
                container.append(paragraph)
                translated_tag.append(container)
                self._log(
                    "[Controller] Installed canonical translated Release Notes "
                    f"content for {self.target_language}"
                )

            elif original_title == self.INSTRUCTOR_EVALUATION_ACCORDION_TITLE.casefold():
                english_copy = BeautifulSoup(
                    str(original_tag),
                    "html.parser",
                ).find("details")
                if english_copy:
                    translated_tag.replace_with(english_copy)
                    self._log(
                        "[Controller] Preserved Course Considerations for "
                        "Instructor Evaluation in English"
                    )

        return str(translated_soup)

    def _is_already_translated(self, filepath: str, ext: str) -> bool:
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            if ext in ["html", "xml", "qti"]:
                soup = BeautifulSoup(content, 'html.parser')
                text = soup.get_text(separator=' ').lower()
            else:
                text = content.lower()
                
            words = re.findall(r'\b[a-z]+\b', text)
            if len(words) < 10: return False
                
            en_stopwords = {"the", "and", "to", "of", "a", "in", "is", "that", "it", "with", "as", "for", "on", "this", "be"}
            pt_stopwords = {"de", "que", "o", "e", "do", "da", "em", "um", "para", "com", "nao", "os", "uma", "as", "se"}
            es_stopwords = {"de", "que", "el", "en", "y", "a", "los", "se", "del", "las", "un", "por", "con", "no", "una"}
            fr_stopwords = {"de", "la", "le", "les", "des", "un", "une", "et", "a", "en", "que", "qui", "pour", "dans", "est"}
            
            en_count = sum(1 for w in words if w in en_stopwords)
            target_stopwords = {
                "PTBR": pt_stopwords,
                "SPA": es_stopwords,
                "FRA": fr_stopwords,
            }[self.target_language]
            target_count = sum(1 for w in words if w in target_stopwords)
                
            if target_count > (en_count + 5): return True
            return False
        except Exception:
            return False

    def _extract_page_title(self, content: str, ext: str) -> str:
        try:
            if ext in ["html", "xml", "qti"]:
                soup = BeautifulSoup(content, 'xml' if ext in ['xml', 'qti'] else 'html.parser')
                edtech_title = soup.find(id='edtech-meta-title')
                if edtech_title and edtech_title.get_text(strip=True):
                    return edtech_title.get_text(strip=True)
                title_tag = soup.find('title')
                if title_tag and title_tag.text:
                    return title_tag.text.strip()
                assessment_tag = soup.find('assessment')
                if assessment_tag and assessment_tag.get('title'):
                    return assessment_tag.get('title').strip()
                for field_entry in soup.find_all('fieldentry'):
                    field_label = field_entry.find_previous_sibling('fieldlabel')
                    if (
                        field_label
                        and field_label.get_text(strip=True) == 'bank_title'
                        and field_entry.get_text(strip=True)
                    ):
                        return field_entry.get_text(strip=True)
                object_bank = soup.find('objectbank')
                if object_bank and object_bank.get('title'):
                    return object_bank.get('title').strip()
        except Exception:
            pass
        return ""

    def _log_office_document_outcome(
        self,
        status: str,
        document_type: str,
        filepath: str,
        translated_nodes: int = 0,
        translated_parts: int = 0,
        detail: str = "",
    ):
        outcome = {
            "status": status,
            "document_type": document_type.upper(),
            "filepath": os.path.abspath(filepath),
            "translated_nodes": translated_nodes,
            "translated_parts": translated_parts,
            "detail": detail,
        }
        self._log(
            "[System] OfficeDocumentOutcome: "
            + json.dumps(outcome, ensure_ascii=False)
        )

    def _process_office_document(
        self,
        filepath: str,
        target_filepath: str,
        ext: str,
        bot,
        outcome_filepath=None,
    ):
        document_type = ext.upper()
        reported_filepath = outcome_filepath or target_filepath
        self._log(f"Delegating {target_filepath} to {bot.__class__.__name__}")
        temporary_path = ""

        try:
            with open(target_filepath, "rb") as source_file:
                original_content = source_file.read()

            extracted_text = bot.extract_text(original_content)
            relevant_glossary = self.auditor.get_relevant_terms(extracted_text)
            relevant_scriptures = self.scripture_checker.get_scriptures_for_text(
                extracted_text
            )
            gemini_call_succeeded = False

            def mark_gemini_call_succeeded():
                nonlocal gemini_call_succeeded
                gemini_call_succeeded = True

            with track_successful_gemini_calls(mark_gemini_call_succeeded):
                result = bot.translate_document(
                    original_content,
                    relevant_glossary,
                    relevant_scriptures,
                    document_name=os.path.basename(filepath),
                )

            if result.outcome == "Translated" and not gemini_call_succeeded:
                raise RuntimeError(
                    f"{document_type} translation completed without a successful "
                    "Gemini XML-agent call."
                )
            if gemini_call_succeeded and result.content == original_content:
                raise RuntimeError(
                    f"{document_type} translation returned the source package unchanged."
                )

            if result.content != original_content:
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    delete=False,
                    dir=os.path.dirname(target_filepath),
                    prefix=f".{os.path.basename(target_filepath)}.",
                    suffix=".tmp",
                ) as temporary_file:
                    temporary_file.write(result.content)
                    temporary_path = temporary_file.name
                os.replace(temporary_path, target_filepath)
                temporary_path = ""

            status = "Success" if result.outcome == "Translated" else "Skipped"
            self._log_office_document_outcome(
                status,
                document_type,
                reported_filepath,
                result.translated_nodes,
                result.translated_parts,
                result.outcome,
            )
            self._log("Translation complete for this file.")

            if gemini_call_succeeded:
                title = os.path.basename(filepath)
                self._record_gemini_translation_page(title, reported_filepath)
                self._log(
                    f"[System] TranslatedPage: {title} | {reported_filepath}"
                )
            return result
        except Exception as exc:
            self._log_office_document_outcome(
                "Failed",
                document_type,
                reported_filepath,
                detail=str(exc),
            )
            raise
        finally:
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass

    def translate_office_documents(self, filepaths, progress_callback=None):
        """Translate a standalone DOCX/XLSX batch without changing its sources."""
        selected_paths = [os.path.abspath(os.fspath(path)) for path in filepaths]
        if not selected_paths:
            raise ValueError("Select at least one DOCX or XLSX file.")
        if len(selected_paths) > self.MAX_STANDALONE_OFFICE_DOCUMENTS:
            raise ValueError(
                "Select no more than "
                f"{self.MAX_STANDALONE_OFFICE_DOCUMENTS} documents at one time."
            )

        extensions = {
            os.path.splitext(path)[1].lower()
            for path in selected_paths
        }
        legacy_extensions = extensions & self.LEGACY_STANDALONE_OFFICE_EXTENSIONS
        if legacy_extensions:
            raise ValueError(
                "Older .doc and .xls files are not accepted. Convert or save them "
                "as current .docx or .xlsx files and try again."
            )
        unsupported_extensions = (
            extensions - self.SUPPORTED_STANDALONE_OFFICE_EXTENSIONS
        )
        if unsupported_extensions:
            formatted_extensions = ", ".join(sorted(unsupported_extensions))
            raise ValueError(
                "Only .docx and .xlsx documents are accepted. Unsupported file "
                f"type(s): {formatted_extensions or '(no extension)'}"
            )

        output_directory = os.path.join(
            self.hub_dir,
            self.STANDALONE_OFFICE_OUTPUT_DIRECTORY,
        )
        normalized_output_directory = os.path.normcase(
            os.path.abspath(output_directory)
        )
        if any(
            os.path.normcase(os.path.dirname(path)) == normalized_output_directory
            for path in selected_paths
        ):
            raise ValueError(
                "Select source documents outside the 'Word and Excel Translations' "
                "output folder so the originals remain untouched."
            )

        filenames = [os.path.basename(path).casefold() for path in selected_paths]
        duplicate_filenames = sorted({
            os.path.basename(path)
            for path in selected_paths
            if filenames.count(os.path.basename(path).casefold()) > 1
        })
        if duplicate_filenames:
            raise ValueError(
                "Documents selected together must have unique filenames because "
                "all translated files use one output folder. Duplicate filename(s): "
                + ", ".join(duplicate_filenames)
            )

        results = []
        total = len(selected_paths)
        for index, source_path in enumerate(selected_paths, start=1):
            extension = os.path.splitext(source_path)[1].lower()
            document_type = extension[1:]
            destination_path = os.path.join(
                output_directory,
                os.path.basename(source_path),
            )
            record = {
                "source_path": source_path,
                "output_path": destination_path,
                "document_type": document_type.upper(),
                "status": "Failed",
                "detail": "",
            }
            working_path = ""
            processing_called = False
            processing_succeeded = False

            try:
                if not os.path.isfile(source_path):
                    raise FileNotFoundError(f"File not found: {source_path}")
                os.makedirs(output_directory, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    delete=False,
                    dir=output_directory,
                    prefix=f".{os.path.basename(source_path)}.",
                    suffix=".tmp",
                ) as working_file:
                    working_path = working_file.name
                    with open(source_path, "rb") as source_file:
                        shutil.copyfileobj(source_file, working_file)

                bot = self.bots[document_type]
                processing_called = True
                result = self._process_office_document(
                    source_path,
                    working_path,
                    document_type,
                    bot,
                    outcome_filepath=destination_path,
                )
                processing_succeeded = True
                os.replace(working_path, destination_path)
                working_path = ""
                record["status"] = (
                    "Success" if result.outcome == "Translated" else "Skipped"
                )
                record["detail"] = result.outcome
            except Exception as exc:
                record["detail"] = str(exc)
                if not processing_called or processing_succeeded:
                    self._log_office_document_outcome(
                        "Failed",
                        document_type,
                        destination_path,
                        detail=str(exc),
                    )
            finally:
                if working_path and os.path.exists(working_path):
                    try:
                        os.remove(working_path)
                    except OSError:
                        pass

            results.append(record)
            if progress_callback:
                try:
                    progress_callback(index, total, dict(record))
                except Exception as exc:
                    self._log(
                        "[System] Office batch progress callback failed: "
                        f"{exc}"
                    )

        summary = {
            "results": results,
            "success_count": sum(
                result["status"] == "Success" for result in results
            ),
            "skipped_count": sum(
                result["status"] == "Skipped" for result in results
            ),
            "failure_count": sum(
                result["status"] == "Failed" for result in results
            ),
            "output_directories": [output_directory],
            "report_path": None,
            "report_error": "",
        }
        try:
            summary["report_path"] = self.update_excel_dashboard(
                report_name=(
                    "Office Documents "
                    f"{self.target_language} {datetime.now():%Y%m%d %H%M%S}"
                ),
                report_code=self.target_language,
                review_pages=[],
                excluded_sheets=(
                    "Dashboard",
                    "Bot Analysis",
                    "Raw Logs",
                    "Translated Pages",
                    "Translation Review",
                    "Link Actions",
                    "Commented Links",
                    "Missing Alt Texts",
                ),
            )
        except Exception as exc:
            summary["report_error"] = str(exc)
            self._log(f"[System] Office batch report generation failed: {exc}")
        return summary

    def process_file(self, filepath: str):
        target_filepath = self.workspace.get_target_filepath(filepath)

        if not os.path.exists(target_filepath):
            self._log(f"File not found: {target_filepath}")
            return

        if os.path.abspath(target_filepath) in getattr(
            self,
            "_w07_template_paths",
            set(),
        ):
            self._log(
                "Skipping Gemini translation for Canvas-template W07 assignment "
                f"file: {target_filepath}"
            )
            return

        ext = target_filepath.split('.')[-1].lower()
        if ext in ["ds_store"]:
            self._log(f"Skipping ignored system file: {filepath}")
            return

        if ext in ("docx", "xlsx"):
            bot = self.bots.get(ext)
            if not bot:
                self._log(
                    f"Skipping unsupported file architecture for extension '{ext}': "
                    f"{filepath}"
                )
                return
            self._process_office_document(filepath, target_filepath, ext, bot)
            return

        if ext == "html" and self.target_language == "PTBR":
            with open(target_filepath, "r", encoding="utf-8") as f:
                possible_attention_content = f.read()
            if self._is_attention_messaging_page(
                target_filepath,
                possible_attention_content,
            ):
                # process_directory() prepares this before concurrent work. The
                # extra call keeps direct --file processing safe and idempotent.
                self._prepare_attention_messaging_package()
                translated_content = self._build_attention_messaging_page(
                    possible_attention_content
                )
                BeautifulSoup(translated_content, "html.parser")
                self._log(
                    "Saving canonical Portuguese attention-page content to "
                    f"{target_filepath}"
                )
                with open(target_filepath, "w", encoding="utf-8") as f:
                    f.write(translated_content)
                self._log("Translation complete for this file.")
                translated_page_title = self._extract_page_title(translated_content, ext)
                if not translated_page_title:
                    translated_page_title = os.path.splitext(os.path.basename(filepath))[0]
                self._log(
                    f"[System] TranslatedPage: {translated_page_title} | "
                    f"{target_filepath}"
                )
                return
            
        is_setup_notes = "setup-notes" in target_filepath.lower()
        is_teaching_notes = self._is_teaching_notes_page(target_filepath)
        if is_setup_notes:
            self._log(f"Applying custom translation rules for setup notes page: {filepath}")

        bot = self.bots.get(ext)
        if not bot:
            self._log(f"Skipping unsupported file architecture for extension '{ext}': {filepath}")
            return

        if self._is_already_translated(target_filepath, ext):
            self._log(f"Skipping already translated file: {filepath}")
            return

        self._log(f"Delegating {target_filepath} to {bot.__class__.__name__}")
        
        with open(target_filepath, "r", encoding="utf-8") as f:
            original_content = f.read()

        is_edtech_page = bool(
            ext == "html"
            and BeautifulSoup(original_content, "html.parser").find(id="edtech-meta-title")
        )

        original_content = self.link_processor.clean_pre_translation_links(original_content, target_filepath, self._log)
        english_glossary_source = original_content
            
        relevant_glossary = self.auditor.get_relevant_terms(original_content)
        relevant_scriptures = self.scripture_checker.get_scriptures_for_text(original_content)
            
        if is_teaching_notes:
            # Apply teaching notes glossary depending on target language
            if self.target_language == "PTBR":
                custom_glossary = {
                    "Dashboard": "Painel de controle", "Courses": "Cursos", "Calendar": "Calendário", 
                    "Inbox": "Caixa de entrada", "History": "Histórico", "Help": "Ajuda", 
                    "Syllabus": "Programa", "Modules": "Módulos", "Announcements": "Avisos", 
                    "Grades": "Notas", "People": "Pessoas", "Assignments": "Tarefas", 
                    "Discussions": "Fóruns", "Files": "Arquivos", "Outcomes": "Objetivos", 
                    "Pages": "Páginas", "Quizzes": "Testes", "Rubrics": "Rubricas", 
                    "Settings": "Configurações", "Teaching Notes": "Notas de Ensino",
                    "Teaching Notes and Student Outreach": "Plano de Aula e de Contato com Estudantes"
                }
            elif self.target_language == "SPA":
                custom_glossary = {
                    "Dashboard": "Tablero", "Courses": "Cursos", "Calendar": "Calendario", 
                    "Inbox": "Bandeja de entrada", "History": "Historial", "Help": "Ayuda", 
                    "Syllabus": "Programa", "Modules": "Módulos", "Announcements": "Anuncios", 
                    "Grades": "Calificaciones", "People": "Personas", "Assignments": "Tareas", 
                    "Discussions": "Foros", "Files": "Archivos", "Outcomes": "Resultados", 
                    "Pages": "Páginas", "Quizzes": "Exámenes", "Rubrics": "Rúbricas", 
                    "Settings": "Configuraciones", "Teaching Notes": "Notas de enseñanza",
                    "Teaching Notes and Student Outreach": "Notas de enseñanza y contacto con estudiantes"
                }
            elif self.target_language == "FRA":
                custom_glossary = {
                    "Dashboard": "Tableau de bord", "Courses": "Cours", "Calendar": "Calendrier",
                    "Inbox": "Boîte de réception", "History": "Historique", "Help": "Aide",
                    "Syllabus": "Programme", "Modules": "Modules", "Announcements": "Annonces",
                    "Grades": "Notes", "People": "Personnes", "Assignments": "Devoirs",
                    "Discussions": "Discussions", "Files": "Fichiers", "Outcomes": "Résultats",
                    "Pages": "Pages", "Quizzes": "Questionnaires", "Rubrics": "Barèmes",
                    "Settings": "Paramètres", "Teaching Notes": "Notes pédagogiques",
                    "Teaching Notes and Student Outreach": "Notes pédagogiques et suivi des étudiants"
                }
            else:
                custom_glossary = {}

            if relevant_glossary:
                relevant_glossary.update(custom_glossary)
            else:
                relevant_glossary = custom_glossary

        page_title = self._extract_page_title(original_content, ext)
        if not page_title:
            page_title = os.path.splitext(os.path.basename(filepath))[0]

        gemini_call_succeeded = False

        def mark_gemini_call_succeeded():
            nonlocal gemini_call_succeeded
            gemini_call_succeeded = True

        if ext in ["xml", "qti"]:
            if self.target_language == "PTBR":
                original_content = re.sub(r'\bMissing\b', 'Não Entregue', original_content)
                original_content = re.sub(r'\bmissing\b', 'não entregue', original_content)
            elif self.target_language == "SPA":
                original_content = re.sub(r'\bMissing\b', 'No Entregado', original_content)
                original_content = re.sub(r'\bmissing\b', 'no entregado', original_content)
            elif self.target_language == "FRA":
                original_content = re.sub(r'\bMissing\b', 'Non remis', original_content)
                original_content = re.sub(r'\bmissing\b', 'non remis', original_content)
            with track_successful_gemini_calls(mark_gemini_call_succeeded):
                translated_content = bot.translate_xml_content(original_content, relevant_glossary, relevant_scriptures, page_title)
        elif ext == "txt":
            with track_successful_gemini_calls(mark_gemini_call_succeeded):
                translated_content = bot.translate_txt_content(original_content, relevant_glossary, relevant_scriptures)
        else:
            if is_setup_notes and hasattr(bot, 'set_system_prompt'):
                original_prompt = bot.system_prompt
                setup_examples = {
                    "PTBR": "'Modules / Módulos', 'Due / Prazo de entrega: Day/Dia', 'Available From / Disponível a partir de: N/A'",
                    "SPA": "'Modules / Módulos', 'Due / Fecha de entrega: Day/Día', 'Available From / Disponible desde: N/A'",
                    "FRA": "'Modules / Modules', 'Due / Échéance : Day/Jour', 'Available From / Disponible à partir de : N/A'",
                }
                target_name = language_config(self.target_language)["name"]
                custom_prompt = (
                    f"You are an expert HTML translator. For this specific 'setup notes' page, you must translate ONLY the text inside the table cells (<td> and <th> tags). "
                    f"Do NOT translate any headers, titles, or paragraphs outside the tables. "
                    f"Furthermore, instead of replacing the English text in the table cells, you must APPEND the {target_name} translation after the English text, separated by ' / ' (e.g., {setup_examples[self.target_language]}). "
                    f"Keep 'N/A' as is, and translate variables like 'Day' naturally into {target_name}. "
                    f"Do not modify tags or layout. Output strictly the HTML block."
                )
                bot.set_system_prompt(custom_prompt)
                try:
                    with track_successful_gemini_calls(mark_gemini_call_succeeded):
                        translated_content = bot.translate_html_content(original_content, relevant_glossary, relevant_scriptures, page_title)
                finally:
                    bot.set_system_prompt(original_prompt)
            elif is_teaching_notes or is_edtech_page:
                with track_successful_gemini_calls(mark_gemini_call_succeeded):
                    translated_content = bot.translate_html_content_in_chunks(
                        original_content,
                        relevant_glossary,
                        relevant_scriptures,
                        page_title,
                        preserve_details_titles=(
                            {
                                "Release Notes",
                                self.INSTRUCTOR_EVALUATION_ACCORDION_TITLE,
                            }
                            if is_teaching_notes
                            else None
                        ),
                    )
            else:
                with track_successful_gemini_calls(mark_gemini_call_succeeded):
                    translated_content = bot.translate_html_content(original_content, relevant_glossary, relevant_scriptures, page_title)

        if gemini_call_succeeded and translated_content == original_content:
            raise RuntimeError(
                f"Translation for {filepath} returned the source content unchanged."
            )

        title_corrected_content = self._enforce_teaching_notes_title(translated_content)
        if title_corrected_content != translated_content:
            self._log(f"[Controller] Enforced translated Teaching Notes title in {os.path.basename(filepath)}")
            translated_content = title_corrected_content
        
        # Enforce special accordion content independently of model behavior.
        if is_teaching_notes and ext == "html":
            try:
                translated_content = self._apply_teaching_notes_accordion_rules(
                    original_content,
                    translated_content,
                )
            except Exception as e:
                self._log(
                    "[Controller] Error: Could not enforce Teaching Notes "
                    f"accordion rules: {e}"
                )
                raise RuntimeError(
                    f"Teaching Notes accordion enforcement failed for {filepath}: {e}"
                ) from e

        cse_glossary_agents = getattr(self, "cse_glossary_agents", ())
        if cse_glossary_agents and not is_setup_notes:
            for glossary_agent in cse_glossary_agents:
                with track_successful_gemini_calls(mark_gemini_call_succeeded):
                    translated_content = glossary_agent.enforce(
                        english_glossary_source,
                        translated_content,
                        ext,
                        page_title,
                    )

        translated_content = self.link_processor.rewrite_church_links(translated_content)
        
        # Validation Check
        original_size = len(original_content.encode("utf-8"))
        translated_size = len(translated_content.encode("utf-8")) if translated_content else 0
        if not translated_content or translated_size < original_size * 0.2:
            self._log(f"[System] Error: Translation for {filepath} returned empty or dangerously short content. Restoring original.")
            with open(target_filepath, "w", encoding="utf-8") as f:
                f.write(original_content)
            raise RuntimeError(
                f"Translation for {filepath} returned empty or dangerously short content."
            )
            
        if ext in ["html", "xml", "qti"]:
            try:
                # Just verifying it parses without crashing
                BeautifulSoup(translated_content, 'xml' if ext in ['xml', 'qti'] else 'html.parser')
            except Exception as e:
                self._log(f"[System] Error: Translation for {filepath} produced invalid markup: {e}. Restoring original.")
                with open(target_filepath, "w", encoding="utf-8") as f:
                    f.write(original_content)
                raise RuntimeError(
                    f"Translation for {filepath} produced invalid markup: {e}"
                ) from e
                
        self._log(f"Saving translated content to {target_filepath}")
        with open(target_filepath, "w", encoding="utf-8") as f:
            f.write(translated_content)
            
        self._log("Translation complete for this file.")

        if gemini_call_succeeded:
            translated_page_title = self._extract_page_title(translated_content, ext)
            if not translated_page_title:
                translated_page_title = page_title
            self._record_gemini_translation_page(translated_page_title, target_filepath)
            self._log(
                f"[System] TranslatedPage: {translated_page_title} | "
                f"{target_filepath}"
            )

    def update_excel_dashboard(
        self,
        report_name=None,
        report_code=None,
        review_pages=None,
        excluded_sheets=None,
    ):
        if review_pages is None and getattr(self.workspace, "imscc_path", None):
            review_pages = self.get_gemini_translation_pages()
            if excluded_sheets is None:
                excluded_sheets = (
                    "Dashboard",
                    "Bot Analysis",
                    "Raw Logs",
                    "Translated Pages",
                    "Link Actions",
                    "Missing Alt Texts",
                )
        generator = DashboardGenerator(self.log_filepath, self.hub_dir, self.target_language)
        generate_kwargs = {
            "report_name": report_name,
            "report_code": report_code,
            "review_pages": review_pages,
            "excluded_sheets": excluded_sheets,
        }
        translation_id_registry = getattr(self, "translation_id_registry", None)
        if translation_id_registry is not None:
            generate_kwargs["translation_id_registry"] = translation_id_registry
        return generator.generate(self._log, **generate_kwargs)

    def present_checklist(self):
        print("\n" + "="*60)
        print(" TRANSLATION COMPLETE - POST-IMPORT CHECKLIST ")
        print("="*60)
        print("Please complete the following manual steps in Canvas after importing the translated IMSCC.")
        print("Press Enter to check off each item.\n")
        
        canvas_language = language_config(self.target_language)["canvas_language"]

        checklist = [
            "Import the translated .imscc course package into Canvas.",
            f"In Canvas Settings, change the course language to {canvas_language}.",
            "Go to Course Settings > Feature Options and DISABLE 'Improved Rubrics' (Rubricas melhoradas / Rúbricas mejoradas).",
            "Go to Gradebook Settings > Late Policies, check 'Automatically apply grade for missing submissions', and set it to 0%.",
            "In Grades > Settings > View Options, enable 'Notes' and 'Unpublished Assignments'.",
            "Remind Jenn Hunter to check the Setup Page.",
            "In Settings, add the Tutoring link to the Sidebar.",
            "Review the Translation Dashboard Report (in the Reports folder) for any warnings or untranslated items."
        ]
        for i, item in enumerate(checklist, 1):
            input(f"[ ] {i}. {item}\n    (Press Enter when done)")
            print(f"    ✅ Checked!\n")
            
        print("🎉 All post-translation steps completed! You're good to go!\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Course Translation Hub Controller Bot")
    parser.add_argument("--file", help="Specific file to translate")
    parser.add_argument("--dir", help="Directory folder to process")
    parser.add_argument("--imscc", help="IMSCC course package to process")
    parser.add_argument("--lang", choices=SUPPORTED_TARGET_LANGUAGES, help="Target Language")
    
    args = parser.parse_args()
    
    target_language = args.lang
    if not target_language:
        lang_input = input("Which language would you like to translate to? (Enter 'PTBR', 'SPA', or 'FRA'): ").strip().upper()
        if lang_input in SUPPORTED_TARGET_LANGUAGES:
            target_language = lang_input
        else:
            print("Invalid language selected. Defaulting to PTBR.")
            target_language = "PTBR"
            
    controller = TranslationController(target_language=target_language, input_dir=args.dir, imscc_path=args.imscc)
    
    if args.file:
        controller.process_file(args.file)
        controller.update_excel_dashboard()
        controller.present_checklist()
    elif args.dir or args.imscc:
        controller.process_directory()
        controller.update_excel_dashboard()
        controller.present_checklist()
    else:
        print("[Controller] Running in test mode. Please provide --file, --dir, or --imscc to process.")
        print("Example: python controller.py --imscc course.imscc")
