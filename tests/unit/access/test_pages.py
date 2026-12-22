"""House rules for the pages: both languages, tokens only."""

import re
from importlib.resources import files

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
