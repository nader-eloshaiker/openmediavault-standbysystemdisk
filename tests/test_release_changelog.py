"""tools/release-changelog.py: the debian/changelog entry on a release pull request."""
import importlib.util
import os
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(__file__)
spec = importlib.util.spec_from_file_location(
    "release_changelog", os.path.join(HERE, "..", "tools", "release-changelog.py"))
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

OLD = """openmediavault-standbysystemdisk (8.0.32) stable; urgency=low

  * The front LCD works.

 -- Example Maintainer <maintainer@example.org>  Mon, 28 Dec 2026 08:34:55 +1100

openmediavault-standbysystemdisk (8.0.31) stable; urgency=medium

  * A failed fan runs every fan at full speed.

 -- Example Maintainer <maintainer@example.org>  Sun, 27 Dec 2026 10:00:00 +1100
"""

NOTES = """# Changelog

## [8.0.33](https://github.com/example/repo/compare/v8.0.32...v8.0.33) (2026-12-30)


### Bug fixes

* **fans:** the TS-253D fan curve starts at 30 C ([#80](https://github.com/example/repo/issues/80)) ([0123abc](https://github.com/example/repo/commit/0123abcdef))
* a model with no LCD no longer logs a warning at every start, which filled the journal on small systems ([#81](https://github.com/example/repo/issues/81)) ([4567def](https://github.com/example/repo/commit/4567def0))

## [8.0.32](https://github.com/example/repo/compare/v8.0.31...v8.0.32) (2026-12-28)

* an older entry ([1111111](https://github.com/example/repo/commit/1111111))
"""

NOW = datetime(2026, 12, 30, 9, 15, tzinfo=timezone.utc)


class TestReleaseChangelog(unittest.TestCase):
    def test_items_lose_links_commit_ids_and_scopes(self):
        self.assertEqual(rc.changelog_items(NOTES, "8.0.33"), [
            "The TS-253D fan curve starts at 30 C (#80).",
            "A model with no LCD no longer logs a warning at every start, which filled the journal on small systems (#81).",
        ])
        self.assertEqual(rc.changelog_items(NOTES, "8.0.32"), ["An older entry."])
        with self.assertRaises(ValueError):
            rc.changelog_items(NOTES, "8.0.34")

    def test_item_wraps_at_76_columns(self):
        lines = rc.wrap_item(rc.changelog_items(NOTES, "8.0.33")[1]).split("\n")
        self.assertGreater(len(lines), 1)
        self.assertTrue(lines[0].startswith("  * A model"))
        for line in lines:
            self.assertLessEqual(len(line), 76)
        for line in lines[1:]:
            self.assertRegex(line, r"^ {4}\S")

    def test_new_entry_goes_first_signed_like_the_last(self):
        out = rc.with_entry(OLD, "8.0.33", rc.changelog_items(NOTES, "8.0.33"), NOW)
        self.assertTrue(out.startswith("openmediavault-standbysystemdisk (8.0.33) stable; urgency=low\n\n  * The TS-253D"))
        self.assertIn(" -- Example Maintainer <maintainer@example.org>  Wed, 30 Dec 2026 09:15:00 +0000\n\n"
                      "openmediavault-standbysystemdisk (8.0.32)", out)
        self.assertTrue(out.endswith("Sun, 27 Dec 2026 10:00:00 +1100\n"))

    def test_date_never_older_than_the_entry_before(self):
        # 8.0.32 is 21:34:55 UTC on 27 December.
        out = rc.with_entry(OLD, "8.0.33", ["One."], datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc))
        self.assertIn("Sun, 27 Dec 2026 21:35:55 +0000", out)

    def test_rerun_replaces_its_own_entry(self):
        once = rc.with_entry(OLD, "8.0.33", ["First words."], NOW)
        twice = rc.with_entry(once, "8.0.33", ["Better words."], NOW)
        self.assertEqual(twice.count("(8.0.33)"), 1)
        self.assertIn("Better words.", twice)
        self.assertNotIn("First words", twice)
        self.assertEqual(rc.with_entry(once, "8.0.33", ["First words."], NOW), once)

    def test_version_is_pep_440(self):
        with self.assertRaises(ValueError):
            rc.with_entry(OLD, "8.0.33-beta1", ["One."], NOW)

    def test_empty_section_still_makes_an_entry(self):
        self.assertIn("\n  * Maintenance release.\n", rc.with_entry(OLD, "8.0.33", [], NOW))


if __name__ == "__main__":
    unittest.main()
