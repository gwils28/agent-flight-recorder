"""Check that the French and English versions of the documentation stay in sync.

Fails (exit 1) when:
* a source page exists in one language and not in the other;
* the Python cells of a page differ between languages (only ``set_lang`` may change);
* a page with Python cells does not call ``set_lang`` with its own language;
* a rendered page exists in ``fr/`` and not in ``en/`` (or the reverse);
* the root READMEs do not link to each other;
* ``GLOSSARY.md`` is missing or has a row without both terms and both definitions.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CELL = re.compile(r"^```{python}\n.*?^```$", re.M | re.S)
SOURCE_SUFFIXES = {".qmd", ".md", ".ipynb"}


def relative_files(base: Path, suffixes: set[str]) -> set[str]:
    if not base.exists():
        return set()
    return {
        str(p.relative_to(base))
        for p in base.rglob("*")
        if p.suffix in suffixes
        and "shared" not in p.relative_to(base).parts
        and not any(part.startswith((".", "_")) for part in p.relative_to(base).parts)
    }


def check_sources(errors: list[str]) -> int:
    fr, en = (relative_files(ROOT / "src" / lang, SOURCE_SUFFIXES) for lang in ("fr", "en"))
    errors += [f"missing EN source for src/fr/{f}" for f in sorted(fr - en)]
    errors += [f"missing FR source for src/en/{f}" for f in sorted(en - fr)]
    for lang in ("fr", "en"):
        for name in sorted(fr | en):
            path = ROOT / "src" / lang / name
            if path.suffix != ".qmd" or not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            if "```{python}" in text and f'set_lang("{lang}")' not in text:
                errors.append(f'src/{lang}/{name}: python cells without set_lang("{lang}")')
    for name in sorted(n for n in fr & en if n.endswith(".qmd")):
        cells = [
            [c.replace(f'set_lang("{lang}")', "set_lang()") for c in CELL.findall(text)]
            for lang in ("fr", "en")
            for text in [(ROOT / "src" / lang / name).read_text(encoding="utf-8")]
        ]
        if cells[0] != cells[1]:
            errors.append(f"{name}: code cells differ between fr and en")
    return len(fr & en)


def check_outputs(errors: list[str]) -> int:
    fr, en = (relative_files(ROOT / lang, {".html"}) for lang in ("fr", "en"))
    if not fr and not en:
        return 0
    errors += [f"rendered fr/{f} has no en/ twin" for f in sorted(fr - en)]
    errors += [f"rendered en/{f} has no fr/ twin" for f in sorted(en - fr)]
    return len(fr & en)


def check_readmes(errors: list[str]) -> None:
    en, fr = ROOT / "README.md", ROOT / "README.fr.md"
    if not fr.exists():
        errors.append("README.fr.md is missing")
        return
    if not re.search(r"\]\(README\.fr\.md\)", en.read_text(encoding="utf-8")):
        errors.append("README.md does not link to README.fr.md")
    if not re.search(r"\]\(README\.md\)", fr.read_text(encoding="utf-8")):
        errors.append("README.fr.md does not link to README.md")


def check_glossary(errors: list[str]) -> int:
    path = ROOT / "GLOSSARY.md"
    if not path.exists():
        errors.append("GLOSSARY.md is missing")
        return 0
    rows = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
    terms = 0
    for line in rows[2:]:  # skip header and separator
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 4 or not all(cells):
            errors.append(f"GLOSSARY.md: incomplete row: {line[:60]}")
        terms += 1
    return terms


def main() -> int:
    errors: list[str] = []
    n_sources = check_sources(errors)
    n_outputs = check_outputs(errors)
    check_readmes(errors)
    n_terms = check_glossary(errors)
    for error in errors:
        print(f"parity: {error}", file=sys.stderr)
    if errors:
        return 1
    print(f"parity: OK ({n_sources} source pairs, {n_outputs} rendered pairs, {n_terms} terms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
