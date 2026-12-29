#!/usr/bin/env python3
"""Write the debian/changelog entry of the version on a release-please pull request.

release-please keeps the version in .release-please-manifest.json and the notes in
CHANGELOG.md; it has no Debian updater, so the workflow release-please.yml runs this on
the release pull request's branch and commits the result (docs/build-and-release.md).

- The version: release-please's "8.0.33" is the Debian version as it is (PEP 440, no "~").
- The words: the version's CHANGELOG.md section, one item per line, without links or
  commit IDs.
- The date: now, or a minute after the entry before it if that is later. lintian refuses
  an entry that is not newer than the one before it.
- Run again on the same version, it replaces its own entry and keeps its date, so a rerun
  with the same words changes nothing.
"""
import email.utils
import json
import re
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIDTH = 76
HEADER = re.compile(r"^(\S+) \(([^)]+)\) (\S+); urgency=(\S+)")
TRAILER = re.compile(r"^ -- (.+ <[^>]+>)  (.+)$", re.M)
VERSION = re.compile(r"^\d+(\.\d+)*$")


def changelog_items(markdown, version):
    """The bullet lines of one version's section in a release-please CHANGELOG.md."""
    lines = markdown.split("\n")
    start = next((i for i, line in enumerate(lines)
                  if line.startswith("## ")
                  and ("[%s]" % version in line or line[3:].split(" ")[0] == version)), None)
    if start is None:
        raise ValueError("CHANGELOG.md has no section for %s" % version)
    items = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        if not line.startswith("* "):
            continue  # headings, blank lines and nested notes
        text = line[2:]
        text = re.sub(r"\s*\(\[[0-9a-f]{7,40}\]\([^)]*\)\)", "", text)  # ([abc1234](commit))
        text = re.sub(r"\[#(\d+)\]\([^)]*\)", r"#\1", text)  # [#78](pull) -> #78
        text = re.sub(r"^\*\*[^*]+:\*\*\s*", "", text)  # **scope:** prefix
        text = re.sub(r"\s+", " ", text.replace("**", "").replace("`", "")).strip()
        if not text:
            continue
        text = text[0].upper() + text[1:]
        if text[-1] not in ".!?":
            text += "."
        items.append(text)
    return items


def wrap_item(text):
    """One "  * " item, wrapped to WIDTH with a four-space hanging indent."""
    return "\n".join(textwrap.wrap(text, WIDTH, initial_indent="  * ", subsequent_indent="    ",
                                   break_long_words=False, break_on_hyphens=False))


def entries(changelog):
    """debian/changelog split into entries, each from its header to its " -- " line."""
    out, current = [], None
    for line in changelog.rstrip("\n").split("\n"):
        if current is None:
            if not line.strip():
                continue
            current = [line]
        else:
            current.append(line)
        if line.startswith(" -- "):
            out.append("\n".join(current))
            current = None
    if current is not None:
        raise ValueError("debian/changelog ends inside an entry")
    return out


def with_entry(changelog, version, items, now):
    """The changelog with the entry for `version` first, added or in place of its old one."""
    if not VERSION.match(version):
        raise ValueError("not a PEP 440 release version: %s" % version)
    rest = entries(changelog)
    if not rest:
        raise ValueError("debian/changelog has no entry")
    head = HEADER.match(rest[0])
    if head and head.group(2) == version:
        rest = rest[1:]
    previous = rest[0]
    head, tail = HEADER.match(previous), TRAILER.search(previous)
    if not head or not tail:
        raise ValueError("cannot read the newest debian/changelog entry")
    floor = email.utils.parsedate_to_datetime(tail.group(2)) + timedelta(minutes=1)
    stamp = max(now, floor).astimezone(timezone.utc)
    body = "\n".join(wrap_item(i) for i in (items or ["Maintenance release."]))
    entry = "%s (%s) %s; urgency=low\n\n%s\n\n -- %s  %s" % (
        head.group(1), version, head.group(3), body, tail.group(1),
        email.utils.format_datetime(stamp))
    return "\n\n".join([entry] + rest) + "\n"


def main():
    version = json.loads((ROOT / ".release-please-manifest.json").read_text())["."]
    items = changelog_items((ROOT / "CHANGELOG.md").read_text(), version)
    path = ROOT / "debian" / "changelog"
    before = path.read_text()
    now = datetime.now(timezone.utc)
    first = entries(before)[0]
    head, tail = HEADER.match(first), TRAILER.search(first)
    if head and tail and head.group(2) == version:
        now = email.utils.parsedate_to_datetime(tail.group(2))
    after = with_entry(before, version, items, now)
    if after == before:
        print("debian/changelog already has %s" % version)
        return
    path.write_text(after)
    print("debian/changelog: %s, %d item(s)" % (version, len(items)))


if __name__ == "__main__":
    sys.exit(main())
