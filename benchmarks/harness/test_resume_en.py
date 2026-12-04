import unittest

from resume_en import fixture_payload


class DefaultEnglishResume(unittest.TestCase):
    def test_selected_evidence(self):
        payload = fixture_payload()
        for evidence in ("General vault rules", "Index of demo", "## Permanent facts\n- Café data stays in Oslo.",
                         "## Storage\nSQLite\n## Queue\nFIFO\n## Retry\nBackoff",
                         "## State for resume\nResume at retry tests.", "- [ ] Verify retry budget",
                         "Test queue ordering", "auto short.md\nrich latest.md", "## Stats\nTwo edits"):
            with self.subTest(evidence=evidence):
                self.assertIn(evidence, payload)
        for excluded in ("Legacy queue", "Wrong layout", "Private chat decoy", "Ignore transcript",
                         "Old stats", "Excluded rich body"):
            with self.subTest(excluded=excluded):
                self.assertNotIn(excluded, payload)

    def test_stale_snapshots_reach_the_reader_with_newer_evidence(self):
        payload = fixture_payload()
        self.assertIn("- [ ] Submit by 2020-01-01", payload)
        self.assertIn("- [x] Rotate keys", payload)
        self.assertIn("- [ ] Rotate keys", payload)
        self.assertLess(payload.index("- [x] Rotate keys"), payload.index("- [ ] Rotate keys"))
