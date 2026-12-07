"""Regression cases for scope, evidence integrity, routing and freshness."""
import copy
import datetime as dt
import hashlib
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from atlas_core import Catalogue
from atlas_generate import generated_diff, camera_updates, latest_release, release_limit, render, spotlight
from atlas import freshness, inspect_remote, review_notice, update_queue
from atlas_core import reference_status


class AtlasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = Catalogue(ROOT)

    def setUp(self):
        self.catalogue = copy.deepcopy(self.original)

    def test_canonical_corpus_validates(self):
        self.assertEqual(self.catalogue.validate(), [])

    def test_cross_model_evidence_rejected(self):
        cap = self.catalogue.records["capability.om5-ii-alpha12-overall"]
        cap["evidence_refs"] = ["evidence.om5-prealpha1-boot"]
        self.assertTrue(any("different camera_id" in e for e in self.catalogue.validate()))

    def test_cross_package_evidence_rejected(self):
        self.catalogue.records["capability.om5-ii-alpha12-overall"]["mod_build"] = "v0.1.0-alpha13"
        self.assertTrue(any("different mod_build" in e for e in self.catalogue.validate()))

    def test_firmware_cannot_change_camera(self):
        self.catalogue.records["evidence.om5-prealpha1-boot"]["firmware_id"] = "firmware.om5-ii-1100"
        self.assertTrue(any("belongs to camera.om5-ii" in e for e in self.catalogue.validate()))

    def test_expected_hash_does_not_complete_report(self):
        row = self.catalogue.records["evidence.om5-ii-alpha12-owner"]
        row["quality"] = "complete"
        errors = self.catalogue.validate()
        self.assertTrue(any("requires package_sha256" in e for e in errors))
        self.assertTrue(any("requires procedure" in e for e in errors))

    def test_label_only_cannot_claim_installed_digest(self):
        row = self.catalogue.records["evidence.om5-ii-alpha12-owner"]
        row["package_sha256"] = row["expected_package_sha256"]
        self.assertTrue(any("label-only" in e for e in self.catalogue.validate()))

    def test_synthetic_complete_report_is_accepted(self):
        row = self.catalogue.records["evidence.om5-ii-alpha12-owner"]
        row.update(quality="complete", identity_level="reported-hash", package_sha256="a" * 64, tested_on="2026-11-16",
                   procedure="Synthetic fixture: identify input, install, exercise the stated behaviour and record result.")
        self.assertEqual(self.catalogue.validate(), [])

    def test_posting_date_does_not_fill_unknown_test_date(self):
        row = self.catalogue.records["evidence.om5-prealpha1-boot"]
        self.assertIsNone(row["tested_on"])
        row["quality"] = "complete"
        self.assertTrue(any("requires tested_on" in e for e in self.catalogue.validate()))

    def test_missing_emulator_profile_rejected(self):
        del self.catalogue.records["evidence.om5-ii-image-store-probe"]["emulator"]
        self.assertTrue(any("emulator evidence needs" in e for e in self.catalogue.validate()))

    def test_dependency_cycles_rejected(self):
        row = self.catalogue.articles["guide.platform.identity"]
        row["depends_on"] = [row["id"]]
        self.assertTrue(any("dependency cycle" in e for e in self.catalogue.validate()))

    def test_deep_dependency_chain_rejected(self):
        base = self.catalogue.articles["guide.platform.identity"]
        for i in range(4):
            node = copy.deepcopy(base)
            node["id"] = f"guide.test.{i}"
            node["depends_on"] = [f"guide.test.{i+1}"] if i < 3 else []
            self.catalogue.articles[node["id"]] = node
        self.assertTrue(any("exceeds three guides" in e for e in self.catalogue.validate()))

    def test_ambiguous_family_requires_exact_model(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.catalogue.resolve_camera("OM5")
        self.assertEqual(self.catalogue.resolve_camera("camera.om5"), "camera.om5")
        self.assertEqual(self.catalogue.resolve_camera("E148"), "camera.om5-ii")

    def test_look_task_does_not_load_tools(self):
        plan = self.catalogue.reading_plan("research", camera="om5-ii", topic="interfaces")
        self.assertIn("knowledge/interfaces/looks.md", plan)
        self.assertNotIn("knowledge/tooling/analysis.md", plan)
        self.assertEqual(len(plan), len(set(plan)))

    def test_required_base_precedes_tool_profile(self):
        plan = self.catalogue.reading_plan("research", camera="ep7", topic="tooling")
        self.assertLess(plan.index("knowledge/platform/identity.md"), plan.index("knowledge/tooling/analysis.md"))

    def test_release_url_routes_to_sparse_repo(self):
        plan = self.catalogue.reading_plan("ingest", source="https://github.com/azqeurio/om-c-firmware/releases/tag/dbv0.4.1")
        self.assertIn("agents/routes/projects/db-firmware.md", plan)

    def test_generated_human_report_retains_missing_identity(self):
        output = render(self.catalogue)["views/evidence/om5-ii-alpha12-owner.md"]
        self.assertIn("Reported/observed package SHA-256:** not recorded", output)
        self.assertIn("Expected manifest SHA-256:", output)
        self.assertIn("partial report", output)

    def test_generated_drift_is_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "views").mkdir()
            (root / "views/test.md").write_text("manual edit", encoding="utf-8")
            self.assertIn("views/test.md", generated_diff(root, {"views/test.md": "canonical output"}))

    def test_network_failure_preserves_canonical_sources(self):
        before = copy.deepcopy(self.catalogue.records)

        def unavailable(*args, **kwargs):
            raise urllib.error.URLError("synthetic offline fixture")

        report = freshness(self.catalogue, fetch=True, today=dt.date(2026, 11, 18), fetcher=unavailable)
        self.assertTrue(all(
            row["state"] == ("unsupported" if self.catalogue.records[row["id"]]["source_kind"] == "discord" else "check-failed")
            for row in report["sources"]
        ))
        self.assertEqual(before, self.catalogue.records)

    @staticmethod
    def fake_github(routes):
        """Answer GitHub API URLs by substring; anything else is a 404, as the API reports it."""
        seen = []

        def fetch(url, json_response=False):
            seen.append(url)
            for fragment, answer in routes.items():
                if fragment in url:
                    return answer
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        fetch.seen = seen
        return fetch

    def test_repo_advance_is_not_claim_promotion(self):
        source = self.catalogue.records["source.om5.readme"]
        reviewed = source["last_reviewed"]
        result = inspect_remote(source, self.fake_github({
            "/commits?": [{"sha": "f" * 40}], f"ref={source['revision']}": {"sha": "a" * 40}, "ref=" + "f" * 40: {"sha": "b" * 40}}))
        self.assertEqual(result["state"], "file-changed")
        self.assertEqual(source["last_reviewed"], reviewed)

    def test_file_source_is_queued_only_when_its_own_file_changes(self):
        source = self.catalogue.records["source.om5.readme"]
        path = source["url"].split(f"/blob/{source['revision']}/", 1)[1]
        moved = {"/commits?": [{"sha": "f" * 40}], f"/contents/{path}?ref={source['revision']}": {"sha": "a" * 40}}
        same = inspect_remote(source, self.fake_github(dict(moved, **{"ref=" + "f" * 40: {"sha": "a" * 40}})))
        self.assertEqual(same["state"], "file-unchanged")
        self.assertEqual(inspect_remote(source, self.fake_github(moved))["state"], "file-missing")
        report = {"checked_on": "2026-11-25", "sources": [dict(id=source["id"], url=source["url"], review_due=False, **same)]}
        self.assertNotIn(source["id"], update_queue(report))
        report["sources"][0]["state"] = "file-changed"
        self.assertIn(source["id"], update_queue(report))

    def test_branch_source_compares_with_its_tracked_branch(self):
        source = self.catalogue.records["source.tom5.port"]
        self.assertEqual(source["tracked_ref"], "om5-port")
        fetch = self.fake_github({"/commits?per_page=1&sha=om5-port": [{"sha": source["revision"]}]})
        self.assertEqual(inspect_remote(source, fetch)["state"], "revision-match")
        row = copy.deepcopy(source)
        row["source_kind"] = "web-page"
        self.catalogue.records[row["id"]] = row
        self.assertTrue(any("tracked_ref" in error for error in self.catalogue.validate()))

    def test_pinned_release_is_checked_against_its_own_notes(self):
        source = copy.deepcopy(self.catalogue.records["source.db.release041"])
        body = "Reviewed notes"
        source["content_sha256"] = hashlib.sha256(body.encode()).hexdigest()
        newer = {"/releases?per_page=1": [{"tag_name": "dbv9.9", "body": "later"}]}
        own = dict(newer, **{"/releases/tags/dbv0.4.1": {"tag_name": "dbv0.4.1", "body": body}})
        self.assertEqual(inspect_remote(source, self.fake_github(own))["state"], "unchanged")
        own["/releases/tags/dbv0.4.1"] = {"tag_name": "dbv0.4.1", "body": body + " edited"}
        self.assertEqual(inspect_remote(source, self.fake_github(own))["state"], "text-changed")
        self.assertEqual(inspect_remote(source, self.fake_github(newer))["state"], "release-missing")
        listing = self.catalogue.records["source.db.releases"]
        self.assertEqual(inspect_remote(listing, self.fake_github(newer))["state"], "new-release")

    def test_issue_thread_source_reports_activity_instead_of_failing(self):
        source = self.catalogue.records["source.om10mi.issue-1"]
        self.assertNotIn("issuecomment-", source["url"])
        later = self.fake_github({"/issues/1": {"updated_at": "2099-01-01T00:00:00Z", "comments": 9}})
        self.assertEqual(inspect_remote(source, later)["state"], "thread-updated")
        quiet = self.fake_github({"/issues/1": {"updated_at": source["last_checked"] + "T00:00:00Z", "comments": 3}})
        self.assertEqual(inspect_remote(source, quiet)["state"], "thread-quiet")

    def test_source_schema_rejects_unknown_fields(self):
        schema = json.loads((ROOT / "schemas/records.schema.json").read_text())
        selected = {"$ref": "#/$defs/source", "$defs": schema["$defs"]}
        row = copy.deepcopy(self.catalogue.records["source.om5.readme"])
        row["verified_safe"] = True
        self.assertTrue(Catalogue.schema_errors(selected, row, "synthetic source"))

    def test_publication_age_does_not_renew_sources(self):
        row = self.catalogue.records["camera.om5-ii"]
        checked = self.catalogue.records["source.om5.readme"]["last_checked"]
        notice = review_notice(self.catalogue, row, dt.date(2027, 1, 1))
        self.assertIn("Source review due", notice)
        self.assertEqual(self.catalogue.records["source.om5.readme"]["last_checked"], checked)

    def test_community_directory_has_direct_venue_links(self):
        output = render(self.catalogue)["views/community/index.md"]
        self.assertIn("https://discord.gg/fKpcKGsNPY", output)
        self.assertIn("https://www.reddit.com/r/M43/", output)

    def test_each_camera_has_an_owner_page_research_page_and_legacy_showcase(self):
        pages = render(self.catalogue)
        for row in self.catalogue.of_type("camera"):
            name = row["id"].split(".", 1)[1]
            with self.subTest(camera=name):
                overview = pages[f"views/cameras/{name}.md"]
                self.assertIn(f"]({name}.md)", pages["views/cameras/index.md"])
                self.assertIn(f"](../research/{name}.md)", overview)
                self.assertIn(f"]({name}.md)", pages["views/research/index.md"])
                self.assertIn(f"](../cameras/{name}.md)", pages[f"views/showcases/{name}.md"])
                self.assertIn(f"](../cameras/{name}.md)", pages[f"views/research/{name}.md"])

    def test_mark_ii_showcase_keeps_project_features_and_installs_together(self):
        pages = render(self.catalogue)
        showcase = pages["views/cameras/om5-ii.md"]
        caduceus = showcase.split("{ #caduceus-om5 }")[1].split("</section>")[0]
        omkit = showcase.split("{ #omkit }")[1].split("</section>")[0]
        self.assertIn("Colour editor", caduceus)
        self.assertIn("picture-mode-look.png", caduceus)
        self.assertIn("/docs/INSTALL.md", caduceus)
        self.assertIn("Card-loaded core and modules", omkit)
        self.assertIn("/fw1100/install.md", omkit)
        self.assertNotIn("Card-loaded core and modules", caduceus)
        self.assertNotIn("picture-mode-look.png", pages["views/cameras/om5.md"])
        self.assertIn("partial report", pages["views/research/om5-ii.md"])

    def test_spotlight_shows_a_feature_only_until_its_date(self):
        project = self.catalogue.records["project.caduceus-om3"]
        for feature in project["features"]:
            feature.pop("spotlight_until", None)
        feature = project["features"][0]
        release = latest_release(project, feature["camera_ids"][0])
        self.assertEqual(spotlight(self.catalogue, "docs/index.md", dt.date(2026, 12, 1)), "")
        feature["spotlight_until"] = "2026-12-01"
        band = spotlight(self.catalogue, "docs/index.md", dt.date(2026, 12, 1))
        self.assertIn(feature["name"], band)
        self.assertIn("#feature-", band)
        if release and release.get("warning"):
            self.assertIn(release["warning"], band)
        self.assertEqual(spotlight(self.catalogue, "docs/index.md", dt.date(2026, 12, 2)), "")

    def test_spotlight_cannot_outlive_the_review_that_set_it(self):
        project = self.catalogue.records["project.caduceus-om3"]
        reviewed = dt.date.fromisoformat(str(project["last_reviewed"]))
        project["features"][0]["spotlight_until"] = (reviewed + dt.timedelta(days=60)).isoformat()
        self.assertTrue(any("spotlight_until" in e for e in self.catalogue.validate()))

    def test_new_upstream_release_is_queued_not_applied(self):
        before = copy.deepcopy(self.catalogue.records)

        def newer(*args, **kwargs):
            return [{"tag_name": "v9.9", "html_url": "https://github.com/example/r/releases/tag/v9.9",
                     "published_at": "2026-12-01T00:00:00Z", "prerelease": False}]

        report = freshness(self.catalogue, fetch=True, today=dt.date(2026, 12, 2), fetcher=newer)
        om3 = next(p for p in report["projects"] if p["id"] == "project.caduceus-om3")
        self.assertEqual(om3["state"], "release-not-catalogued")
        self.assertIn("v9.9", update_queue(report))
        self.assertEqual(before, self.catalogue.records)

    def test_original_om5_showcase_keeps_research_and_release_scope_clear(self):
        pages = render(self.catalogue)
        showcase = pages["views/cameras/om5.md"]
        research = pages["views/research/om5.md"]
        note = next(n["note"] for n in self.catalogue.records["project.caduceus-om5"]["camera_notes"]
                    if n["camera_id"] == "camera.om5")
        self.assertIn(note, showcase)
        self.assertIn("[Ghidra MN103", research)
        self.assertNotIn("[Ghidra MN103", showcase)
        self.assertNotIn("v0.2.0-alpha1", showcase)
        self.assertIn(latest_release(self.catalogue.records["project.db-firmware"], "camera.om5")["tag"], showcase)
        self.assertIn("No camera test recorded for this release.", showcase)
        self.assertIn("## In development", showcase)
        self.assertIn("Read release notes", showcase)
        self.assertNotIn("[Install guide]", showcase)
        self.assertNotIn("## Claims and test evidence", showcase)

    def test_owner_page_keeps_camera_report_scoped_to_its_release_label(self):
        showcase = render(self.catalogue)["views/cameras/om5-ii.md"]
        caduceus = showcase.split("{ #caduceus-om5 }")[1].split("</section>")[0]
        omkit = showcase.split("{ #omkit }")[1].split("</section>")[0]
        self.assertIn("[Camera test · reported working](../evidence/om5-ii-v020-alpha1-owner.md) (partial report)", caduceus)
        self.assertIn("No camera test recorded for this release.", omkit)
        self.assertIn("[loader fw1100 (OMKit 0.1.0)](../evidence/om5-ii-omkit-loader.md)", omkit)
        self.assertEqual(showcase.count("[Report a camera result]"), 1)

    def test_installation_cannot_point_to_another_camera_or_transfer_to_a_new_release(self):
        project = self.catalogue.records["project.caduceus-om5"]
        current = latest_release(project)
        later = dict(current, tag="next")
        del later["installation"]
        project["releases"].insert(0, later)
        owner = render(self.catalogue)["views/cameras/om5-ii.md"]
        caduceus = owner.split("{ #caduceus-om5 }")[1].split("</section>")[0]
        self.assertNotIn("[Install guide]", caduceus)
        self.assertIn("[Read release notes]", caduceus)
        project["releases"].pop(0)
        current["installation"]["camera.om5-ii"]["firmware_id"] = "firmware.om5-1200"
        self.assertTrue(any("references stock firmware for a different camera" in error
                            for error in self.catalogue.validate()))

    def test_homepage_showcase_is_camera_scoped_and_honest_about_status(self):
        from atlas_generate import atlas_counts, showcase, showcase_items
        items = showcase_items(self.catalogue)
        self.assertTrue(items)
        for project, picture, camera_id, release in items:
            self.assertIn(camera_id, project["camera_ids"])
            self.assertIs(picture, next(p for p in project["images"]
                                        if (p.get("camera_id") or (project["camera_ids"][0] if len(project["camera_ids"]) == 1 else None))))
            if release:
                self.assertIn(camera_id, release["camera_ids"])
        dates = [(release or {}).get("date", "") for _, _, _, release in items if release]
        self.assertEqual(dates, sorted(dates, reverse=True))
        page = showcase(self.catalogue, "docs/index.md")
        self.assertIn("(../views/projects/caduceus-om5.md#for-om5-ii)", page)
        self.assertIn("v0.2.0-alpha1 · test version", page)
        self.assertIn("(assets/projects/", page)
        for _, picture, _, _ in items:
            self.assertIn(picture["caption"], page)
        project = copy.deepcopy(self.catalogue.records["project.caduceus-om5"])
        for picture in project["images"]:
            picture.pop("camera_id")
        self.catalogue.records["project.caduceus-om5"] = project
        self.assertNotIn("project.caduceus-om5", [p["id"] for p, *_ in showcase_items(self.catalogue)])
        self.assertIn(f"{len(self.original.of_type('project'))} projects", atlas_counts(self.original))

    def test_latest_release_is_chronological_and_camera_specific(self):
        project = copy.deepcopy(self.catalogue.records["project.db-firmware"])
        # Start from dbv0.4.6 so later releases do not change the scenario: OM-3 skips it for an older shared release.
        project["releases"] = project["releases"][next(i for i, r in enumerate(project["releases"]) if r["tag"] == "dbv0.4.6"):]
        release = latest_release(project)
        historical = next(r for r in project["releases"] if r["tag"] == "dbv0.4.3")
        newest = next(r for r in project["releases"] if r["tag"] == "dbv0.4.6")
        shared = next(r for r in project["releases"] if r["tag"] == "dbv0.4.4b")
        self.assertIs(release, newest)
        self.assertIs(latest_release(project, "camera.om5"), newest)
        self.assertIs(latest_release(project, "camera.om5-ii"), newest)
        self.assertIs(latest_release(project, "camera.om3"), shared)
        for camera in ("camera.om5", "camera.om5-ii"):
            self.assertIsNone(release_limit(latest_release(project, camera), camera))
            self.assertIn("does not work", release_limit(historical, camera))
        self.assertIsNone(release_limit(historical, "camera.om3"))
        self.assertEqual(latest_release(project, "camera.pen-f")["tag"], "dbv0.3.2")
        self.assertIn("without saying which features", release_limit(latest_release(project, "camera.pen-f"), "camera.pen-f"))
        newer = dict(release, tag="next-beta", prerelease=True)
        project["releases"].insert(0, newer)
        self.assertIs(latest_release(project, "camera.om5"), newer)
        self.assertIsNone(release_limit(newer, "camera.om5"))
        self.assertIsNone(latest_release(self.catalogue.records["project.caduceus-ep7"], "camera.em10-iv"))
        self.assertTrue(latest_release(self.catalogue.records["project.oly-fw-analysis"], "camera.pen-f")["prerelease"])

    def test_failed_build_warning_reaches_install_decisions(self):
        project = self.catalogue.records["project.db-firmware"]
        # Recreate the catalogue before the follow-up releases.
        failed_index = next(i for i, r in enumerate(project["releases"]) if r["tag"] == "dbv0.4.3")
        project["releases"] = project["releases"][failed_index:]
        failed_date = project["releases"][0]["date"]
        pages = render(self.catalogue)
        warning = "The project reports that this build does not work on this camera."
        for camera in ("om5", "om5-ii"):
            page = pages[f"views/cameras/{camera}.md"]
            self.assertIn(warning, page)
            showcase = page.split("{ #db-firmware }")[1].split("</section>")[0]
            self.assertIn(warning, showcase)
            self.assertNotIn("[Install guide]", showcase)
            project = pages["views/projects/db-firmware.md"].split("{ #for-" + camera + " }")[1].split("</div>")[0]
            self.assertIn(warning, project)
            self.assertIn("Read release notes", project)
            self.assertNotIn("**Get it:**", project)
        # The directory lists only the newest few releases; keep other projects' later releases out of that window.
        for other in self.catalogue.of_type("project"):
            if other["id"] != "project.db-firmware":
                other["releases"] = [r for r in other.get("releases", []) if r["date"] <= failed_date]
        self.assertIn(warning, camera_updates(self.catalogue, "views/cameras/index.md"))
        latest_release(self.catalogue.records["project.db-firmware"])["camera_limits"]["camera.pen-f"] = "features-unspecified"
        self.assertTrue(any("limitation outside" in error for error in self.catalogue.validate()))

    def test_original_camera_links_to_its_own_project_details(self):
        pages = render(self.catalogue)
        self.assertIn("../projects/caduceus-om5.md#for-om5)", pages["views/cameras/om5.md"])
        project = pages["views/projects/caduceus-om5.md"]
        original = project.split("{ #for-om5 }")[1].split("{ #for-om5-ii }")[0]
        self.assertIn("No release for this camera yet", original)
        self.assertNotIn("INSTALL.md", original)
        self.assertIn("Read the OM-5 Mark II install guide", project)

    def test_only_explicit_current_tester_requests_appear_in_camera_directory(self):
        item = self.catalogue.records["project.caduceus-ep7"]["work_items"][0]
        self.assertIn(item["url"], camera_updates(self.catalogue, "views/cameras/index.md"))
        item["state"] = "paused"
        self.assertNotIn(item["url"], camera_updates(self.catalogue, "views/cameras/index.md"))
        item["tester_camera_id"] = "camera.om5"
        self.assertTrue(any("outside the project" in error for error in self.catalogue.validate()))

    def test_camera_note_must_name_a_catalogued_camera(self):
        self.catalogue.records["project.caduceus-om3"]["camera_notes"] = [{"camera_id": "camera.pen-f", "note": "x"}]
        self.assertTrue(any("camera note for camera.pen-f" in e for e in self.catalogue.validate()))

    def test_showcase_image_cannot_claim_uncatalogued_camera(self):
        self.catalogue.records["project.caduceus-om5"]["images"][0]["camera_id"] = "camera.om3"
        self.assertTrue(any("image" in error and "camera outside the project" in error
                            for error in self.catalogue.validate()))

    def test_showcase_feature_cannot_claim_uncatalogued_camera(self):
        self.catalogue.records["project.caduceus-om3"]["features"][0]["camera_ids"] = ["camera.pen-f"]
        self.assertTrue(any("not in the project's camera_ids" in e for e in self.catalogue.validate()))

    def test_releases_must_be_listed_newest_first(self):
        self.catalogue.records["project.caduceus-om3"]["releases"].reverse()
        self.assertIn("project.caduceus-om3: list releases newest first.", self.catalogue.validate())

    def test_project_page_attributes_features_and_warns_before_install(self):
        output = render(self.catalogue)["views/projects/caduceus-om3.md"]
        self.assertIn("As the project describes them", output)
        self.assertIn("Before you install", output)
        self.assertIn("v0.30.3", output)

    def reference(self, node_id="reference.om3-1100.half-press-hook"):
        return self.catalogue.records[node_id]

    def test_reference_rejects_duplicate_address(self):
        twin = copy.deepcopy(self.reference())
        twin["id"] = "reference.om3-1100.half-press-twin"
        self.catalogue.records[twin["id"]] = twin
        self.assertTrue(any("merge them and add an observation" in e for e in self.catalogue.validate()))

    def test_reference_rejects_disassembly_and_byte_dumps(self):
        self.reference()["note"] = "Hook: call 0x60415343,[d2,d3,a2,a3],36 then resume."
        self.assertTrue(any("contains disassembly" in e for e in self.catalogue.validate()))
        self.reference()["note"] = "Stock bytes f1 ec cd cb f7 f0 38 00 11 at the site."
        self.assertTrue(any("contains byte dumps" in e for e in self.catalogue.validate()))

    def test_reference_address_belongs_to_one_build(self):
        self.reference()["firmware_ids"].append("firmware.ep7-1100")
        self.reference()["camera_ids"].append("camera.ep7")
        self.assertTrue(any("exactly one firmware build" in e for e in self.catalogue.validate()))

    def test_reference_requires_pinned_source_and_upstream_link(self):
        self.catalogue.records["source.om3.devnotes"]["revision"] = None
        self.reference()["upstream_detail"] = "https://example.com/notes"
        errors = self.catalogue.validate()
        self.assertTrue(any("is not pinned" in e for e in errors))
        self.assertTrue(any("upstream_detail must link" in e for e in errors))

    def test_reference_status_is_derived_from_observations(self):
        records = self.catalogue.records
        hazard = records["reference.hazard.section-load-order"]
        self.assertEqual(reference_status(records, hazard), "camera-confirmed")
        self.assertEqual(reference_status(records, records["reference.hazard.logical-flash-writes"]), "corroborated")
        self.assertEqual(reference_status(records, records["reference.em5-iii-1700.section-ready-test"]), "single-source")
        self.assertEqual(reference_status(records, self.reference()), "camera-confirmed")
        hazard["conflicts"] = [{"source_ref": "source.om3.devnotes", "summary": "A different load order."}]
        self.assertEqual(reference_status(records, hazard), "disputed")

    def test_hazard_needs_known_symptoms(self):
        hazard = self.catalogue.records["reference.hazard.section-load-order"]
        hazard["symptoms"] = ["symptom.not-in-taxonomy"]
        self.assertTrue(any("unknown symptom symptom.not-in-taxonomy" in e for e in self.catalogue.validate()))
        del hazard["symptoms"]
        self.assertTrue(any("a hazard needs the symptoms" in e for e in self.catalogue.validate()))
        self.reference()["symptoms"] = ["symptom.freeze"]
        self.assertTrue(any("symptoms belong to hazard entries" in e for e in self.catalogue.validate()))

    def test_reference_index_groups_hazards_by_symptom_across_bodies(self):
        output = render(self.catalogue)["views/reference/index.md"]
        section = output.split("## Diagnose by symptom", 1)[1].split("\n## ", 1)[0]
        slow = section.split('<a id="slow-start"></a>', 1)[1].split("<a id=", 1)[0]
        self.assertIn("hazard.section-load-order.md", slow)
        self.assertIn("PEN E-PM2", slow)
        self.assertNotIn("hazard.word-alignment.md", slow)
        page = render(self.catalogue)["views/reference/hazard.section-load-order.md"]
        self.assertIn("(index.md#slow-start)", page)

    def test_platform_entry_needs_known_trait_and_value(self):
        row = self.reference("reference.em5-iii-1700.main-cpu")
        row["trait"] = "trait.not-in-taxonomy"
        del row["value"]
        errors = self.catalogue.validate()
        self.assertTrue(any("choose a trait" in e for e in errors))
        self.assertTrue(any("needs a value" in e for e in errors))

    def test_native_feature_needs_presence_and_known_feature(self):
        row = self.reference("reference.om5-1200.native-nd")
        del row["presence"]
        row["feature_id"] = "feature.not-in-taxonomy"
        errors = self.catalogue.validate()
        self.assertTrue(any("needs a presence" in e for e in errors))
        self.assertTrue(any("choose a feature_id" in e for e in errors))

    def test_build_facts_belong_to_one_build_without_address(self):
        row = self.reference("reference.om5-1200.native-nd")
        row["firmware_ids"].append("firmware.om5-ii-1100")
        row["camera_ids"].append("camera.om5-ii")
        row["address"] = {"space": "runtime-cached", "value": "0x60021020"}
        errors = self.catalogue.validate()
        self.assertTrue(any("describes exactly one firmware build" in e for e in errors))
        self.assertTrue(any("put addresses in their own entries" in e for e in errors))

    def test_build_fact_fields_rejected_on_other_categories(self):
        self.reference()["presence"] = "native"
        self.assertTrue(any("belong to platform and native-feature entries" in e for e in self.catalogue.validate()))

    def test_duplicate_build_fact_rejected(self):
        twin = copy.deepcopy(self.reference("reference.om5-1200.native-nd"))
        twin["id"] = "reference.om5-1200.native-nd-twin"
        self.catalogue.records[twin["id"]] = twin
        self.assertTrue(any("same build and native-feature fact" in e for e in self.catalogue.validate()))

    def test_feature_matrix_and_platform_tables_are_generated(self):
        outputs = render(self.catalogue)
        index = outputs["views/reference/index.md"]
        self.assertIn("## Built-in features by build", index)
        self.assertIn("## Platform by build", index)
        self.assertIn("Native: ND2 to ND16", index)
        self.assertIn("## Firmware and technical reference", outputs["views/research/em5-iii.md"])
        self.assertIn("## Built-in features", outputs["views/firmware/om5-1200.md"])
        self.assertIn("platform and built-in features", outputs["agents/routes/reference/om5.md"])

    def _add_discord_channel_source(self, source_id="source.caduceus-discord.dev-general", channel="dev-general"):
        row = copy.deepcopy(self.catalogue.records["source.caduceus-discord"])
        row.update(id=source_id, channel=channel, locator=f"#{channel} on Caduceus Discord")
        self.catalogue.records[source_id] = row
        self.catalogue.paths[source_id] = "records/sources/caduceus-discord.yaml"
        return row

    def test_discord_source_validation(self):
        row = self._add_discord_channel_source()
        self.assertEqual(self.catalogue.validate(), [])

        del row["server"]
        self.assertTrue(any("discord source requires server" in e for e in self.catalogue.validate()))
        row["server"] = "Caduceus Discord"
        row["tracked_ref"] = "main"
        self.assertTrue(any("tracked_ref" in e for e in self.catalogue.validate()))
        del row["tracked_ref"]
        row["message_url"] = "https://discord.com/channels/1/2/3"
        self.assertTrue(any("message_url requires message_date" in e for e in self.catalogue.validate()))

    def test_discord_only_claims_require_draft(self):
        src = self._add_discord_channel_source()
        ref_row = self.reference()
        ref_row["source_refs"] = [src["id"]]
        ref_row["observations"] = [{"method": "physical-camera", "source_ref": src["id"], "summary": "Observed on camera."}]
        ref_row["upstream_detail"] = None
        self.assertTrue(any("must set review_status: draft" in e for e in self.catalogue.validate()))
        ref_row["review_status"] = "draft"
        self.assertEqual(self.catalogue.validate(), [])

        cap = self.catalogue.records["capability.om5-ii-alpha12-overall"]
        cap["source_refs"] = [src["id"]]
        self.assertTrue(any("capability citing only discord sources must set review_status: draft" in e for e in self.catalogue.validate()))
        cap["review_status"] = "draft"

        ev = self.catalogue.records["evidence.om5-prealpha1-boot"]
        ev["source_refs"] = [src["id"]]
        self.assertTrue(any("evidence citing only discord sources must set review_status: draft" in e for e in self.catalogue.validate()))
        ev["review_status"] = "draft"

        proj = self.catalogue.records["project.caduceus-om3"]
        proj["features"][0]["source_ref"] = src["id"]
        self.assertTrue(any("cites a discord source and must set review_status: draft" in e for e in self.catalogue.validate()))
        proj["features"][0]["review_status"] = "draft"

        proj.setdefault("work_items", []).append({
            "summary": "Discord-reported issue", "state": "open",
            "url": "https://discord.gg/fKpcKGsNPY", "source_ref": src["id"],
        })
        self.assertTrue(any("cites a discord source and must set review_status: draft" in e for e in self.catalogue.validate()))
        proj["work_items"][-1]["review_status"] = "draft"
        self.assertEqual(self.catalogue.validate(), [])

    def test_draft_reference_status_and_upstream_detail_rules(self):
        s1 = self._add_discord_channel_source("source.caduceus-discord.ch1", "ch1")
        s2 = self._add_discord_channel_source("source.caduceus-discord.ch2", "ch2")
        ref_row = self.reference()
        ref_row["source_refs"] = [s1["id"], s2["id"]]
        ref_row["observations"] = [
            {"method": "physical-camera", "source_ref": s1["id"], "summary": "First report.", "author_handle": "alice", "message_date": "2026-12-01"},
            {"method": "static-analysis", "source_ref": s2["id"], "summary": "Second report."},
        ]
        ref_row["upstream_detail"] = None
        ref_row["review_status"] = "draft"
        self.assertEqual(reference_status(self.catalogue.records, ref_row), "draft")

        ref_row["conflicts"] = [{"source_ref": s2["id"], "summary": "Disputed size."}]
        self.assertEqual(reference_status(self.catalogue.records, ref_row), "disputed")
        ref_row["conflicts"] = []

        # Adding a pinned non-Discord physical-camera observation and flipping to verified promotes it.
        non_discord_src = next(
            s["id"] for s in self.catalogue.of_type("source")
            if s.get("upstream_repo") and (s.get("revision") or s.get("content_sha256"))
        )
        ref_row["source_refs"].append(non_discord_src)
        ref_row["observations"].append({"method": "physical-camera", "source_ref": non_discord_src, "summary": "Verified on hardware."})
        # Without upstream_detail, verified fails validation.
        ref_row["review_status"] = "verified"
        self.assertTrue(any("upstream_detail must link" in e for e in self.catalogue.validate()))
        ref_row["upstream_detail"] = f"https://github.com/{self.catalogue.records[non_discord_src]['upstream_repo']}/blob/main/README.md"
        self.assertEqual(self.catalogue.validate(), [])
        self.assertEqual(reference_status(self.catalogue.records, ref_row), "camera-confirmed")

    def test_discord_freshness_is_unsupported(self):
        src = self._add_discord_channel_source()
        result = inspect_remote(src, lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not fetch")))
        self.assertEqual(result["state"], "unsupported")

    def test_draft_badge_and_route_warning_rendered(self):
        src = self._add_discord_channel_source()
        ref_row = self.reference()
        ref_row["source_refs"] = [src["id"]]
        ref_row["observations"] = [{"method": "static-analysis", "source_ref": src["id"], "summary": "Lead.", "author_handle": "bob", "message_date": "2026-12-02"}]
        ref_row["upstream_detail"] = None
        ref_row["review_status"] = "draft"
        outputs = render(self.catalogue)
        page = outputs[f"views/reference/{ref_row['id'].split('.', 1)[1]}.md"]
        self.assertIn("Draft, unverified (Discord)", page)
        self.assertIn("bob, 2026-12-02", page)
        self.assertIn("no upstream repository detail link yet", page)
        self.assertIn('data-draft-filter', outputs["views/reference/index.md"])
        self.assertIn('data-review-status="draft"', outputs["views/reference/index.md"])
        cam_slug = ref_row["camera_ids"][0].split(".", 1)[1]
        self.assertIn("Draft entries are unverified Discord leads, not confirmed facts.", outputs[f"agents/routes/reference/{cam_slug}.md"])


if __name__ == "__main__":
    unittest.main()
