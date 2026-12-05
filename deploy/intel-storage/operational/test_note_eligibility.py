#!/usr/bin/env python3
"""Tests for the intelligence-notes eligibility rule (note_eligibility.py), the local write guard that applies it, the eligible-view
SQL it generates (notes_eligible.sql) and the migrate projection that copies only eligible rows. No database is needed: the SQL is
checked as text, and PostgreSQL is not run here. Run: python3 -B -m pytest -p no:cacheprovider test_note_eligibility.py
"""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import local_guard as g
import note_eligibility as ne

PROVENANCE = {"captured_item_id": "abc", "source_channel": "telegram", "captured_at": "2026-12-01", "promotion_reason": "classification=mission confidence=0.90"}


def note(**over):
    row = {"title": "Ofcom consultation on spectrum", "raw_content": "Regulator opened a consultation on spectrum fees.",
           "source": "capture:telegram", "source_url": None, "tags": ["mission"], "classification": "mission",
           "triage_summary": None, "metadata": dict(PROVENANCE)}
    row.update(over)
    return row


class Decide(unittest.TestCase):
    def test_promoted_mission_and_decision_with_provenance_are_eligible(self):
        self.assertEqual(ne.decide(note()), "eligible")
        self.assertEqual(ne.decide(note(classification="decision", tags=["decision"])), "eligible")

    def test_research_and_reference_follow_the_rollback_rule(self):
        self.assertEqual(ne.decide(note(classification="research", metadata={}, tags=["research"])), "eligible")
        self.assertEqual(ne.decide(note(classification="reference", metadata={})), "eligible")

    def test_mission_or_decision_without_capture_provenance_is_not_eligible(self):
        for key in ne.PROVENANCE_KEYS:
            meta = dict(PROVENANCE)
            del meta[key]
            self.assertEqual(ne.decide(note(metadata=meta)), "no-provenance", key)
        self.assertEqual(ne.decide(note(metadata={})), "no-provenance")
        self.assertEqual(ne.decide(note(classification="decision", metadata={})), "no-provenance")

    def test_manual_and_unclassified_notes_are_not_eligible(self):
        self.assertEqual(ne.decide(note(classification=None, source="manual", metadata={}, tags=[])), "class")
        self.assertEqual(ne.decide(note(classification="personal")), "class")

    def test_personal_sources_and_channels_are_not_eligible(self):
        self.assertEqual(ne.decide(note(source="personal")), "personal-source")
        self.assertEqual(ne.decide(note(source="Health")), "personal-source")
        meta = dict(PROVENANCE, source_channel="capacity")
        self.assertEqual(ne.decide(note(metadata=meta)), "personal-channel")

    def test_links_wait_for_the_publisher_rule(self):
        self.assertEqual(ne.decide(note(source_url="https://example.org/a")), "source-url")
        self.assertEqual(ne.decide(note(source_url="")), "source-url")

    def test_personal_publisher_and_reproduced_tags_are_not_eligible_in_any_case(self):
        for tag in ("personal", "HEALTH", "body", "capacity", "restricted", "Publisher", "syndicated", "reproduced"):
            self.assertEqual(ne.decide(note(tags=["mission", tag])), "tag", tag)

    def test_content_screen_catches_personal_health_capacity_and_publisher_terms(self):
        for text in ("Booked a medication review", "Sleep pattern notes", "My family plan", "Capacity check-in result",
                     "Recovery Pulse trend", "Reprinted from The Guardian", "burnout risk in the team"):
            self.assertEqual(ne.decide(note(raw_content=text)), "content", text)
        self.assertEqual(ne.decide(note(title=None, triage_summary="Note about my Doctor visit")), "content")

    def test_content_screen_is_word_bounded_and_case_insensitive(self):
        self.assertEqual(ne.decide(note(raw_content="Personalisation of training data")), "eligible")
        self.assertEqual(ne.decide(note(raw_content="sleeper cell reporting")), "eligible")
        self.assertEqual(ne.decide(note(raw_content="SLEEP")), "content")

    def test_content_screen_reads_triage_summary(self):
        self.assertEqual(ne.decide(note(triage_summary="Officer: mood of the room is poor")), "content")

    def test_null_and_malformed_metadata_fail_closed(self):
        self.assertEqual(ne.decide(note(metadata=None)), "no-provenance")
        self.assertEqual(ne.decide(note(metadata="not-a-dict")), "no-provenance")
        self.assertEqual(ne.decide(note(tags="mission")), "tags")
        self.assertEqual(ne.decide(note(source=None)), "source-missing")

    def test_is_eligible_matches_decide(self):
        self.assertTrue(ne.is_eligible(note()))
        self.assertFalse(ne.is_eligible(note(source="personal")))


