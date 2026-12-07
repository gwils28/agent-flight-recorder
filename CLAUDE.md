# Agent Flight Recorder

Bilingual Quarto course backed by a working telemetry system. Choices: `IMPLEMENTATION_NOTES.md`.

## Commands
- `make check` before any commit; `make docs` after touching `src/fr`, `src/en` or `course.py`.
- `make validate` then `make up && make e2e` after touching `collector/`: validation alone missed real leaks.
- `make eval-live` calls a paid model: ask first.

## Rules
- Code, comments, cells: English. Python cells are identical in both languages except `set_lang`;
  printed text and figure labels go through `flightrec.i18n.t()`.
- A page changed in `src/fr/` changes in `src/en/` in the same commit. New terms go to `GLOSSARY.md`.
- Figures quoted in the course come from `results/*.json`: update the prose when they change.
- Never record exception messages or raw content on a span.
- Datasets are never committed (TRAIL forbids redistribution).
- Never use the em dash character.
