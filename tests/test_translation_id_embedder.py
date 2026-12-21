import io
import shutil
import sys
import unittest
import uuid
import zipfile
from pathlib import Path

from lxml import etree

APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.translation_id_embedder import (  # noqa: E402
    TranslationIdEmbedder,
    TranslationIdEmbeddingError,
)
from core.translation_id_registry import (  # noqa: E402
    LANGUAGES,
    TranslationIdRegistry,
    empty_language_instance,
)


def item(translation_id, item_type, stable_key, paths, placement):
    instances = {language: empty_language_instance(language) for language in LANGUAGES}
    instances["EN"]["title"] = stable_key
    return {
        "translation_id": translation_id,
        "short_id": translation_id.split("-", 1)[1],
        "item_type": item_type,
        "source_title": stable_key,
        "stable_key": stable_key,
        "package_paths": paths,
        "placement": placement,
        "retired": False,
        "instances": instances,
    }


class TranslationIdEmbedderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / "tests" / f"_translation_id_embed_{uuid.uuid4().hex}"
        self.root.mkdir(parents=True)
        self._write("wiki_content/page.html", "<html><body><p>Page</p></body></html>")
        self._write("assignment-1/assignment.html", "<html><body>Assignment</body></html>")
        self._write(
            "quiz-1/assessment_meta.xml",
            "<quiz><title>Quiz</title><description>&lt;p&gt;Quiz description&lt;/p&gt;</description></quiz>",
        )
        self._write(
            "discussion-1/topic_meta.xml",
            "<discussion_topic><title>Discussion</title><message>&lt;p&gt;Discuss&lt;/p&gt;</message></discussion_topic>",
        )
        self._write(
            "non_cc_assessments/bank.qti",
            "<questestinterop><objectbank ident='bank'><qtimetadata><qtimetadatafield><fieldlabel>bank_title</fieldlabel><fieldentry>QB: GS 170 Questions</fieldentry></qtimetadatafield></qtimetadata></objectbank></questestinterop>",
        )
        self._write_docx("web_resources/guide.docx")
        self._write("web_resources/image.png", "unchanged image bytes")
        self.registry = TranslationIdRegistry(
            "GS170",
            "123",
            [
                item("GS170-PG-001", "Page", "page", ["wiki_content/page.html"], "html_body_end"),
                item("GS170-AS-001", "Assignment", "assignment", ["assignment-1/assignment.html"], "assignment_html_body_end"),
                item("GS170-QZ-001", "Quiz", "quiz", ["quiz-1/assessment_meta.xml"], "quiz_description"),
                item("GS170-DI-001", "Discussion", "discussion", ["discussion-1/topic_meta.xml"], "discussion_visible_text_end"),
                item("GS170-QB-001", "Question Bank", "bank", ["non_cc_assessments/bank.qti"], "question_bank_title"),
                item("GS170-FI-001", "File", "guide", ["web_resources/guide.docx"], "docx_document_end_and_canvas_display_filename"),
                item("GS170-FI-002", "File", "image", ["web_resources/image.png"], "canvas_display_filename"),
                item("GS170-MO-001", "Module Header", "header", ["course_settings/module_meta.xml"], "module_meta_audit"),
            ],
        )

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def _write_docx(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Guide</w:t></w:r></w:p><w:sectPr/></w:body></w:document>',
            )
            archive.writestr("word/styles.xml", b"UNCHANGED-STYLES")
            archive.comment = b"preserve-comment"

    def test_embeds_every_supported_target_and_skips_registry_only_content(self):
        original_image = (self.root / "web_resources/image.png").read_bytes()
        result = TranslationIdEmbedder(self.root, self.registry).embed_all()

        self.assertEqual(result["embedded"], 6)
        self.assertEqual(result["skipped"], 2)
        self.assertIn(
            '<div id="TranslationID: GS170-PG-001"><p>Page</p></div></body>',
            (self.root / "wiki_content/page.html").read_text(encoding="utf-8"),
        )
        self.assertIn(
            '<div id="TranslationID: GS170-AS-001">Assignment</div></body>',
            (self.root / "assignment-1/assignment.html").read_text(encoding="utf-8"),
        )
        quiz = (self.root / "quiz-1/assessment_meta.xml").read_text(encoding="utf-8")
        self.assertEqual(etree.fromstring(quiz.encode()).findtext("description"),
                         '<div id="TranslationID: GS170-QZ-001"><p>Quiz description</p></div>')
        discussion = (self.root / "discussion-1/topic_meta.xml").read_text(encoding="utf-8")
        self.assertEqual(
            etree.fromstring(discussion.encode()).findtext("message"),
            '<div id="TranslationID: GS170-DI-001"><p>Discuss</p></div>',
        )
        self.assertNotIn("<p>TranslationID:", (self.root / "assignment-1/assignment.html").read_text(encoding="utf-8"))
        self.assertNotIn("&lt;p&gt;TranslationID:", discussion)
        bank = (self.root / "non_cc_assessments/bank.qti").read_text(encoding="utf-8")
        self.assertIn("QB: GS 170 Questions TranslationID: GS170-QB-001", bank)
        with zipfile.ZipFile(self.root / "web_resources/guide.docx") as archive:
            document = archive.read("word/document.xml").decode("utf-8")
            self.assertLess(document.index("TranslationID:"), document.index("<w:sectPr"))
            self.assertEqual(archive.read("word/styles.xml"), b"UNCHANGED-STYLES")
            self.assertEqual(archive.comment, b"preserve-comment")
        self.assertEqual((self.root / "web_resources/image.png").read_bytes(), original_image)

    def test_second_run_is_idempotent(self):
        embedder = TranslationIdEmbedder(self.root, self.registry)
        embedder.embed_all()
        result = embedder.embed_all()
        self.assertEqual(result["already_present"], 6)
        page = (self.root / "wiki_content/page.html").read_text(encoding="utf-8")
        self.assertEqual(page.count("TranslationID:"), 1)
        with zipfile.ZipFile(self.root / "web_resources/guide.docx") as archive:
            document = archive.read("word/document.xml").decode("utf-8")
        self.assertEqual(document.count("TranslationID:"), 1)

    def test_migrates_existing_page_quiz_and_syllabus_markers(self):
        syllabus = item("GS170-SY-001", "Syllabus", "syllabus", ["course_settings/syllabus.html"], "html_body_end")
        self.registry.items.append(syllabus)
        page = '<html><head><title>Page</title></head><body data-page="1">\n<div class="byui gs170"><p>&nbsp;Page</p></div>\n'
        self._write("wiki_content/page.html", page + '<p>TranslationID: GS170-PG-001</p></body></html>')
        quiz = '<div class="byui gs170"><ul><li>Quiz &amp; instructions</li></ul></div>'
        self._write("quiz-1/assessment_meta.xml",
                    '<quiz xmlns="urn:test"><description><![CDATA[' + quiz
                    + '<p>TranslationID: GS170-QZ-001</p>]]></description><points>3</points></quiz>')
        syllabus_body = '<div id="overview"><a href="#overview">Overview</a></div>'
        self._write("course_settings/syllabus.html", '<body>' + syllabus_body + '</body>')
        assignment_body = '<div class="byui gs170"><p>Submit work</p></div>'
        self._write("assignment-1/assignment.html", '<body>' + assignment_body + '<p>TranslationID: GS170-AS-001</p></body>')
        self._write(
            "discussion-1/topic_meta.xml",
            '<discussion_topic><title>Discussion</title><message>&lt;p&gt;Discuss&lt;/p&gt;&lt;p&gt;TranslationID: GS170-DI-001&lt;/p&gt;</message></discussion_topic>',
        )
        embedder = TranslationIdEmbedder(self.root, self.registry)
        embedder.embed_all()
        def read(relative):
            return (self.root / relative).read_text(encoding="utf-8")
        self.assertEqual(read("wiki_content/page.html"),
                         page.replace("<div ", '<div id="TranslationID: GS170-PG-001" ') + "</body></html>")
        self.assertEqual(read("assignment-1/assignment.html"),
                         '<body>' + assignment_body.replace("<div ", '<div id="TranslationID: GS170-AS-001" ') + '</body>')
        meta = etree.fromstring(read("quiz-1/assessment_meta.xml").encode())
        self.assertEqual(meta.findtext("{*}description"), quiz.replace("<div ", '<div id="TranslationID: GS170-QZ-001" '))
        self.assertEqual(meta.findtext("{*}points"), "3")
        disc_meta = etree.fromstring(read("discussion-1/topic_meta.xml").encode())
        self.assertEqual(disc_meta.findtext("{*}message"), '<div id="TranslationID: GS170-DI-001"><p>Discuss</p></div>')
        self.assertEqual(read("course_settings/syllabus.html"),
                         '<body><div id="TranslationID: GS170-SY-001">' + syllabus_body + '</div></body>')
        self.assertEqual(embedder.embed_all()["embedded"], 0)
        self._write("wiki_content/page.html", page + '<p>TranslationID: GS170-PG-001</p></body></html>')
        with self.assertRaisesRegex(TranslationIdEmbeddingError, "outer content div"):
            embedder.validate_all()

    def test_empty_quiz_instructions(self):
        for description in ("", "<description/>"):
            with self.subTest(description=description):
                path = "quiz-1/assessment_meta.xml"
                self._write(path, '<quiz xmlns="urn:canvas"><title>Quiz</title>' + description + '</quiz>')
                TranslationIdEmbedder(self.root, self.registry).embed_all()
                self.assertEqual(etree.parse(str(self.root / path)).findtext("{urn:canvas}description"),
                                 '<div id="TranslationID: GS170-QZ-001"></div>')

    def test_conflicting_marker_blocks_without_overwrite(self):
        path = self.root / "wiki_content/page.html"
        original = "<html><body>TranslationID: GS170-PG-999</body></html>"
        path.write_text(original, encoding="utf-8")
        with self.assertRaisesRegex(TranslationIdEmbeddingError, "Different Translation ID"):
            TranslationIdEmbedder(self.root, self.registry).embed_all()
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_missing_required_target_blocks(self):
        (self.root / "quiz-1/assessment_meta.xml").unlink()
        with self.assertRaisesRegex(TranslationIdEmbeddingError, "No registered package target"):
            TranslationIdEmbedder(self.root, self.registry).embed_all()

    def test_validation_detects_removed_marker(self):
        embedder = TranslationIdEmbedder(self.root, self.registry)
        embedder.embed_all()
        (self.root / "assignment-1/assignment.html").write_text(
            "<html><body>Assignment</body></html>", encoding="utf-8"
        )
        with self.assertRaisesRegex(TranslationIdEmbeddingError, "outer content div"):
            embedder.validate_all()

    def test_announcement_xml_topic_uses_outer_content_div(self):
        self._write(
            "announcement-1.xml",
            '<topic xmlns="http://www.imsglobal.org/xsd/imsccv1p1/imsdt_v1p1">'
            '<title>Register</title>'
            '<text texttype="text/html">&lt;p&gt;Register now&lt;/p&gt;</text>'
            '</topic>',
        )
        self.registry.items.append(
            item("GS170-AN-001", "Announcement", "ann", ["announcement-1.xml"], "announcement_visible_text_end")
        )
        embedder = TranslationIdEmbedder(self.root, self.registry)
        embedder.embed_all()
        xml_text = (self.root / "announcement-1.xml").read_text(encoding="utf-8")
        self.assertEqual(
            etree.fromstring(xml_text.encode()).findtext("{*}text"),
            '<div id="TranslationID: GS170-AN-001"><p>Register now</p></div>',
        )
        self.assertNotIn("&lt;p&gt;TranslationID:", xml_text)
        self.assertEqual(embedder.embed_all()["embedded"], 0)

    def test_rubrics_are_finalized_by_identifier_without_touching_grading_xml(self):
        name = "course_settings/rubrics.xml"
        original = """<r:rubrics xmlns:r="urn:canvas"><!-- preserve -->
          <r:rubric identifier="two"><r:title>Deux</r:title><r:criteria><r:criterion>
            <r:points>3</r:points><r:ratings><![CDATA[rating & scale]]></r:ratings>
          </r:criterion></r:criteria></r:rubric>
          <r:rubric identifier="one"><r:title>Un &amp; autres</r:title></r:rubric>
        </r:rubrics>"""
        self._write(name, original)
        path = self.root / name
        before = path.read_bytes()
        rubrics = [
            {**item(f"GS170-RU-00{index}", "Rubric", f"rubric:{identifier}", [name], "rubric_title"),
             "rubric_identifier": identifier}
            for index, identifier in enumerate(("one", "two"), 1)
        ]
        registry = TranslationIdRegistry("GS170", "123", rubrics)
        embedder = TranslationIdEmbedder(self.root, registry, language="FRA")
        embedder.embed_all(include_rubrics=False)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(embedder.embed_all()["embedded"], 2)
        after = path.read_bytes()
        parsed = etree.fromstring(after)
        self.assertEqual(parsed[0].text, " preserve ")
        self.assertEqual(
            parsed.findall(".//{urn:canvas}title")[0].text,
            "Deux — TranslationID: GS170-RU-002",
        )
        self.assertEqual(
            etree.tostring(parsed.find(".//{urn:canvas}criteria")),
            etree.tostring(etree.fromstring(before).find(".//{urn:canvas}criteria")),
        )
        self.assertIn(b"<![CDATA[rating & scale]]>", after)
        self.assertEqual(registry.items[0]["instances"]["FRA"]["title"], "Un & autres")
        self.assertEqual(embedder.embed_all()["already_present"], 2)
        self.assertEqual(path.read_bytes(), after)

        path.write_bytes(before.replace(b"Un &amp; autres", b"Un TranslationID: GS170-RU-999"))
        conflict = path.read_bytes()
        with self.assertRaisesRegex(TranslationIdEmbeddingError, "conflicting"):
            embedder.embed_all()
        self.assertEqual(path.read_bytes(), conflict)


if __name__ == "__main__":
    unittest.main()