class SqlRule(unittest.TestCase):
    def test_generated_sql_carries_every_term_of_the_rule(self):
        sql = ne.ELIGIBLE_SQL
        for value in ne.CLASSES + ne.PERSONAL_SOURCES + ne.EXCLUDED_TAGS:
            self.assertIn(f"'{value}'", sql)
        for key in ne.PROVENANCE_KEYS:
            self.assertIn(f"metadata->>'{key}' is not null", sql)
        self.assertIn("source_url is null", sql)
        self.assertIn(ne.CONTENT_PATTERN, sql)
        self.assertEqual(sql.count("'") % 2, 0)

    def test_content_pattern_is_the_same_expression_in_sql_and_python(self):
        self.assertEqual(ne.CONTENT_PATTERN, ne._CONTENT.pattern)
        self.assertIn(r"\Z", ne.CONTENT_PATTERN)

    def test_unsafe_literal_refused(self):
        with self.assertRaises(ValueError):
            ne._in(("it's",))

    def test_shipped_view_file_embeds_the_predicate_and_keeps_base_table_closed(self):
        text = (HERE / "notes_eligible.sql").read_text()
        self.assertIn(ne.ELIGIBLE_SQL, text)
        self.assertIn(f"create or replace view public.{ne.NOTES_ELIGIBLE_NAME} with (security_barrier = true) as", text)
        self.assertIn("with check option;", text)
        self.assertIn("revoke all on public.intelligence_notes from intel_app, intel_read;", text)
        self.assertNotRegex(text, r"grant [^;]*on public\.intelligence_notes to")
        self.assertIn(f"grant select, insert, update on public.{ne.NOTES_ELIGIBLE_NAME} to intel_app;", text)
        self.assertIn(f"grant select on public.{ne.NOTES_ELIGIBLE_NAME} to intel_read;", text)


class WriteGuard(unittest.TestCase):
    name = ne.NOTES_ELIGIBLE_NAME

    def body(self, doc):
        return json.dumps(doc).encode()

    def test_reads_and_other_names_are_not_affected(self):
        self.assertFalse(g.refuses_note_write(self.name, "GET", None))
        self.assertFalse(g.refuses_note_write(self.name, "HEAD", None))
        self.assertFalse(g.refuses_note_write("alerts", "POST", self.body({"x": 1})))

    def test_eligible_insert_is_allowed_and_personal_insert_refused(self):
        ok = {"classification": "mission", "source": "capture:telegram", "tags": ["mission"], "raw_content": "Spectrum fees",
              "metadata": PROVENANCE}
        self.assertFalse(g.refuses_note_write(self.name, "POST", self.body(ok)))
        self.assertFalse(g.refuses_note_write(self.name, "POST", self.body([ok, dict(ok, raw_content="Spectrum")])))
        self.assertTrue(g.refuses_note_write(self.name, "POST", self.body(dict(ok, source="personal"))))
        self.assertTrue(g.refuses_note_write(self.name, "POST", self.body([ok, dict(ok, tags=["health"])])))
        self.assertTrue(g.refuses_note_write(self.name, "POST", self.body({"raw_content": "Captain's log", "source": "manual"})))

    def test_insert_shapes_that_cannot_be_judged_are_refused(self):
        ok = {"classification": "research", "source": "capture:web", "raw_content": "x", "metadata": {}}
        self.assertTrue(g.refuses_note_write(self.name, "POST", self.body(ok), prefer="resolution=merge-duplicates"))
        self.assertTrue(g.refuses_note_write(self.name, "POST", b"not json"))
        self.assertTrue(g.refuses_note_write(self.name, "POST", None))
        self.assertTrue(g.refuses_note_write(self.name, "POST", self.body([])))
        self.assertTrue(g.refuses_note_write(self.name, "POST", self.body(["x"])))

    def test_patch_may_not_touch_fields_the_rule_reads(self):
        self.assertFalse(g.refuses_note_write(self.name, "PATCH", self.body({"status": "ROUTED", "routed_to_id": "M1"})))
        for key in ("tags", "classification", "source", "source_url", "metadata", "title", "raw_content", "triage_summary", "Tags"):
            self.assertTrue(g.refuses_note_write(self.name, "PATCH", self.body({key: "x"})), key)
        self.assertTrue(g.refuses_note_write(self.name, "PATCH", self.body(["not", "an", "object"])))

    def test_delete_refused_on_eligible_name(self):
        self.assertTrue(g.refuses_note_write(self.name, "DELETE", None))


class Projection(unittest.TestCase):
    class Fake:
        def rows(self, sql):
            return []

    def test_notes_projection_copies_only_eligible_rows(self):
        import migrate
        columns = [("id", "uuid"), ("title", "text"), ("raw_content", "text"), ("tags", "text[]"), ("classification", "text")]
        sql = migrate.projection(self.Fake(), "intelligence_notes", columns)
        self.assertIn(f"where ({ne.ELIGIBLE_SQL})", sql)

    def test_other_tables_are_not_filtered_by_the_notes_rule(self):
        import migrate
        sql = migrate.projection(self.Fake(), "alerts", [("id", "uuid"), ("title", "text")])
        self.assertNotIn("classification", sql)
        self.assertNotIn(" where ", sql)


class NotesRouting(unittest.TestCase):
    def test_base_table_passes_to_hosted_and_eligible_view_is_local(self):
        local = frozenset(x.strip() for x in (HERE / "local_names.txt").read_text().split() if x.strip())
        hosted = g.load_hosted_routes((HERE / "hosted_routes.txt").read_text(), local)
        self.assertEqual(g.route("/rest/v1/intelligence_notes?select=id", "GET", local, hosted), ("hosted", "/rest/v1/intelligence_notes?select=id"))
        self.assertEqual(g.route("/rest/v1/intelligence_notes_eligible", "POST", local, hosted)[0], "local")
        self.assertNotIn("intelligence_notes", local)


if __name__ == "__main__":
    unittest.main(verbosity=2)
