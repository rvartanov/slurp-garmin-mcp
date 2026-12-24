"""The shared standards (docs/standards.md): the page stays true to the repository."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "docs" / "standards.md").read_text(encoding="utf-8")


def test_applied_versions_are_recorded_for_the_check_from_outside():
    # The format is read by the check in the repository of the standards.
    rows = re.findall(
        r"^\|\s*`((?:docs|templates)/[\w.-]+\.md)`\s*\|\s*`([0-9a-f]{64})`\s*\|", PAGE, re.MULTILINE
    )
    assert [path for path, _ in rows] == [
        "docs/shared-standards.md",
        "docs/security-baseline.md",
        "docs/notifications.md",
        "templates/AGENTS.md",
        "templates/CHANGELOG.md",
    ]


def test_every_file_the_page_names_exists():
    ours = PAGE.split("## How the project meets them", 1)[1]
    named = {ROOT / name for name in re.findall(r"`((?:src|tests|tools|deploy|\.github)/[\w./-]*)`", ours)}
    named |= {ROOT / "docs" / link for link in re.findall(r"\]\(([\w./-]+)\)", PAGE)}
    assert len(named) > 15
    assert [str(path) for path in named if not path.exists()] == []


def test_agent_rules_and_security_page_point_to_the_standards():
    for name in ("AGENTS.md", "docs/security.md"):
        assert "standards.md" in (ROOT / name).read_text(encoding="utf-8")


def test_design_system_version_is_recorded():
    record = ROOT / "src/garmin_mcp/access/web/ds/DESIGN-SYSTEM-VERSION"
    assert re.fullmatch(
        r"version: \d+\.\d+\.\d+\ncommit: [0-9a-f]{40}\n", record.read_text(encoding="utf-8")
    )
