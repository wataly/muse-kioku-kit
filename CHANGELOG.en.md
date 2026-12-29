# Changelog

[日本語](CHANGELOG.md) | **English** | [简体中文](CHANGELOG.zh-CN.md)

Newest first. Run `memsearch.py info` to see your version.

## 1.1.1 (2027-01-04)

### Changed

- Renamed the kit from muse-kioku-kit to **muse-omoide-box** (omoide means "memories").
- The README now starts with "just ask your Muse." The command-line steps are collapsed.

### Fixed

- The template did not say what to do when `MEMORY.md` passes the target of 22,000 bytes. It now says to move entries out right away, and the message from `slim.py check` matches.

### Added

- Added three questions to ask before adding anything, and a condition for new entries, to the template.
- Added "Why it gets heavy" to [Keeping memory from bloating](docs/en/slim-memory.md).

### Upgrading from 1.1.0

Run `git pull`. Neither the index nor the model needs rebuilding, and your existing folder can keep its name. If you added the template to `AGENTS.md`, compare it with the new one and update it.

## Documentation only (2026-12-28; the tool stays at 1.1.0)

- Cut the README down to an entry point, moving details to `docs/` (Japanese, English, Chinese) and the history to this file. The README went from about 60KB to about 6KB.
- Moved the instructions an agent reads during installation to `docs/en/for-agents.md`.
- Added a template of rules for `AGENTS.md` (`templates/`, in Japanese, English, and Chinese).

## 1.1.0 (2026-12-28)

### Changed

- `search` now prints a short list, one line per candidate, by default. The 20 candidates and their order are the same as in 1.0.0. `show` prints only the texts you pick. Over 8 queries on the author's memory (107 files, 6,887 chunks), the amount read per search fell from about 3,100 to 1,070 tokens on average, or about 1,440 including two entries read with `show`. (This measures output size only, using a stand-in embedder; tokens were counted with o200k_base.)
- Removed `- claim:` and `- sources:` lines from human-readable output.

### Added

- Added `slim.py` and [Keeping memory from bloating](docs/en/slim-memory.md).

### Fixed

- Changed the agent instructions to "do not search every turn, do not open whole files."
- Stated in the measurements that the two results use different depths (5 and 20).

### Not yet verified

Whether shortening excerpts from 200 to 60 characters makes readers miss the right candidate more often. If in doubt, use `--full` or raise `COMPACT_CHARS` in `memsearch.py`.

### Upgrading from 1.0.0

Run `git pull` in the kit's folder (if you received a zip, overwrite the files and keep `model/`, `index/`, and `.venv/`). Neither the index nor the model needs rebuilding. Two things change.

- `search` now prints a short list by default. Add `--full` for the earlier form (`--json` is unchanged).
- The 1.0.0 README said to search first and then read the text, which encouraged too many searches and reading whole files. If you copied that advice into your own notes, update it to match items 4 and 5 of the [instructions for agents](docs/en/for-agents.md).

## 1.0.0 (2026-12-24)

First public release.

- `search` for the top 20 candidates by meaning, `build` for the index, and `info` for the status
- Lexicon merge (`topics/lexicon.md`), correction marks, and a staleness notice for the index
- README in English and Simplified Chinese
