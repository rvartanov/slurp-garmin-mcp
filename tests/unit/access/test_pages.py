"""House rules for the pages: both languages, tokens only."""

import re
from importlib.resources import files
from pathlib import Path

import pytest

from garmin_mcp.access import admin_pages, pages


@pytest.mark.parametrize("TEXT", [pages.TEXT, admin_pages.TEXT, admin_pages.DETAILS])
def test_both_languages_have_the_same_texts(TEXT):
    assert TEXT["en"].keys() == TEXT["nl"].keys()
    for key, english in TEXT["en"].items():
        assert re.findall(r"{\w+}", english) and set(re.findall(r"{\w+}", english)) == set(
            re.findall(r"{\w+}", TEXT["nl"][key])
        ) or "{" not in english + TEXT["nl"][key], key


def test_own_styles_use_design_tokens_only():
    web = files("garmin_mcp.access").joinpath("web")
    css = re.sub(r"/\*.*?\*/", "", web.joinpath("app.css").read_text(), flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb|hsl", css)
    known = set(re.findall(r"(--[\w-]+)\s*:", web.joinpath("ds", "tokens.css").read_text()))
    assert set(re.findall(r"var\((--[\w-]+)", css)) <= known


def test_icon_copies_are_the_approved_ones():
    root = Path(__file__).resolve().parents[3]
    brand = root / "brand" / "icons"
    for icon in files("garmin_mcp.access").joinpath("web", "icons").iterdir():
        if icon.name != "megavibe.svg":
            assert icon.read_bytes() == (brand / icon.name).read_bytes(), icon.name
    assert (root / "dxt" / "icon.png").read_bytes() == (brand / "icon-512.png").read_bytes()


def test_every_link_in_a_page_and_the_manifest_is_served():
    html = pages.page("nl", "x", "").body.decode()
    manifest = pages.asset("manifest.webmanifest").body.decode()
    names = re.findall(r'"/assets/([^"]+)"', html + manifest)
    assert {"icon.svg", "manifest.webmanifest", "icon-maskable-512.png"} <= set(names)
    for name in names:
        assert pages.asset(name).status_code == 200, name
    assert pages.asset("icon.svg").media_type == "image/svg+xml"
    assert "Onderdeel van MegaVibe" in html
