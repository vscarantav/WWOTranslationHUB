"""Verification-first Canvas REST registration for Translation IDs."""

from __future__ import annotations

import json
import os
import re
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from core.html_translation_ids import DIV_ID_TYPES, has_html_marker, with_content_div
from core.rubric_translation_ids import (
    rubric_base_title,
    rubric_score_signature,
    rubric_title_with_id,
)
from core.translation_id_registry import (
    FILENAME_MARKER_RE,
    LANGUAGES,
    VISIBLE_MARKER_RE,
    TranslationIdRegistry,
    TranslationIdRegistryError,
)


APPROVAL_PHRASE = "APPLY TRANSLATION ID CHANGES"
SUPPORTED_API_TYPES = {
    "Page",
    "Assignment",
    "Quiz",
    "Rubric",
    "Discussion",
    "Announcement",
    "Syllabus",
    "File",
}
CANVAS_MOBILE_SCRIPT = re.compile(
    r"https://instructure-uploads\.s3\.amazonaws\.com/account_\d+/attachments/\d+/mobile\.js"
)
ITEM_WRITE_ERROR_STATUSES = {400, 403, 404, 409, 410, 412, 422}


class CanvasTranslationIdError(RuntimeError):
    """Raised when safe Canvas planning or mutation cannot continue."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def parse_canvas_course_url(course_url: str) -> Dict[str, str]:
    parsed = urlparse(str(course_url or "").strip())
    match = re.fullmatch(r"/courses/(\d+)/?", parsed.path.rstrip("/") or "/")
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or not match:
        raise CanvasTranslationIdError(
            "Canvas course URL must be a full URL ending in /courses/<numeric-id>."
        )
    return {
        "course_id": match.group(1),
        "origin": f"{parsed.scheme}://{parsed.netloc}",
        "domain": parsed.netloc.casefold(),
        "course_url": f"{parsed.scheme}://{parsed.netloc}/courses/{match.group(1)}",
    }


def trusted_canvas_domain_aliases(first_domain: str, second_domain: str) -> bool:
    """Return whether two distinct hosts are Canvas-managed Instructure aliases."""
    domains = {
        str(first_domain or "").strip().casefold().rstrip("."),
        str(second_domain or "").strip().casefold().rstrip("."),
    }
    return len(domains) == 2 and all(
        domain.endswith(".instructure.com") for domain in domains
    )


def format_canvas_filename(
    filename: str,
    translation_id: str,
    retired_ids: Optional[Iterable[str]] = None,
) -> str:
    """Insert the confirmed bracketed ID before the final extension."""
    filename = str(filename or "")
    markers = {marker.upper() for marker in FILENAME_MARKER_RE.findall(filename)}
    if markers == {translation_id.upper()}:
        return filename
    if retired_ids:
        retired_set = {str(r).upper() for r in retired_ids}
        if markers and markers.issubset(retired_set):
            cleaned = FILENAME_MARKER_RE.sub("", filename)
            stem, extension = os.path.splitext(cleaned)
            stem = stem.strip()
            if not stem:
                raise CanvasTranslationIdError("Canvas file display name is empty.")
            return f"{stem} [{translation_id}]{extension}"
    if markers:
        raise CanvasTranslationIdError(
            f"File name already contains a different Translation ID: {', '.join(sorted(markers))}."
        )
    stem, extension = os.path.splitext(filename)
    if not stem:
        raise CanvasTranslationIdError("Canvas file display name is empty.")
    return f"{stem} [{translation_id}]{extension}"


class CanvasTranslationIdReconciler:
    """Discover, dry-run, apply, verify, and record Canvas ID changes."""

    def __init__(
        self,
        registry: TranslationIdRegistry | Mapping[str, Any] | os.PathLike[str] | str,
        course_url: str,
        language: str,
        mode: str,
        token: Optional[str] = None,
        api_url: Optional[str] = None,
        request_func=None,
        rollback_root: Optional[os.PathLike[str] | str] = None,
        timeout: int = 30,
    ) -> None:
        self.registry = self._coerce_registry(registry)
        self.course = parse_canvas_course_url(course_url)
        self.language = str(language).upper()
        if self.language not in LANGUAGES:
            raise CanvasTranslationIdError(f"Unsupported registry language: {language}")
        if mode not in {"source-register", "target-reconcile"}:
            raise CanvasTranslationIdError(f"Unsupported reconciliation mode: {mode}")
        if mode == "source-register" and self.language != "EN":
            raise CanvasTranslationIdError("Source registration must update the EN instance.")
        if mode == "target-reconcile" and self.language == "EN":
            raise CanvasTranslationIdError("Target reconciliation requires PTBR, SPA, or FRA.")
        if (
            mode == "source-register"
            and self.registry.source_course_id
            and self.registry.source_course_id != self.course["course_id"]
        ):
            raise CanvasTranslationIdError(
                "The selected English course does not match the registry source course ID."
            )
        if mode == "target-reconcile" and self.registry.source_course_id == self.course["course_id"]:
            raise CanvasTranslationIdError("The target Canvas course must differ from the English master.")
        self.mode = mode
        self.token = (token or os.getenv("CANVAS_API_TOKEN", "")).strip()
        if not self.token:
            raise CanvasTranslationIdError("CANVAS_API_TOKEN is required for Canvas verification.")
        configured_api = (api_url or os.getenv("CANVAS_API_URL", "")).strip().rstrip("/")
        if not configured_api:
            raise CanvasTranslationIdError("CANVAS_API_URL is required for Canvas verification.")
        api_origin = urlparse(configured_api)
        configured_domain = api_origin.netloc.casefold()
        if not configured_domain:
            raise CanvasTranslationIdError("CANVAS_API_URL must contain a valid host.")
        if (
            configured_domain != self.course["domain"]
            and not trusted_canvas_domain_aliases(
                configured_domain,
                self.course["domain"],
            )
        ):
            raise CanvasTranslationIdError(
                "The selected Canvas course domain does not match CANVAS_API_URL and "
                "the hosts are not trusted Instructure aliases."
            )
        # The explicit, user-reviewed course URL is authoritative. Canvas aliases
        # can expose different course inventories even when the same token works.
        self.api_origin = self.course["origin"]
        self.request_func = request_func or requests.request
        self.rollback_root = Path(
            rollback_root or Path.cwd() / "Translation ID Rollbacks"
        ).resolve()
        self.timeout = timeout
        self.rubric_staging_courses = {
            value.strip()
            for value in os.getenv("TRANSLATION_ID_RUBRIC_STAGING_COURSE_IDS", "").split(",")
            if value.strip()
        }
        self._last_inventory = None
        self._last_plan = None

    def discover(self) -> Dict[str, List[Dict[str, Any]]]:
        """Read the exact selected course and all supported object collections."""
        course = self._request_json(
            "GET",
            f"/api/v1/courses/{self.course['course_id']}",
            params={"include[]": "syllabus_body"},
        )
        returned_id = str(course.get("id", ""))
        if returned_id != self.course["course_id"]:
            raise CanvasTranslationIdError(
                f"Canvas returned course {returned_id or 'unknown'} instead of {self.course['course_id']}."
            )
        required_permissions = self._required_permissions()
        permissions = self._request_json(
            "GET",
            f"/api/v1/courses/{self.course['course_id']}/permissions",
            params={"permissions[]": sorted(required_permissions)},
        )
        denied = sorted(
            permission
            for permission in required_permissions
            if permissions.get(permission) is not True
        )
        if denied:
            raise CanvasTranslationIdError(
                "The authenticated Canvas user lacks required permissions for the selected course: "
                + ", ".join(denied)
            )

        inventory = {
            "Course": [course],
            "Page": self._get_all(
                f"/api/v1/courses/{self.course['course_id']}/pages",
                params={"include[]": "body"},
            ),
            "Assignment": [],
            "Quiz": self._get_all(f"/api/v1/courses/{self.course['course_id']}/quizzes"),
            "Discussion": self._get_all(
                f"/api/v1/courses/{self.course['course_id']}/discussion_topics",
                params={"only_announcements": "false"},
            ),
            "Announcement": self._get_all(
                f"/api/v1/courses/{self.course['course_id']}/discussion_topics",
                params={"only_announcements": "true"},
            ),
            "File": self._get_all(f"/api/v1/courses/{self.course['course_id']}/files"),
            "Module": self._discover_modules(),
        }
        inventory["Assignment"] = self._get_all(
            f"/api/v1/courses/{self.course['course_id']}/assignments"
        )
        known_discussion_ids = {
            str(topic.get("id"))
            for topic in inventory["Discussion"]
            if topic.get("id") is not None
        }
        for assignment in inventory["Assignment"]:
            topic = assignment.get("discussion_topic")
            if not isinstance(topic, Mapping) or topic.get("id") is None:
                continue
            topic_id = str(topic["id"])
            if topic_id in known_discussion_ids:
                continue
            discussion = deepcopy(dict(topic))
            discussion.setdefault("title", assignment.get("name"))
            discussion.setdefault("html_url", assignment.get("html_url"))
            discussion["assignment_id"] = assignment.get("id")
            inventory["Discussion"].append(discussion)
            known_discussion_ids.add(topic_id)
        if "manage_rubrics" in required_permissions:
            inventory["Rubric"] = self._discover_rubrics(inventory["Assignment"])
        self._last_inventory = inventory
        return deepcopy(inventory)

    def plan(self, inventory=None) -> Dict[str, Any]:
        """Create a no-write classification for every active registry item."""
        inventory = deepcopy(inventory) if inventory is not None else self.discover()
        plans = []
        claims_by_object = {}
        for item in self.registry.items:
            if item.get("retired"):
                plans.append(self._unsupported_plan(item, "Retired", "Registry item is retired."))
                continue
            if self.mode == "source-register" and item.get("source_present") is False:
                plans.append(
                    self._unsupported_plan(
                        item,
                        "Source Absent",
                        "This target-specific packaged item has no English-master instance.",
                    )
                )
                continue
            item_type = item["item_type"]
            if item_type not in SUPPORTED_API_TYPES:
                plans.append(
                    self._unsupported_plan(
                        item,
                        "Not API Managed",
                        "This logical type is audited from package or module evidence.",
                    )
                )
                continue
            live_items = inventory.get("Course" if item_type == "Syllabus" else item_type, [])
            matches = (
                self._match_rubrics(item, live_items, inventory)
                if item_type == "Rubric"
                else self._match_live_items(item, live_items)
            )
            if len(matches) != 1:
                detail = (
                    "No exact live item match was found."
                    if not matches
                    else f"{len(matches)} exact live item matches were found."
                )
                plans.append(self._unsupported_plan(item, "Unmatched", detail))
                continue
            live = matches[0]
            try:
                plan = self._classify_live_item(item, live, inventory)
            except CanvasTranslationIdError as error:
                plan = self._unsupported_plan(item, "Conflict", str(error), live=live)
            plans.append(plan)
            if plan["live_id"]:
                claims_by_object.setdefault((item_type, plan["live_id"]), []).append(plan)

        for claims in claims_by_object.values():
            if len(claims) > 1:
                for claim in claims:
                    claim.update(status="Conflict", detail="Multiple Translation IDs matched this Canvas item.")
        target_content_missing = (
            self.mode == "target-reconcile"
            and any(row["item_type"] != "Syllabus" and row["status"] == "Unmatched" for row in plans)
            and not any(row["item_type"] != "Syllabus" and row["live_id"] for row in plans)
        )
        if target_content_missing:
            for row in plans:
                if row["item_type"] == "Syllabus" and row["status"] == "Missing":
                    row.update(
                        status="Audit Only",
                        detail="Canvas found no matching imported course items. Check the target course and import before writing IDs.",
                    )
        summary = {}
        for plan in plans:
            summary[plan["status"]] = summary.get(plan["status"], 0) + 1
            if plan["item_type"] in SUPPORTED_API_TYPES and plan["status"] not in {"Retired", "Source Absent"}:
                self._record_live_match(plan)
        result = {
            "mode": self.mode,
            "language": self.language,
            "course_url": self.course["course_url"],
            "course_id": self.course["course_id"],
            "generated_at": datetime.now().astimezone().isoformat(),
            "summary": summary,
            "target_content_missing": target_content_missing,
            "changes": plans,
        }
        self._last_inventory = inventory
        self._last_plan = result
        return deepcopy(result)

    def apply(self, plan: Mapping[str, Any], approval: str) -> Dict[str, Any]:
        """Apply only Missing changes after exact approval and verify each write."""
        if approval != APPROVAL_PHRASE:
            raise CanvasTranslationIdError(
                f"Live writes require the exact approval phrase: {APPROVAL_PHRASE}"
            )
        blockers = [
            change
            for change in plan.get("changes", [])
            if change.get("status") in {"Conflict", "Unmatched"}
            and change.get("item_type") in SUPPORTED_API_TYPES
        ]
        if blockers:
            raise CanvasTranslationIdError(
                "Live writes are blocked until every supported item conflict/unmatched result is resolved."
            )
        return self._apply_plan(plan)

    def apply_verified_matches(self, plan: Mapping[str, Any]) -> Dict[str, Any]:
        """Apply unique matches from this reconciler's plan and retain skipped rows."""
        if plan != self._last_plan:
            raise CanvasTranslationIdError("Automatic writes require the reconciler's current plan.")
        return self._apply_plan(plan, recheck=True)

    def _apply_plan(self, plan, *, recheck=False):
        if str(plan.get("course_id")) != self.course["course_id"]:
            raise CanvasTranslationIdError("Dry-run plan course does not match this reconciler.")
        if plan.get("mode") != self.mode or plan.get("language") != self.language:
            raise CanvasTranslationIdError("Dry-run plan mode/language does not match this reconciler.")
        if not any(change["status"] == "Missing" for change in plan["changes"]):
            return {"results": [{**change, "write_result": "Skipped"} for change in plan["changes"]]}
        rollback_dir = self._create_rollback_directory()
        self.registry.save(rollback_dir / "registry-before.json")
        self._write_json(rollback_dir / "dry-run-plan.json", plan)
        results = []
        for change in plan.get("changes", []):
            if change.get("status") != "Missing":
                results.append({**deepcopy(change), "write_result": "Skipped"})
                continue
            is_rubric = change["item_type"] == "Rubric"
            verify_kwargs = (
                {"params": {"include[]": "syllabus_body"}}
                if change["item_type"] == "Syllabus"
                else {}
            )
            if is_rubric:
                verify_kwargs = {"params": {"include[]": "associations"}}
            response = verified = None
            try:
                if is_rubric:
                    self._check_rubric_before_write(change, change["original_value"])
                elif recheck:
                    current = self._request_json("GET", change["verify_endpoint"], **verify_kwargs)
                    current_value = self._live_value(change["item_type"], current)
                    original_value = change["original_value"]
                    unchanged = current_value == original_value or (
                        change["item_type"] != "File"
                        and self._canvas_html_matches(change["item_type"], current_value, original_value)
                    )
                    if (
                        str(self._live_id(change["item_type"], current) or "") != change["live_id"]
                        or not unchanged
                    ):
                        detail = "Canvas item changed after discovery."
                        self.registry.update_instance(
                            change["translation_id"], self.language, id_status="conflict", detail=detail
                        )
                        results.append({**change, "write_result": "Skipped", "detail": detail})
                        continue
                response = self._request_json("PUT", change["endpoint"], data=change["payload"])
                verified = self._request_json("GET", change["verify_endpoint"], **verify_kwargs)
            except CanvasTranslationIdError as error:
                results.append(self._record_write_failure(
                    rollback_dir, change, str(error), response, verified, automatic=recheck,
                ))
                if recheck and not is_rubric and error.status_code in ITEM_WRITE_ERROR_STATUSES:
                    continue
                raise
            verified_value = self._live_value(change["item_type"], verified)
            expected_value = change["proposed_value"]
            rubric_verified = not is_rubric or self._rubric_write_verified(change, response, verified)
            identity_verified = not recheck or (
                str(self._live_id(change["item_type"], verified) or "") == change["live_id"]
            )
            if not rubric_verified or not identity_verified or not self._is_verified_value(
                change["item_type"], change["translation_id"], verified_value, expected_value,
            ):
                detail = "Canvas did not verify the saved Translation ID."
                results.append(self._record_write_failure(
                    rollback_dir, change, detail, response, verified, automatic=recheck,
                ))
                if recheck and not is_rubric and identity_verified:
                    continue
                raise CanvasTranslationIdError(
                    f"Canvas did not verify {change['translation_id']}; write run stopped."
                )
            self.registry.update_instance(
                change["translation_id"],
                self.language,
                course_id=self.course["course_id"],
                content_id=str(self._live_id(change["item_type"], verified) or ""),
                module_item_id=change.get("module_item_id"),
                title=self._live_title(change["item_type"], verified),
                url=self._live_url(verified, change["item_type"]),
                presence="present",
                id_status="verified",
                detail="",
            )
            results.append({**deepcopy(change), "write_result": "Verified"})
            self._write_json(
                rollback_dir / f"{change['translation_id']}.json",
                {
                    "translation_id": change["translation_id"],
                    "endpoint": change["endpoint"],
                    "original_value": change["original_value"],
                    "proposed_value": expected_value,
                    "put_response": response,
                    "verified_response": verified,
                },
            )

        self.registry.save(rollback_dir / "registry-after.json")
        output = {
            "course_id": self.course["course_id"],
            "mode": self.mode,
            "language": self.language,
            "rollback_directory": str(rollback_dir),
            "results": results,
        }
        self._write_json(rollback_dir / "final-results.json", output)
        return output

    def _record_write_failure(self, rollback_dir, change, detail, response, verified, *, automatic):
        translation_id = change["translation_id"]
        name = f"failed-verification-{translation_id}.json" if automatic else "failed-verification.json"
        artifact = rollback_dir / name
        self._write_json(artifact, {
            "change": change, "error": detail,
            "put_response": response, "verified_response": verified,
        })
        self.registry.update_instance(
            translation_id, self.language, id_status="write failed",
            detail=f"{detail} Rollback evidence: {artifact}",
        )
        return {**change, "write_result": "Failed", "detail": detail, "rollback_artifact": str(artifact)}

    def restore_change(self, change: Mapping[str, Any], approval: str) -> Dict[str, Any]:
        """Restore one recorded value and verify it; never bulk-restore implicitly."""
        if approval != APPROVAL_PHRASE:
            raise CanvasTranslationIdError("Restoration requires explicit live-write approval.")
        is_rubric = change["item_type"] == "Rubric"
        if is_rubric:
            self._check_rubric_before_write(change, change["proposed_value"])
        response = self._request_json("PUT", change["endpoint"], data=change["rollback_payload"])
        verify_kwargs = (
            {"params": {"include[]": "syllabus_body"}}
            if change["item_type"] == "Syllabus"
            else {}
        )
        if is_rubric:
            verify_kwargs = {"params": {"include[]": "associations"}}
        verified = self._request_json("GET", change["verify_endpoint"], **verify_kwargs)
        actual = self._live_value(change["item_type"], verified)
        rubric_verified = not is_rubric or self._rubric_write_verified(change, response, verified)
        if not rubric_verified or not self._is_restoration_verified(
            change["item_type"],
            actual,
            change["original_value"],
        ):
            raise CanvasTranslationIdError(
                f"Canvas did not verify restoration for {change['translation_id']}."
            )
        return verified

    @classmethod
    def _is_verified_value(
        cls,
        item_type: str,
        translation_id: str,
        verified_value: str,
        expected_value: str,
    ) -> bool:
        if item_type in {"File", "Rubric"}:
            return verified_value == expected_value
        if item_type in DIV_ID_TYPES:
            try:
                if with_content_div(verified_value, translation_id) != verified_value:
                    return False
            except ValueError:
                return False
        markers = [marker.upper() for marker in VISIBLE_MARKER_RE.findall(verified_value)]
        return markers == [translation_id.upper()] and cls._canvas_html_matches(
            item_type, verified_value, expected_value,
        )

    @classmethod
    def _is_restoration_verified(
        cls,
        item_type: str,
        actual_value: str,
        original_value: str,
    ) -> bool:
        if item_type in {"File", "Rubric"}:
            return actual_value == original_value
        return cls._canvas_html_matches(item_type, actual_value, original_value)

    @staticmethod
    def _canvas_html_matches(item_type, actual, expected):
        if actual == expected:
            return True
        actual_dom = BeautifulSoup(actual, "html.parser")
        expected_dom = BeautifulSoup(expected, "html.parser")
        if item_type in DIV_ID_TYPES:
            # Canvas strips the space in the div ID when saving HTML.
            for dom in (actual_dom, expected_dom):
                for div in dom.find_all("div", id=True):
                    marker = VISIBLE_MARKER_RE.fullmatch(div["id"])
                    if marker and div["id"] == f"TranslationID:{marker[1]}":
                        div["id"] = f"TranslationID: {marker[1]}"
        canonical_expected = str(expected_dom).strip()
        if str(actual_dom).strip() == canonical_expected:
            return True
        if item_type != "Syllabus":
            return False
        # Canvas can append its hosted account mobile script to a syllabus
        # readback. Compare without that one extra, terminal node only.
        tail = next((node for node in reversed(actual_dom.contents) if str(node).strip()), None)
        if (
            getattr(tail, "name", None) == "script"
            and set(tail.attrs) == {"src"} and not tail.contents
            and CANVAS_MOBILE_SCRIPT.fullmatch(tail.get("src", ""))
        ):
            tail.decompose()
            return str(actual_dom).strip() == canonical_expected
        return False

    def _classify_live_item(self, item, live, inventory):
        item_type = item["item_type"]
        translation_id = item["translation_id"]
        original = self._live_value(item_type, live)
        retired_ids = {
            entry["translation_id"].upper()
            for entry in self.registry.items
            if entry.get("retired")
        }
        if item_type == "Rubric":
            ordered_markers = [value.upper() for value in VISIBLE_MARKER_RE.findall(original)]
            try:
                proposed = rubric_title_with_id(original, translation_id, ordered_markers)
            except ValueError as error:
                raise CanvasTranslationIdError(str(error)) from error
            reason = self._rubric_write_blocker(live)
            local_assignments = {str(assignment.get("id")) for assignment in inventory.get("Assignment", [])}
            if not reason and any(
                association.get("association_type") == "Assignment"
                and str(association.get("association_id")) not in local_assignments
                for association in live["associations"]
            ):
                reason = "An attached assignment could not be verified in the selected course."
            if reason and not ordered_markers:
                return {
                    **self._unsupported_plan(item, "Audit Only", reason, live=live),
                    "original_value": original,
                    "proposed_value": proposed,
                }
            markers = set(ordered_markers)
        elif item_type == "File":
            markers = {value.upper() for value in FILENAME_MARKER_RE.findall(original)}
            proposed = format_canvas_filename(
                original, translation_id, retired_ids=retired_ids
            )
            folder_id = live.get("folder_id")
            collisions = [
                other
                for other in inventory.get("File", [])
                if str(other.get("id")) != str(live.get("id"))
                and other.get("folder_id") == folder_id
                and str(other.get("display_name") or other.get("filename") or "").casefold()
                == proposed.casefold()
            ]
            if collisions:
                raise CanvasTranslationIdError(
                    f"File rename would collide in Canvas folder {folder_id}."
                )
        elif item_type in DIV_ID_TYPES:
            try:
                proposed = with_content_div(original, translation_id, retired_ids)
            except ValueError as error:
                raise CanvasTranslationIdError(str(error)) from error
            # A legacy paragraph still needs a write even when its ID is correct.
            markers = {translation_id} if proposed == original else set()
        else:
            raise CanvasTranslationIdError(
                f"Unsupported Canvas item type for Translation ID placement: {item_type}."
            )

        if markers == {translation_id.upper()}:
            status = "Correct"
        elif markers and not markers.issubset(retired_ids):
            status = "Conflict"
        else:
            status = "Missing"
        endpoint, verify_endpoint, payload, rollback_payload = self._write_contract(
            item_type, live, proposed, original
        )
        module_item_id = None if item_type == "Rubric" else self._module_item_id(item, inventory)
        plan = {
            "translation_id": translation_id,
            "item_type": item_type,
            "source_title": item["source_title"],
            "status": status,
            "detail": "" if status != "Conflict" else "A different Translation ID is present.",
            "live_id": str(self._live_id(item_type, live) or ""),
            "live_title": self._live_title(item_type, live),
            "live_url": self._live_url(live, item_type),
            "module_item_id": module_item_id,
            "folder_id": live.get("folder_id"),
            "original_value": original,
            "proposed_value": proposed,
            "endpoint": endpoint,
            "verify_endpoint": verify_endpoint,
            "payload": payload,
            "rollback_payload": rollback_payload,
        }
        if item_type == "Rubric":
            plan["rubric_snapshot"] = self._rubric_snapshot(live)
            linked_ids = {
                str(a["association_id"]) for a in (live.get("associations") or [])
                if a.get("association_type") == "Assignment"
            }
            plan["assignment_snapshots"] = {
                str(a["id"]): self._assignment_grading_snapshot(a)
                for a in inventory.get("Assignment", [])
                if str(a["id"]) in linked_ids or str((a.get("rubric_settings") or {}).get("id")) == plan["live_id"]
            }
        return plan

    def _record_live_match(self, plan):
        updates = {
            "course_id": self.course["course_id"],
            "content_id": plan["live_id"] or None,
            "module_item_id": plan.get("module_item_id"),
            "url": plan["live_url"] or None,
            "presence": "present" if plan["live_id"] else "not_checked",
            "id_status": plan["status"].casefold(),
            "detail": plan["detail"],
        }
        if plan["live_title"]:
            updates["title"] = plan["live_title"]
        self.registry.update_instance(plan["translation_id"], self.language, **updates)

    def _discover_rubrics(self, assignments):
        course_id = self.course["course_id"]
        endpoint = f"/api/v1/courses/{course_id}/rubrics"
        rubrics = self._get_all(endpoint)
        by_id = {str(rubric["id"]): rubric for rubric in rubrics}
        for rubric_id, rubric in by_id.items():
            if not rubric_id.isdecimal():
                raise CanvasTranslationIdError("Canvas returned an invalid rubric ID.")
            try:
                details = self._request_json(
                    "GET", f"{endpoint}/{rubric_id}", params={"include[]": "associations"}
                )
            except CanvasTranslationIdError as error:
                if error.status_code != 404:
                    raise
                continue  # The list can include course rubrics that lack a bookmark.
            if str(details.get("id")) != rubric_id:
                raise CanvasTranslationIdError("Canvas returned a different rubric ID than requested.")
            rubric.update(details)

        # The course rubric list excludes externally owned rubrics. The assignment
        # records still give us their identity for audit-only reporting.
        for assignment in assignments:
            settings = assignment.get("rubric_settings") or {}
            rubric_id = settings.get("id")
            if rubric_id and str(rubric_id) not in by_id:
                by_id[str(rubric_id)] = {
                    "id": rubric_id,
                    "title": settings.get("title"),
                    "data": assignment.get("rubric"),
                }
        return list(by_id.values())

    def _match_rubrics(self, item, live_items, inventory):
        marked = [
            rubric for rubric in live_items
            if item["translation_id"] in {
                marker.upper() for marker in VISIBLE_MARKER_RE.findall(self._live_title("Rubric", rubric))
            }
        ]
        if marked:
            return marked

        def title_key(title):
            return self._normalize_title(rubric_base_title(str(title or "")))

        titles = {
            title_key(item.get("source_title")),
            title_key(item["instances"][self.language].get("title")),
        } - {""}
        matches = [rubric for rubric in live_items if title_key(rubric.get("title")) in titles]

        assignments = inventory.get("Assignment", [])
        assignment_keys = set(item.get("rubric_assignment_keys", ()))
        associated_ids = set()
        linked_assignment_ids = set()
        for entry in self.registry.items:
            if entry.get("retired") or entry["stable_key"] not in assignment_keys:
                continue
            assignment_matches = self._match_live_items({**entry, "item_type": "Assignment"}, assignments)
            if len(assignment_matches) == 1:
                assignment = assignment_matches[0]
                linked_assignment_ids.add(str(assignment.get("id")))
                settings = assignment.get("rubric_settings") or {}
                if settings.get("id") is not None:
                    associated_ids.add(str(settings["id"]))
        for rubric in live_items:
            if any(
                association.get("association_type") == "Assignment"
                and str(association.get("association_id")) in linked_assignment_ids
                for association in rubric.get("associations") or []
            ):
                associated_ids.add(str(rubric["id"]))
        if associated_ids:
            associated = [rubric for rubric in live_items if str(rubric["id"]) in associated_ids]
            matches = [rubric for rubric in matches if rubric in associated] if matches else associated

        signature = item.get("rubric_score_signature")
        if len(matches) > 1 and signature:
            scored = [rubric for rubric in matches if rubric_score_signature(rubric.get("data")) == signature]
            if scored:
                return scored
        return matches

    def _rubric_write_blocker(self, rubric):
        if rubric.get("context_type") != "Course" or str(rubric.get("context_id")) != self.course["course_id"]:
            return "Rubric ownership is outside or unverified for the selected course."
        if rubric.get("read_only") is not False:
            return "Canvas flags this rubric as read-only or does not confirm editability."
        associations = rubric.get("associations")
        if not isinstance(associations, list) or not isinstance(rubric.get("data"), list):
            return "Canvas did not provide criteria and association details for safe verification."
        if rubric.get("points_possible") is None:
            return "Canvas did not provide the rubric's total points."
        if sum(association.get("purpose") == "grading" for association in associations) > 1:
            return "Canvas can clone a rubric shared by multiple grading associations."
        if any(
            association.get("association_type") == "Account"
            or (
                association.get("association_type") == "Course"
                and str(association.get("association_id")) != self.course["course_id"]
            )
            for association in associations
        ):
            return "This rubric has an association outside the selected course."
        # Canvas's public docs promise title-only updates, but the open-source
        # implementation can rebuild grading data when criteria are omitted.
        if self.mode == "target-reconcile" and self.course["course_id"] not in self.rubric_staging_courses:
            return "Rubric title writes require a configured disposable Canvas staging course."
        return ""

    @staticmethod
    def _rubric_snapshot(rubric):
        fields = (
            "id", "context_id", "context_type", "points_possible", "data", "read_only",
            "reusable", "public", "free_form_criterion_comments", "hide_score_total",
            "rating_order", "button_display",
        )
        snapshot = {key: rubric.get(key) for key in fields}
        snapshot["associations"] = sorted(
            rubric.get("associations") or [], key=lambda association: str(association.get("id"))
        )
        return snapshot

    @staticmethod
    def _assignment_grading_snapshot(assignment):
        settings = dict(assignment.get("rubric_settings") or {})
        settings.pop("title", None)
        return {
            "rubric_settings": settings,
            **{key: assignment.get(key) for key in (
                "id", "rubric", "points_possible", "grading_type", "grading_standard_id", "use_rubric_for_grading"
            )},
        }

    def _linked_assignments_match(self, change):
        for assignment_id, expected in change.get("assignment_snapshots", {}).items():
            live = self._request_json("GET", f"/api/v1/courses/{self.course['course_id']}/assignments/{assignment_id}")
            if self._assignment_grading_snapshot(live) != expected:
                return False
        return True

    def _check_rubric_before_write(self, change, expected_title):
        current = self._request_json(
            "GET", change["verify_endpoint"], params={"include[]": "associations"}
        )
        if (
            self._rubric_write_blocker(current)
            or current.get("title") != expected_title
            or self._rubric_snapshot(current) != change.get("rubric_snapshot")
            or not self._linked_assignments_match(change)
        ):
            raise CanvasTranslationIdError(
                f"Canvas rubric {change['live_id']} changed after planning or cannot be edited safely."
            )

    def _rubric_write_verified(self, change, response, rubric):
        return (
            isinstance(response, Mapping)
            and not response.get("error")
            and str((response.get("rubric") or {}).get("id")) == change["live_id"]
            and isinstance(rubric.get("associations"), list)
            and self._rubric_snapshot(rubric) == change["rubric_snapshot"]
            and self._linked_assignments_match(change)
        )

    def _match_live_items(self, item, live_items):
        item_type = item["item_type"]
        if item_type == "Syllabus":
            return list(live_items[:1])
        if self.mode == "target-reconcile" and item_type in {"Page", "Assignment", "Quiz", "Discussion", "Announcement"}:
            tagged = [
                live for live in live_items
                if has_html_marker(self._live_value(item_type, live), item["translation_id"],
                                   include_div=item_type in DIV_ID_TYPES)
            ]
            if tagged:
                return tagged
        expected_titles = {
            self._normalize_title(item.get("source_title", "")),
            self._normalize_title(item.get("instances", {}).get("EN", {}).get("title", "")),
            self._normalize_title(item.get("instances", {}).get(self.language, {}).get("title", "")),
        }
        expected_titles.discard("")
        title_matches = [
            live
            for live in live_items
            if self._normalize_title(self._live_title(item["item_type"], live)) in expected_titles
        ]
        if len(title_matches) == 1:
            return title_matches
        if item_type == "File" and len(title_matches) > 1:
            tagged = [
                live for live in title_matches
                if item["translation_id"] in FILENAME_MARKER_RE.findall(self._live_title("File", live))
            ]
            if tagged and all(FILENAME_MARKER_RE.search(self._live_title("File", live)) for live in title_matches):
                return tagged
            exact_case = [
                live for live in title_matches
                if self._live_title("File", live).strip() == str(item.get("source_title", "")).strip()
            ]
            if len(exact_case) == 1:
                return exact_case
            untagged_exact = [
                live
                for live in title_matches
                if not FILENAME_MARKER_RE.search(self._live_title("File", live))
                and self._live_title("File", live).strip().casefold()
                == str(item.get("source_title", "")).strip().casefold()
            ]
            if len(untagged_exact) == 1:
                return untagged_exact
        if item["item_type"] == "Page":
            page_paths = [
                path for path in item.get("package_paths", []) if path.startswith("wiki_content/")
            ]
            slugs = {Path(path).stem.casefold() for path in page_paths}
            slug_matches = [
                live
                for live in live_items
                if str(live.get("url", "")).casefold() in slugs
            ]
            if len(slug_matches) == 1:
                return slug_matches
        return title_matches

    def _write_contract(self, item_type, live, proposed, original):
        course_id = self.course["course_id"]
        if item_type == "Page":
            live_key = live.get("url") or live.get("page_id")
            endpoint = f"/api/v1/courses/{course_id}/pages/{live_key}"
            return endpoint, endpoint, {"wiki_page[body]": proposed}, {"wiki_page[body]": original}
        if item_type == "Assignment":
            endpoint = f"/api/v1/courses/{course_id}/assignments/{live['id']}"
            return endpoint, endpoint, {"assignment[description]": proposed}, {"assignment[description]": original}
        if item_type == "Quiz":
            endpoint = f"/api/v1/courses/{course_id}/quizzes/{live['id']}"
            return endpoint, endpoint, {"quiz[description]": proposed}, {"quiz[description]": original}
        if item_type == "Rubric":
            endpoint = f"/api/v1/courses/{course_id}/rubrics/{live['id']}"
            preserve_points = {
                "rubric[skip_updating_points_possible]": "true",
                "skip_updating_points_possible": "true",
            }
            return (
                endpoint, endpoint,
                {"rubric[title]": proposed, **preserve_points},
                {"rubric[title]": original, **preserve_points},
            )
        if item_type in {"Discussion", "Announcement"}:
            endpoint = f"/api/v1/courses/{course_id}/discussion_topics/{live['id']}"
            return endpoint, endpoint, {"message": proposed}, {"message": original}
        if item_type == "Syllabus":
            endpoint = f"/api/v1/courses/{course_id}"
            return endpoint, endpoint, {"course[syllabus_body]": proposed}, {"course[syllabus_body]": original}
        if item_type == "File":
            endpoint = f"/api/v1/files/{live['id']}"
            return endpoint, endpoint, {"name": proposed}, {"name": original}
        raise CanvasTranslationIdError(f"No Canvas write contract for {item_type}.")

    def _unsupported_plan(self, item, status, detail, live=None):
        live = live or {}
        return {
            "translation_id": item["translation_id"],
            "item_type": item["item_type"],
            "source_title": item["source_title"],
            "status": status,
            "detail": detail,
            "live_id": str(self._live_id(item["item_type"], live) or ""),
            "live_title": self._live_title(item["item_type"], live),
            "live_url": self._live_url(live, item["item_type"]),
            "original_value": "",
            "proposed_value": "",
        }

    def _module_item_id(self, item, inventory):
        manifest_id = item.get("manifest_identifier")
        matches = []
        for module in inventory.get("Module", []):
            for module_item in module.get("items", []):
                if manifest_id and str(module_item.get("content_id", "")) == str(manifest_id):
                    matches.append(module_item)
                elif self._normalize_title(module_item.get("title", "")) == self._normalize_title(item.get("source_title", "")):
                    matches.append(module_item)
        ids = {str(match.get("id")) for match in matches if match.get("id") is not None}
        return next(iter(ids)) if len(ids) == 1 else None

    def _discover_modules(self):
        modules = self._get_all(f"/api/v1/courses/{self.course['course_id']}/modules")
        for module in modules:
            module["items"] = self._get_all(
                f"/api/v1/courses/{self.course['course_id']}/modules/{module['id']}/items"
            )
        return modules

    def _required_permissions(self):
        permission_by_type = {
            "Page": "manage_wiki_update",
            "Assignment": "manage_assignments_edit",
            "Quiz": "manage_assignments_edit",
            "Rubric": "manage_rubrics",
            "Discussion": "moderate_forum",
            "Announcement": "moderate_forum",
            "Syllabus": "manage_course_content_edit",
            "File": "manage_files_edit",
        }
        return {
            permission_by_type[item["item_type"]]
            for item in self.registry.items
            if not item.get("retired") and item.get("item_type") in permission_by_type
            and not (self.mode == "source-register" and item.get("source_present") is False)
        }

    def _get_all(self, endpoint, params=None):
        params = dict(params or {})
        params.setdefault("per_page", 100)
        results = []
        next_url = endpoint
        while next_url:
            response = self._request("GET", next_url, params=params)
            payload = self._decode_json(response)
            if not isinstance(payload, list):
                raise CanvasTranslationIdError(f"Canvas list endpoint returned invalid data: {endpoint}")
            results.extend(payload)
            next_url = self._next_link(response)
            params = None
        return results

    def _request_json(self, method, endpoint, **kwargs):
        return self._decode_json(self._request(method, endpoint, **kwargs))

    def _request(self, method, endpoint, **kwargs):
        url = endpoint if str(endpoint).startswith("http") else self.api_origin + str(endpoint)
        if urlparse(url).netloc.casefold() != self.course["domain"]:
            raise CanvasTranslationIdError("Canvas pagination/write URL changed domains.")
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["Authorization"] = f"Bearer {self.token}"
        try:
            response = self.request_func(
                method,
                url,
                headers=headers,
                timeout=self.timeout,
                **kwargs,
            )
        except requests.RequestException as error:
            raise CanvasTranslationIdError(f"Canvas request failed: {error}") from error
        status_code = getattr(response, "status_code", 0)
        if not 200 <= status_code < 300:
            raise CanvasTranslationIdError(
                f"Canvas {method} request failed with HTTP {status_code}.", status_code=status_code
            )
        return response

    @staticmethod
    def _decode_json(response):
        try:
            return response.json()
        except (ValueError, AttributeError) as error:
            raise CanvasTranslationIdError("Canvas returned invalid JSON.") from error

    @staticmethod
    def _next_link(response):
        links = getattr(response, "links", None) or {}
        if links.get("next", {}).get("url"):
            return links["next"]["url"]
        return None

    @staticmethod
    def _normalize_title(value):
        value = VISIBLE_MARKER_RE.sub("", str(value or ""))
        value = FILENAME_MARKER_RE.sub("", value)
        value = re.sub(r"[:_]+", " ", value)
        value = re.sub(r"\s+(\.[^.\s]+)$", r"\1", value)
        return re.sub(r"\s+", " ", value).strip().casefold()

    @staticmethod
    def _live_title(item_type, live):
        if item_type == "Page":
            return str(live.get("title") or "")
        if item_type == "Assignment":
            return str(live.get("name") or "")
        if item_type in {"Quiz", "Discussion", "Announcement"}:
            return str(live.get("title") or "")
        if item_type == "Syllabus":
            return str(live.get("name") or live.get("course_code") or "Course Syllabus")
        if item_type == "File":
            return str(live.get("display_name") or live.get("filename") or "")
        return str(live.get("title") or live.get("name") or "")

    @staticmethod
    def _live_value(item_type, live):
        if item_type == "Page":
            return str(live.get("body") or "")
        if item_type == "Assignment":
            return str(live.get("description") or "")
        if item_type == "Quiz":
            return str(live.get("description") or "")
        if item_type == "Rubric":
            return str(live.get("title") or "")
        if item_type in {"Discussion", "Announcement"}:
            return str(live.get("message") or "")
        if item_type == "Syllabus":
            return str(live.get("syllabus_body") or "")
        if item_type == "File":
            return str(live.get("display_name") or live.get("filename") or "")
        return ""

    @staticmethod
    def _live_id(item_type, live):
        if item_type == "Page":
            return live.get("page_id") or live.get("url")
        return live.get("id")

    def _live_url(self, live, item_type=None):
        if item_type == "Rubric" and live.get("id") is not None:
            return str(live.get("html_url") or f"{self.course['course_url']}/rubrics/{live['id']}")
        return str(live.get("html_url") or live.get("url") or "")

    def _create_rollback_directory(self):
        self.rollback_root.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
        target = self.rollback_root / (
            f"{self.registry.course_code}-{self.mode}-{self.language}-{timestamp}"
        )
        target.mkdir()
        return target

    @staticmethod
    def _write_json(path, payload):
        path = Path(path)
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                newline="\n",
                dir=str(path.parent),
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as output:
                temp_name = output.name
                json.dump(payload, output, ensure_ascii=False, indent=2)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_name, path)
        except OSError as error:
            if temp_name:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
            raise CanvasTranslationIdError(f"Unable to write rollback artifact: {error}") from error

    @staticmethod
    def _coerce_registry(registry):
        try:
            if isinstance(registry, TranslationIdRegistry):
                return registry
            if isinstance(registry, Mapping):
                return TranslationIdRegistry.from_dict(registry)
            return TranslationIdRegistry.load(registry)
        except TranslationIdRegistryError as error:
            raise CanvasTranslationIdError(str(error)) from error

