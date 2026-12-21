import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


APP_DIR = Path(__file__).resolve().parents[1] / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from core.translation_id_registry import (  # noqa: E402
    TranslationIdRegistry,
    TranslationIdRegistryBuilder,
    TranslationIdRegistryError,
)


class TranslationIdRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.root = Path(self.temp_dir.name)
        self._write_fixture()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write(self, relative_path, content):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _write_fixture(self):
        self._write(
            "imsmanifest.xml",
            """<?xml version="1.0" encoding="utf-8"?>
<manifest identifier="manifest-1">
  <resources>
    <resource identifier="syllabus-resource" intendeduse="syllabus"
      type="associatedcontent/imscc_xmlv1p1/learning-application-resource"
      href="course_settings/syllabus.html">
      <file href="course_settings/syllabus.html" />
    </resource>
    <resource identifier="page-attention" type="webcontent"
      href="wiki_content/attention-messaging-instructors-and-graders.html">
      <file href="wiki_content/attention-messaging-instructors-and-graders.html" />
    </resource>
    <resource identifier="page-setup" type="webcontent"
      href="wiki_content/setup-notes.html">
      <file href="wiki_content/setup-notes.html" />
    </resource>
    <resource identifier="assignment-w07"
      type="associatedcontent/imscc_xmlv1p1/learning-application-resource"
      href="assignment-w07/w07-end-of-course-evaluation.html">
      <file href="assignment-w07/w07-end-of-course-evaluation.html" />
      <file href="assignment-w07/assignment_settings.xml" />
    </resource>
    <resource identifier="discussion-1"
      type="associatedcontent/imscc_xmlv1p1/learning-application-resource"
      href="discussion-1/discussion.html">
      <file href="discussion-1/discussion.html" />
      <file href="discussion-1/assignment_settings.xml" />
    </resource>
    <resource identifier="quiz-1" type="imsqti_xmlv1p2/imscc_xmlv1p1/assessment">
      <file href="quiz-1/assessment_meta.xml" />
      <file href="quiz-1/assessment_qti.xml" />
    </resource>
    <resource identifier="quiz-1-meta"
      type="associatedcontent/imscc_xmlv1p1/learning-application-resource"
      href="quiz-1/assessment_meta.xml">
      <file href="quiz-1/assessment_meta.xml" />
    </resource>
    <resource identifier="bank-1"
      type="associatedcontent/imscc_xmlv1p1/learning-application-resource"
      href="non_cc_assessments/bank-1.xml.qti">
      <file href="non_cc_assessments/bank-1.xml.qti" />
    </resource>
    <resource identifier="file-1" type="webcontent"
      href="web_resources/guide.docx">
      <file href="web_resources/guide.docx" />
    </resource>
    <resource identifier="file-2" type="webcontent"
      href="web_resources/image.png">
      <file href="web_resources/image.png" />
    </resource>
  </resources>
</manifest>
""",
        )
        self._write(
            "course_settings/module_meta.xml",
            """<modules>
  <module identifier="module-1">
    <title>Week 01</title>
    <items>
      <item identifier="header-1"><content_type>ContextModuleSubHeader</content_type><title>Midweek</title></item>
      <item identifier="module-page"><content_type>WikiPage</content_type><title>Attention</title><identifierref>page-attention</identifierref></item>
      <item identifier="external-1"><content_type>ExternalUrl</content_type><title>Reference Site</title><url>https://example.test</url></item>
      <item identifier="tool-1"><content_type>ExternalTool</content_type><title>Practice Tool</title></item>
      <item identifier="module-w07"><content_type>Assignment</content_type><title>W07 End-of-Course Evaluation</title><identifierref>assignment-w07</identifierref></item>
      <item identifier="module-quiz"><content_type>Quizzes::Quiz</content_type><title>W01 Quiz</title><identifierref>quiz-1</identifierref></item>
    </items>
  </module>
</modules>""",
        )
        self._write(
            "course_settings/assignment_groups.xml",
            """<assignmentGroups><assignmentGroup identifier="group-1"><title>Week 01 Assignments</title></assignmentGroup></assignmentGroups>""",
        )
        self._write(
            "course_settings/grading_standards.xml",
            """<gradingStandards><gradingStandard identifier="standard-1"><title>Standard</title></gradingStandard></gradingStandards>""",
        )
        self._write(
            "course_settings/rubrics.xml",
            """<rubrics><rubric identifier="rubric-1"><title>Project Rubric</title></rubric></rubrics>""",
        )
        self._write("course_settings/context.xml", "<context><course_id>123</course_id></context>")
        self._write("course_settings/course_settings.xml", "<course><course_code>GS 170</course_code></course>")
        self._write(
            "course_settings/files_meta.xml",
            """<fileMeta><files><file identifier="file-1"><display_name>Study Guide.docx</display_name></file><file identifier="file-2"><display_name>Diagram.png</display_name></file></files></fileMeta>""",
        )
        self._write("course_settings/media_tracks.xml", "<mediaTracks />")
        self._write("course_settings/syllabus.html", "<html><body>Syllabus</body></html>")
        self._write(
            "wiki_content/attention-messaging-instructors-and-graders.html",
            "<html><head><title>Attention: Messaging Instructors and Graders</title></head><body>Attention</body></html>",
        )
        self._write(
            "wiki_content/setup-notes.html",
            "<html><head><title>Setup Notes</title></head><body>Setup</body></html>",
        )
        self._write(
            "assignment-w07/assignment_settings.xml",
            "<assignment identifier='assignment-w07'><title>W07 End-of-Course Evaluation</title></assignment>",
        )
        self._write(
            "assignment-w07/w07-end-of-course-evaluation.html",
            "<html><body>Evaluation</body></html>",
        )
        self._write(
            "discussion-1/assignment_settings.xml",
            "<assignment identifier='discussion-1'><title>W01 Discussion</title></assignment>",
        )
        self._write("discussion-1/discussion.html", "<html><body>Discuss</body></html>")
        self._write(
            "quiz-1/assessment_meta.xml",
            "<quiz identifier='quiz-1'><title>W01 Quiz</title></quiz>",
        )
        self._write("quiz-1/assessment_qti.xml", "<questestinterop />")
        self._write("non_cc_assessments/quiz-1.xml.qti", "<questestinterop />")
        self._write(
            "non_cc_assessments/bank-1.xml.qti",
            """<questestinterop><objectbank ident="bank-1"><qtimetadata><qtimetadatafield><fieldlabel>bank_title</fieldlabel><fieldentry>QB: GS 170 W01 Questions</fieldentry></qtimetadatafield></qtimetadata></objectbank></questestinterop>""",
        )
        self._write("web_resources/guide.docx", "not-a-real-docx")
        self._write("web_resources/image.png", "image")

    def _build(self, existing=None):
        return TranslationIdRegistryBuilder(
            self.root,
            "GS 170",
            source_course_id="123",
            existing_registry=existing,
        ).build()

    def test_builds_complete_logical_inventory_with_grouped_components(self):
        registry = self._build()
        by_key = {item["stable_key"]: item for item in registry.items}

        expected_keys = {
            "manifest:manifest-1",
            "manifest:page-attention",
            "manifest:page-setup",
            "manifest:assignment-w07",
            "manifest:discussion-1",
            "manifest:quiz-1",
            "manifest:bank-1",
            "manifest:file-1",
            "manifest:file-2",
            "module:module-1",
            "module-item:header-1",
            "module-item:external-1",
            "module-item:tool-1",
            "assignment-group:group-1",
            "grading-standard:standard-1",
            "rubric:rubric-1",
            "metadata:course-metadata",
            "metadata:course-settings",
            "metadata:file-metadata",
            "metadata:media-metadata",
        }
        self.assertTrue(expected_keys.issubset(by_key))
        self.assertEqual(by_key["manifest:assignment-w07"]["item_type"], "Assignment")
        self.assertEqual(by_key["manifest:discussion-1"]["item_type"], "Discussion")
        self.assertEqual(by_key["manifest:bank-1"]["item_type"], "Question Bank")
        self.assertEqual(by_key["manifest:file-1"]["source_title"], "Study Guide.docx")
        self.assertIn(
            "non_cc_assessments/quiz-1.xml.qti",
            by_key["manifest:quiz-1"]["package_paths"],
        )
        self.assertNotIn("manifest:quiz-1-meta", by_key)
        self.assertEqual(registry.course_code, "GS170")
        self.assertEqual(registry.source_course_id, "123")
        self.assertEqual(set(by_key["manifest:page-attention"]["instances"]), {"EN", "PTBR", "SPA", "FRA"})

    def test_inventory_and_allocation_are_deterministic(self):
        first = self._build().to_dict()
        first["items"].reverse()
        second = self._build().to_dict()
        self.assertEqual(
            sorted((item["stable_key"], item["translation_id"]) for item in first["items"]),
            sorted((item["stable_key"], item["translation_id"]) for item in second["items"]),
        )

    def test_groups_byte_identical_assessment_image_copies_with_canonical_file(self):
        manifest_path = self.root / "imsmanifest.xml"
        manifest = manifest_path.read_text(encoding="utf-8")
        manifest = manifest.replace(
            "  </resources>",
            "    <resource identifier=\"assessment-image-copy\" type=\"webcontent\" "
            "href=\"web_resources/assessment_questions/image.png\">"
            "<file href=\"web_resources/assessment_questions/image.png\" />"
            "</resource>\n  </resources>",
        )
        manifest_path.write_text(manifest, encoding="utf-8")
        self._write("web_resources/assessment_questions/image.png", "image")

        registry = self._build()
        by_key = {item["stable_key"]: item for item in registry.items}

        self.assertNotIn("manifest:assessment-image-copy", by_key)
        canonical = by_key["manifest:file-2"]
        self.assertIn(
            "web_resources/assessment_questions/image.png",
            canonical["package_paths"],
        )
        self.assertEqual(
            canonical["duplicate_package_paths"],
            ["web_resources/assessment_questions/image.png"],
        )

    def test_reuses_ids_never_renumbers_and_never_reuses_retired_sequence(self):
        first = self._build()
        original = {
            item["stable_key"]: item["translation_id"] for item in first.items
        }
        setup_path = self.root / "wiki_content" / "setup-notes.html"
        setup_path.unlink()
        manifest_path = self.root / "imsmanifest.xml"
        manifest = manifest_path.read_text(encoding="utf-8")
        manifest = manifest.replace(
            "    <resource identifier=\"page-setup\" type=\"webcontent\"\n"
            "      href=\"wiki_content/setup-notes.html\">\n"
            "      <file href=\"wiki_content/setup-notes.html\" />\n"
            "    </resource>\n",
            "",
        ).replace(
            "  </resources>",
            "    <resource identifier=\"page-new\" type=\"webcontent\" href=\"wiki_content/new-page.html\"><file href=\"wiki_content/new-page.html\" /></resource>\n  </resources>",
        )
        manifest_path.write_text(manifest, encoding="utf-8")
        self._write(
            "wiki_content/new-page.html",
            "<html><head><title>New Page</title></head><body>New</body></html>",
        )

        second = self._build(existing=first)
        current = {item["stable_key"]: item for item in second.items}
        for stable_key, translation_id in original.items():
            self.assertEqual(current[stable_key]["translation_id"], translation_id)
        self.assertTrue(current["manifest:page-setup"]["retired"])
        old_sequence = int(original["manifest:page-setup"].rsplit("-", 1)[1])
        new_sequence = int(current["manifest:page-new"]["translation_id"].rsplit("-", 1)[1])
        self.assertGreater(new_sequence, old_sequence)

    def test_reuses_correct_existing_marker(self):
        page = self.root / "wiki_content" / "attention-messaging-instructors-and-graders.html"
        for body in ('Attention<p>TranslationID: GS170-PG-027</p>',
                     '<div class="byui gs170" id="TranslationID: GS170-PG-027">Attention</div>'):
            with self.subTest(body=body):
                page.write_text(f"<html><body>{body}</body></html>", encoding="utf-8")
                registry = self._build()
                item = next(item for item in registry.items if item["stable_key"] == "manifest:page-attention")
                self.assertEqual(item["translation_id"], "GS170-PG-027")

    def test_rubric_markers_are_scoped_and_reserved_before_allocating_ids(self):
        self._write(
            "course_settings/rubrics.xml",
            """<rubrics xmlns="http://canvas.instructure.com/xsd/cccv1p0">
              <rubric identifier="plain"><title>Alpha</title></rubric>
              <rubric identifier="marked"><title>Project — TranslationID: GS170-RU-001</title></rubric>
              <rubric identifier="other"><title>Workshop — TranslationID: GS170-RU-008</title></rubric>
            </rubrics>""",
        )
        records = {item["stable_key"]: item for item in self._build().items}
        self.assertEqual(records["rubric:marked"]["translation_id"], "GS170-RU-001")
        self.assertEqual(records["rubric:marked"]["source_title"], "Project")
        self.assertEqual(records["rubric:marked"]["placement"], "rubric_title")
        self.assertEqual(records["rubric:other"]["translation_id"], "GS170-RU-008")
        self.assertEqual(records["rubric:plain"]["translation_id"], "GS170-RU-009")

    def test_existing_rubric_ids_survive_a_marked_reexport_with_new_identifier(self):
        first = self._build()
        original = next(item for item in first.items if item["item_type"] == "Rubric")
        self._write(
            "course_settings/rubrics.xml",
            f'<rubrics><rubric identifier="new-export-key"><title>Project Rubric — TranslationID: '
            f'{original["translation_id"]}</title></rubric></rubrics>',
        )
        rubrics = [item for item in self._build(existing=first).items if item["item_type"] == "Rubric"]
        self.assertEqual(len(rubrics), 1)
        self.assertEqual(rubrics[0]["translation_id"], original["translation_id"])
        self.assertEqual(rubrics[0]["rubric_identifier"], "new-export-key")

    def test_blocks_conflicting_markers_and_duplicate_ids(self):
        page = self.root / "wiki_content" / "attention-messaging-instructors-and-graders.html"
        page.write_text(
            "<html><body><p>TranslationID: GS170-PG-001</p><p>TranslationID: GS170-PG-002</p></body></html>",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(TranslationIdRegistryError, "conflicting Translation IDs"):
            self._build()

        registry = self._build_after_removing_markers(page)
        duplicate = registry.to_dict()
        duplicate["items"][1]["translation_id"] = duplicate["items"][0]["translation_id"]
        duplicate["items"][1]["short_id"] = duplicate["items"][0]["short_id"]
        duplicate["items"][1]["item_type"] = duplicate["items"][0]["item_type"]
        with self.assertRaisesRegex(TranslationIdRegistryError, "Duplicate Translation ID"):
            TranslationIdRegistry.from_dict(duplicate)

    def _build_after_removing_markers(self, page):
        page.write_text("<html><body>Attention</body></html>", encoding="utf-8")
        return self._build()

    def test_atomic_round_trip_and_language_update_preserve_other_languages(self):
        registry = self._build()
        target = self.root / "registry" / "translation_ids.json"
        saved = registry.save(target)
        self.assertEqual(saved, str(target.resolve()))
        loaded = TranslationIdRegistry.load(target)
        translation_id = loaded.items[0]["translation_id"]
        before_ptbr = dict(loaded.items[0]["instances"]["PTBR"])
        loaded.update_instance(
            translation_id,
            "SPA",
            course_id="456",
            title="Título",
            presence="present",
            id_status="verified",
        )
        self.assertEqual(loaded.items[0]["instances"]["PTBR"], before_ptbr)
        self.assertEqual(loaded.items[0]["instances"]["SPA"]["course_id"], "456")
        self.assertFalse(any(target.parent.glob("*.tmp")))
        json.loads(target.read_text(encoding="utf-8"))

    def test_classifies_imsdt_topics_with_announcement_topic_meta_as_announcements(self):
        manifest_path = self.root / "imsmanifest.xml"
        manifest = manifest_path.read_text(encoding="utf-8")
        manifest = manifest.replace(
            "  </resources>",
            '    <resource identifier="ann-topic-1" type="imsdt_xmlv1p1">\n'
            '      <file href="ann-topic-1.xml" />\n'
            '      <dependency identifierref="ann-meta-1" />\n'
            "    </resource>\n"
            '    <resource identifier="ann-meta-1" type="associatedcontent/imscc_xmlv1p1/learning-application-resource" href="ann-meta-1.xml">\n'
            '      <file href="ann-meta-1.xml" />\n'
            "    </resource>\n"
            '    <resource identifier="disc-topic-1" type="imsdt_xmlv1p1">\n'
            '      <file href="disc-topic-1.xml" />\n'
            '      <dependency identifierref="disc-meta-1" />\n'
            "    </resource>\n"
            '    <resource identifier="disc-meta-1" type="associatedcontent/imscc_xmlv1p1/learning-application-resource" href="disc-meta-1.xml">\n'
            '      <file href="disc-meta-1.xml" />\n'
            "    </resource>\n"
            "  </resources>",
        )
        manifest_path.write_text(manifest, encoding="utf-8")
        self._write(
            "ann-topic-1.xml",
            "<topic><title>Use Your Program Plan to Register For Your Next Class</title><text>Register soon.</text></topic>",
        )
        self._write(
            "ann-meta-1.xml",
            "<topicMeta identifier='ann-meta-1'><topic_id>ann-topic-1</topic_id><title>Use Your Program Plan to Register For Your Next Class</title><type>announcement</type></topicMeta>",
        )
        self._write(
            "disc-topic-1.xml",
            "<topic><title>W01 Icebreaker</title><text>Introduce yourself.</text></topic>",
        )
        self._write(
            "disc-meta-1.xml",
            "<topicMeta identifier='disc-meta-1'><topic_id>disc-topic-1</topic_id><title>W01 Icebreaker</title><type>topic</type></topicMeta>",
        )

        registry = self._build()
        by_key = {item["stable_key"]: item for item in registry.items}

        ann = by_key["manifest:ann-topic-1"]
        self.assertEqual(ann["item_type"], "Announcement")
        self.assertEqual(ann["placement"], "announcement_visible_text_end")
        self.assertEqual(ann["translation_id"], "GS170-AN-001")
        self.assertEqual(ann["package_paths"], ["ann-topic-1.xml"])
        self.assertNotIn("manifest:ann-meta-1", by_key)

        disc = by_key["manifest:disc-topic-1"]
        self.assertEqual(disc["item_type"], "Discussion")
        self.assertEqual(disc["placement"], "discussion_visible_text_end")
        self.assertTrue(disc["translation_id"].startswith("GS170-DI-"))
        self.assertNotIn("manifest:disc-meta-1", by_key)

    def test_classifies_discussion_titled_assignment_with_non_discussion_submission_as_assignment(self):
        manifest_path = self.root / "imsmanifest.xml"
        manifest = manifest_path.read_text(encoding="utf-8")
        manifest = manifest.replace(
            "  </resources>",
            """    <resource identifier="assign-disc-title"
      type="associatedcontent/imscc_xmlv1p1/learning-application-resource"
      href="assign-disc-title/w02-discussion-virtual-talent-show.html">
      <file href="assign-disc-title/w02-discussion-virtual-talent-show.html" />
      <file href="assign-disc-title/assignment_settings.xml" />
    </resource>
  </resources>""",
        )
        manifest_path.write_text(manifest, encoding="utf-8")
        self._write(
            "assign-disc-title/assignment_settings.xml",
            "<assignment identifier='assign-disc-title'><title>W02 Discussion: Virtual Talent Show</title><submission_types>online_text_entry</submission_types></assignment>",
        )
        self._write(
            "assign-disc-title/w02-discussion-virtual-talent-show.html",
            "<html><body>Submit your discussion reflection.</body></html>",
        )

        registry = self._build()
        by_key = {item["stable_key"]: item for item in registry.items}

        item = by_key["manifest:assign-disc-title"]
        self.assertEqual(item["item_type"], "Assignment")
        self.assertEqual(item["placement"], "assignment_html_body_end")
        self.assertTrue(item["translation_id"].startswith("GS170-AS-"))

    def test_rejects_registry_for_another_course(self):
        existing = self._build().to_dict()
        existing["course_code"] = "OTHER101"
        for item in existing["items"]:
            old = item["translation_id"]
            item["translation_id"] = old.replace("GS170-", "OTHER101-", 1)
        with self.assertRaisesRegex(TranslationIdRegistryError, "belongs to course"):
            self._build(existing=existing)


if __name__ == "__main__":
    unittest.main()

