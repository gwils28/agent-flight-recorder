from __future__ import annotations

import re
from pathlib import Path

import pytest

from flightrec import i18n


def test_every_label_exists_in_both_languages_with_the_same_fields():
    for key, texts in i18n.LABELS.items():
        assert set(texts) == set(i18n.LANGS) and all(texts.values()), key
        assert len({tuple(re.findall(r"{\w+}", x)) for x in texts.values()}) == 1, key


def test_unknown_language_is_refused():
    with pytest.raises(ValueError):
        i18n.set_lang("de")


def test_no_em_dash_in_the_repository():
    root = Path(__file__).resolve().parents[1]
    suffixes = {".py", ".md", ".qmd", ".yaml", ".yml", ".toml", ".html", ".scss"}
    folders = ("src", "tests", "lab", "scripts", "collector", "deploy", ".github")
    files = [*root.glob("*.md"), *(p for f in folders for p in (root / f).rglob("*"))]
    bad = [p for p in files if p.suffix in suffixes and chr(0x2014) in p.read_text("utf-8")]
    assert bad == []
