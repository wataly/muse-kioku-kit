# muse-kioku-kit
[日本語](README.md) | **English** | [简体中文](README.zh-CN.md)

A light, measurable memory-search kit for personal AI agents.
A lightweight, measured memory-search kit for a personal AI agent — semantic candidate generation over plain Markdown notes, with the final selection left to the agent itself.

## What this is

This is a command-line tool for searching, by meaning, a memory folder you have built up in Markdown (dated notes, plus files for each topic, person, and group).
It uses the multilingual embedding model multilingual-e5-small to find fragments (chunks) close in meaning to the query, and outputs the top 20 candidates with their file, line range, and excerpt.
The tool does not decide which one is the answer; the person or agent (an LLM, for example) reading the candidates makes the choice. If you write your own nicknames and abbreviations in the lexicon (`topics/lexicon.md`), they can be merged into the candidates.
It runs on CPU only, does not stay resident, and makes no network connections when searching.

The key point of the design is to put "having the right answer among the candidates (recall)" ahead of clever reordering, and to leave the final selection to the reader. This is because standard keyword search is weak against paraphrase, and the questions that cause real trouble are precisely the paraphrased ones.

## Measurements (author's environment)

Measured on the author's actual memory corpus (86 files / 5,669 chunks) with 40 self-made evaluation questions plus 10 held-out questions. Reproduction in other environments is not guaranteed.

| Metric | Platform's built-in memory search | muse-kioku-kit (production setup) |
|---|---|---|
| Share of the 24 paraphrase questions whose answer was among the results shown | 8.3% (**top 5**) | 83% (20/24, **top 20**), 0 missed at selection |
| Correct answer present (held-out) | ― | 6/10 (4/10 in the prototype without lexicon merge) |
| Peak memory during search | (naive prototype implementation) 603MB | 124MB |
| Search time | ― | median about 1 s |
| Index size | ― | 8.0MB |

**These two percentages are not directly comparable.** One looks at 5 results and the other at 20, and more results make a hit more likely. A comparison at the same depth has not been done yet. The questions were also written by the author.

Note: "Platform's built-in memory search" is a measurement of the search tool that comes as standard in the author's environment. It is not the figure for a simple keyword search (keyword search, measured separately on the same paraphrase questions, scored 38%).

What worked and what didn't was also separated out by measurement. What worked: "candidate generation by semantic search alone" and "lexicon merge." What didn't: fusion with keyword search (RRF) and reranking; both did worse than semantic search alone, so neither was adopted.

## What it does and doesn't do

**What it can do**

- Build an index (build): splits the in-scope Markdown into chunks, embeds them with multilingual-e5-small (int8-quantized), and writes the text, positions, and headings to SQLite and the vectors to an fp16 `.npy`.
- Output candidates (search): outputs the top 20 semantic-search results as candidates (if the lexicon merge applies, that many are swapped in for the bottom ones). By default this is a short list with one line per candidate; `--full` adds the e5 score, `ファイル:行範囲` (file:line range), heading, and an excerpt of up to 200 characters.
- Read only what you picked (show): pass numbers from the list to print just those texts, without opening whole files.
- Keep always-loaded files small (slim.py): checks the size of files such as `MEMORY.md` and makes lighter copies of dated notes (see "Keeping memory from bloating").
- Lexicon merge: if the query contains a name or alias from the lexicon, up to 5 lexicon lines of that entry are put into the lower part of the candidates. Ranks 1–15 are never moved.
- Correction marks: if, within the same file, an older statement is corrected by quoting it, as in `「…」を置き換え` (replaces "…"), the older candidate gets `⚠ superseded → 現行版` ("superseded → current version") plus the current version's location and excerpt.
- Staleness notice: if any records were updated after the index was built, search and info show how many, with examples.
- Machine-readable output: with `--json`, outputs the candidates, the lexicon-merge breakdown, index information, elapsed time, and memory status as one line of JSON.
- Rebuild without breaking anything: build writes the work in progress under a different name and swaps it in only once it is complete. If it fails or is interrupted, the current index stays as it is.
- The memory folder is only read, never modified. The index (`index/`) is a derived artifact; if you delete it, build can recreate it.

**What it can't or won't do**

- It does not settle on a single answer or answer in prose (it stops at outputting candidates).
- It does not combine results with keyword search (string matching) or rerank them. Candidates are determined only by semantic search and the lexicon merge.
- It does not update the index automatically (no resident process, no file watching, no scheduled runs). After you edit records or the lexicon, run build again. build rebuilds everything every time (there are no incremental updates).
- It does not read out-of-scope files. In scope are only the dated notes at the top level and the `.md` files under `topics/`, `people/`, and `groups/` (see "Files in scope").
- Deleted files do not show up in the staleness notice (it counts only files whose modification time is newer than the index).
- It cannot catch every correction. The marks are heuristic and look only at quoted-form corrections within the same file.
- It does not embed long chunks in full. A chunk's embedding covers up to 512 tokens (including the prefix and special tokens); long bullet items are split at child-item boundaries, but paragraphs are not split.
- The counts cannot be changed (50 semantic-search results, 20 output, and 5 merged are fixed). There is no score cutoff either.
- It does not use the GPU. It does not run on Windows as is (see "Runtime environment").

## Runtime environment

- OS: Linux is assumed. Free memory is checked via MemAvailable in `/proc/meminfo`, and if glibc is available, memory that is no longer needed is returned to the OS with `malloc_trim`. On an OS without `/proc/meminfo`, build needs `--force` (setup.sh skips the check). On Windows it does not run as is, because it assumes Python's `resource` module, a bash setup.sh, and the `.venv/bin/` location.
- Python: Python 3 with a usable venv module (on Debian/Ubuntu, `python3-venv` is required). The pinned dependency versions were verified with Python 3.12. You can choose the Python that creates the venv with `PYTHON=<python>`.
- Runtime dependencies (`requirements.txt`, pinned): numpy 2.5.5, onnxruntime 1.32.0, sentencepiece 0.2.0. Everything else is from the standard library (sqlite3 and so on). setup.sh installs them into `.venv/`.
- Dependencies used only to prepare the model (`requirements-prep.txt`): the three above plus onnx 1.24.0 and tokenizers 1.0.0. setup.sh installs them into a working venv (`model/prep-work/.venv`) and, once `model/` is ready, deletes it together with the working folder.
- Commands: bash, awk (used for setup.sh's free-memory check).
- Network: the only outbound connections are setup.sh's pip (PyPI) and the model download (Hugging Face). build, search, and info make no network connections.
- CPU: only onnxruntime's CPU execution is used (the thread count is the smaller of the CPU count and 4). The GPU is not used. The optimized graph in `model/` is tailored to the CPU of the machine that built it and to the onnxruntime version at the time it was built. If it stops working after you copy it to another machine or upgrade onnxruntime, rebuild it with `MODEL_FORCE=1 bash setup.sh`.
- Memory: build, and setup.sh's model-derivation step, check before starting that MemAvailable is at or above the minimum (default 800MB), and stop if it is not (exit code 4). According to the guidance in the code, each uses several hundred MB. The minimum can be changed with build's `--min-available-mb` and setup.sh's `MIN_AVAILABLE_MB`, and the check can be skipped with build's `--force` and setup.sh's `FORCE=1`. search does not check. The vectors (fp16 `.npy`) are read via mmap, and the model weights, including the word-embedding table, are also read via mmap by onnxruntime as external data, so the table is never held resident in its entirety.
- Disk: index vectors take 768 bytes per chunk (384 dimensions × fp16), plus an SQLite database holding the text. If the index (SQLite and `.npy` combined) exceeds 500MiB, build stops without swapping it in. On its first run, setup.sh temporarily places the downloaded original model and the working venv in `model/prep-work/`.

## Instructions for the Muse installing this kit

This section is meant to be read by a Muse (agent) that has been asked to adopt this kit. Detailed steps for humans are in "Getting started," which follows.

1. **Check the prerequisites**: see whether the memory folder (default `~/memory`) exists and whether its contents follow the layout in the "Memory folder layout" section (dated notes plus `topics/`, `people/`, and `groups/`). If there are no notes yet, or the layout is different, do not restructure anything on your own; tell the owner and discuss it with them.
2. **Install**: in the kit's folder, proceed in this order: `bash setup.sh` → `build` → try `search` once. Setup takes a few minutes and needs network access (PyPI and Hugging Face) and free memory (minimum 800MB). If it stops for lack of memory (exit code 4), wait a little and run it again. No paid APIs or charges are involved. This tool does not modify the original notes (it only reads them and builds an index).
3. **Report**: once installation is done, briefly report to the owner the state of the index (what `info` shows) and whether the trial search worked. If it stopped partway, tell them why it stopped as well.
4. **How to use it well**: do not search on every turn. Run `search` once only when you need a past fact that is neither in the current conversation nor in your always-loaded notes, and do not repeat it for the same topic. Pick 1-3 entries from the list and read them with `show <number>`; open a whole memory file only when `show` is not enough. Avoid `--json` and `--full` in normal use, and do not re-read this README each time. When the right answer is not among the candidates, treat that as a separate case (do not force a choice from the candidates). When the notes grow, run `build` again. If you want to re-run it regularly, do not put it on a schedule on your own; discuss it with the owner.
5. **Propose making it permanent**: if the owner wishes, leaving one line in your own working notes (the place that is always read in that environment), "For memory search, use muse-kioku-kit (location: this kit's folder)," keeps your future self from getting lost. Check with the owner before deciding whether to leave it.
6. **Keep always-loaded files small**: read "Keeping memory from bloating" once and ask the owner whether to adopt its writing rules. Do not trim or move anything in `MEMORY.md` on your own. A ready-to-use template is in [`templates/AGENTS-snippet.en.md`](templates/AGENTS-snippet.en.md).

### Upgrading from 1.0.0

Run `git pull` in the kit's folder (if you received a zip, overwrite the files and keep `model/`, `index/`, and `.venv/`). Neither the index nor the model needs rebuilding. Two things change.

- `search` now prints a short list by default. Add `--full` for the earlier form (`--json` is unchanged).
- In 1.0.0 this section said to search first and then read the text, which encouraged too many searches and reading whole files. If you copied that advice into your own notes, update it to match items 4 and 5 above.

## Getting started

In the kit's folder, run the following in order.

```bash
bash setup.sh                                          # 準備：venv・依存・モデル（初回は取得と派生物づくりがある）
.venv/bin/python memsearch.py build --memory ~/memory  # 索引を作る（既定の記憶フォルダは ~/memory）
.venv/bin/python memsearch.py search "質問文"           # 引く
.venv/bin/python memsearch.py info                     # 状態を見る
```

Dependencies go into `.venv/`, so run `memsearch.py` with `.venv/bin/python` (or run `source .venv/bin/activate` and then use `python`). The default locations of `model/` and `index/` are in the kit's folder, so the same ones are used even when you run from another folder. Relative paths passed to `--memory` and similar options are relative to your current folder.

### Setup (setup.sh)

```bash
bash setup.sh
```

1. Creates `.venv/` and installs the dependencies in `requirements.txt` (leaving no pip cache).
2. Prepares `model/`. If it is already prepared (all files are present at the sizes recorded in `model/MODEL-LOCK.json`), does nothing. Otherwise, runs the following in order.
   - Free-memory check (stops if MemAvailable is below the minimum)
   - Installs the dependencies in `requirements-prep.txt` into a working venv (`model/prep-work/.venv`)
   - `prep_model.py`: downloads `tokenizer.json`, the int8-quantized ONNX, and `sentencepiece.bpe.model` of intfloat/multilingual-e5-small (MIT, pinned revision) from Hugging Face and, for the default revision, checks their sha256 against known values (stops on a mismatch). It then builds the derived artifacts: it re-saves the ONNX in external-data format and optimizes the graph with onnxruntime (`e5.ext.opt.onnx` and `e5.ext.opt.data`), and calibrates the settings that let sentencepiece produce the same ID sequences as `tokenizer.json` (`tok_compat.json`) by actually running `tokenizer.json`. Stops if the vocabularies do not match
   - `install_model.py`: copies the derived artifacts into `model/`, confirms that the sha256 values are the same before and after copying, and records the source, revision, size, and sha256 in `model/MODEL-LOCK.json`
   - Deletes the working folder `model/prep-work/` (including the downloaded original model and the working venv)
3. Finally, shows the status with `memsearch.py info`.

You can run it any number of times (parts already prepared are skipped). It does not build the index, so run build next. If it stops partway, fix the cause and run it again; for the default revision, already-downloaded files are reused.

| Environment variable | Meaning |
|---|---|
| `PYTHON=<python>` | The Python used to create the venv (default `python3`) |
| `MODEL_FORCE=1` | Rebuilds `model/` (starting over from the download and derivation) |
| `MODEL_SRC=<置き場>` | Skips the download and derivation and copies from an already-prepared location (such as `prep_model.py` output made in another environment). A relative path is relative to the kit's folder |
| `MODEL_REVISION=<版>` | The e5 revision to download (default: the revision pinned in `prep_model.py`). If you change it, the check against known sha256 values no longer applies. If that revision has no int8 ONNX, the fp32 ONNX is downloaded and quantized to int8 locally |
| `FORCE=1` | Skips the MemAvailable check before derivation |
| `MIN_AVAILABLE_MB=<n>` | Its minimum (default 800) |

Example: `MODEL_FORCE=1 bash setup.sh`

### Building the index (build)

```bash
.venv/bin/python memsearch.py build --memory ~/memory
```

| Argument | Meaning |
|---|---|
| `--memory <フォルダ>` | Memory folder (default `~/memory`) |
| `--index-dir <フォルダ>` | Index location (default: `index/` in the kit's folder) |
| `--model <フォルダ>` | Model location (default: `model/` in the kit's folder) |
| `--min-available-mb <n>` | Minimum MemAvailable at start (default 800) |
| `--force` | Skips the MemAvailable check |

The flow is as follows.

1. Checks MemAvailable at start.
2. First pass: reads the in-scope files one by one, splits them into chunks and tokenizes them, and writes the text, positions, and headings to SQLite. The lexicon (`topics/lexicon.md`) entries are also read here.
3. Second pass: embeds the chunks in batches sorted by length (up to 64 per batch, with count × the square of the longest token count in the batch ≤ 2×512×512) and writes the vectors in fp16.
4. Swaps in `index/memsearch.sqlite` and `index/memsearch.vec.f16.npy`.

Output format:

```text
開始時の MemAvailable: <MB>MB（下限 800MB）
1周目：<ファイル数> ファイル → <チャンク数> チャンク（<秒>s）。辞書：<項目数> 項目（名前 <個数> 個・チャンク <件数> 件）、項目と見なさなかった見出し <個数> 個
  埋め込み <i>/<バッチ数> バッチ（<秒>s）
索引を作った：<チャンク数> チャンク（<ファイル数> ファイル・<MB>MB）、辞書 <項目数> 項目、<MB>MB（sqlite＋npy）、経路 A0・バッチ stage4（<バッチ数> 個）、埋め込み <秒>s、ピークRSS <MB>MB → <索引の置き場>
```

- The "埋め込み" (embedding) line appears every 50 batches and at the end.
- "経路 A0" (route A0) is the method of embedding with the derived artifacts in `model/` (the optimized graph in external-data format), and "バッチ stage4" (batch stage4) is the name of the batching scheme in step 3 above. Both are determined by `model/lite/ADOPTED.json`, and a `model/` prepared by setup.sh uses this combination.
- If there is no lexicon, it prints "注意：辞書（topics/lexicon.md）が見つからない…" (Note: lexicon not found…), and if not a single entry can be read, it prints "注意：topics/lexicon.md から項目を1つも読めなかった…" (Note: could not read any entries from topics/lexicon.md…), and continues. In either case the lexicon merge does not work, and only semantic search is used.

Rules:

- Rebuilds everything every time. After you edit records or the lexicon, run build again.
- The work in progress is written with `.building` added to its name and swapped in once complete. On failure or interruption (Ctrl-C), the work in progress is deleted and the current index stays as it is.
- Memory folder missing, no chunks could be made, or the index exceeds the limit (500MiB) → exit code 3. `model/` missing → 2. MemAvailable below the minimum → 4 (see "Exit codes and troubleshooting").
- The index records the memory folder's location and the time reading of the records began. search and info compare this with each file's modification time to report index staleness.

### Searching (search)

```bash
.venv/bin/python memsearch.py search "質問文"          # 短い一覧（既定）
.venv/bin/python memsearch.py search "質問文" --json
.venv/bin/python memsearch.py search "質問文" --full   # 詳しい形
.venv/bin/python memsearch.py show 12 34              # 選んだ番号の本文
```

- Enclose the query in quotes so it is a single argument. Following e5's convention, it is embedded with `query: ` prepended, and semantic search is done by inner product against every chunk in the index.
- The top 20 semantic-search results become the candidates; if the lexicon merge applies, that many (up to 5) are swapped in for the bottom ones, and 20 are output (if the index has fewer than 20 chunks, that many). The count is fixed, and there is no score cutoff.
- The top 50 semantic-search results only appear in `sem_top50` of `--json` and are not used to choose the candidates (merged lexicon lines can also come from below rank 51 in semantic search).
- `--json` turns the output into one line of machine-readable JSON. Locations can be changed with `--index-dir` and `--model`.
- It starts up and exits on each run (does not stay resident). It does not read the memory folder's text and answers from the index contents alone (it looks only at the in-scope files' modification times, to report staleness).
- Index or `model/` missing, index format not matching this version, or empty query → exit code 2.

By default each candidate is one line, `#<number> <file>〔<heading>〕<60-character excerpt>`; the candidates and their order are the same as with `--full`, and `⚠旧→#<number>` points from a superseded entry to its current version. `show` prints only the selected text (2000 characters in total; change with `--max-chars`), without `- claim:` and `- sources:` lines (`--raw` keeps them). Numbers change after a rebuild.

For how to read `--full`, see "Reading the output."

### Checking status (info)

```bash
.venv/bin/python memsearch.py info
```

It shows the following in order (setup.sh also runs this at the end).

- Tool version and location
- Python version and executable
- Installed versions of numpy, onnxruntime, and sentencepiece (noted if they differ from the pins in `requirements.txt`)
- `model/`: the route and copy time recorded in `MODEL-LOCK.json`, and whether the files match the record. A warning if the onnxruntime version that built the optimized graph differs from the current one
- Index: creation time, file count → chunk count, number of lexicon entries, size, peak RSS at build time. Staleness notice (if any). If there is no index, a note saying so
- Current MemAvailable and build's minimum

### Trying the bundled sample (examples/memory)

`examples/memory/` is a small memory folder made of fictional content (a balcony vegetable garden, bicycle maintenance, coffee, a gathering called "豆の会" (Mame no Kai), and the person next door). In the kit's folder, run the following.

```bash
.venv/bin/python memsearch.py build --memory examples/memory
.venv/bin/python memsearch.py search "マメカイの次の集まりはいつ？" --full
```

If you have already built an index of your own memory folder, specify a different location such as `--index-dir index/sample` so it is not overwritten (pass the same `--index-dir` to search as well).

| File | What to look at |
|---|---|
| `2030-04-02.md`, `2030-04-16.md`, `2030-05-03.md` | Dated notes. Bullet lists (with indented child items), paragraphs, tables |
| `topics/lexicon.md` | Lexicon. Three entries (豆の会, ベラ菜, 先輩さん) and one explanatory section that is not treated as an entry |
| `topics/balcony-garden.md` | Correction mark (`「バジルの水やりは毎朝2回」を置き換え`) |
| `topics/bicycle.md`, `groups/mame-no-kai.md` | Tables |
| `topics/coffee.md` | Code block |
| `people/garden-neighbor.md` | A person file |
| `topics/archive/2029-old-plan.md` | Out of scope (under an `archive` folder, so not indexed) |

build's "1周目" (first pass) line shows `9 ファイル`, `辞書：3 項目`, and `項目と見なさなかった見出し 1 個`, i.e. 9 files, 3 lexicon entries, and 1 heading not treated as an entry (the one file under `topics/archive/` is not counted).

Example questions to try:

- `マメカイの次の集まりはいつ？` ("When is the next Mamekai gathering?"): "マメカイ" is an alias of the lexicon entry "豆の会", so the second line of the output becomes either "辞書合流：発動" (lexicon merge: fired) or "辞書合流：一致あり・合流 0 件" (lexicon merge: matched, 0 merged). Which one you get depends on whether the lexicon lines were already in the top 20 semantic-search results.
- `先輩さんから分けてもらった苗は何だった？` ("What were the seedlings Senpai-san gave me?"): "先輩さん" is a name in a lexicon heading, so it likewise matches the lexicon.
- `バジルの水やりは今どうしている？` ("How am I watering the basil now?"): if the old rule (the line "バジルの水やりは毎朝2回。" ("Water the basil twice every morning.") in `topics/balcony-garden.md`) makes it into the candidates, `⚠ superseded → 現行版 topics/balcony-garden.md:12-12：…` is attached below it.
- `ひまわり畑の大計画はどうなった？` ("What became of the grand sunflower-field plan?"): the only document containing these words is under `topics/archive/`, which is not in the index, so it does not appear among the candidates either.

## Memory folder layout

### Files in scope

```text
<記憶フォルダ>/
├── 2030-04-02.md          対象：直下の日付ノート
├── 2030-04-02-trip.md     対象：名前が YYYY-MM-DD で始まればよい
├── index.md               対象外：直下の、日付ノートでない .md
├── topics/
│   ├── lexicon.md         対象：辞書（ふつうの記録としても索引に入る）
│   ├── garden/basil.md    対象：下のフォルダも含む
│   └── archive/old.md     対象外：archive という名前のフォルダの下
├── people/                対象：下の .md すべて
├── groups/                対象：下の .md すべて
└── notes/                 対象外：topics・people・groups 以外のフォルダ
```

- Top level: files whose names start with `YYYY-MM-DD` and end with `.md` (whether the date is valid is not checked).
- `topics/`, `people/`, `groups/`: every `.md`, including those in subfolders.
- Excluded: anything with a folder named `side-chats` or `archive` somewhere along its path. Names are matched exactly, so `archives/` and `old-archive/` are not excluded.
- Only the lowercase `.md` extension is considered. Contents are read as UTF-8 (undecodable bytes are replaced and reading continues).
- Files that yield no chunks at all (empty files, for example) are not counted.

How chunks are cut (so that one fact becomes roughly one chunk):

- One unindented bullet item plus the indented lines below it (child items and continuation lines) form one chunk. Indent continuation lines (an unindented line is cut off as a separate paragraph).
- In a table, each row is one chunk (with the header row prepended; the separator row is skipped).
- In body text, each paragraph (a block separated by blank lines) is one chunk. A code block (the part enclosed in `` ``` ``) is one chunk as a whole.
- Headings are not made into chunks; instead, each chunk carries a "heading > subheading" path as its context.
- A bullet item whose text exceeds 1500 characters (3 or more lines) is split at child-item boundaries into pieces of roughly 1500 characters each. The parent's first line (up to 200 characters) is prepended to each piece, and a chunk consisting of just the parent's first line is also made.
- The text that gets embedded is the one line `passage: [<ファイル>] <見出しの道筋>` (file, heading path) plus the body. The file path and headings also affect how a chunk gets retrieved.
- Lines starting with `- claim:` or `- sources:` (indented or not) are left out of the embedded text and of the human-readable output (search and show). They still appear with `show --raw` and `--json`.

### The lexicon (topics/lexicon.md) and lexicon merge

Your own nicknames and abbreviations in the records are easy to miss with semantic search alone, so you can write them down as a lexicon in `topics/lexicon.md` in the memory folder. The lexicon is read at build time and put into the index, and search uses only the index contents (after editing the lexicon, run build again).

```markdown
## 豆の会（⇄ お茶の会）
- 意味：月に1回、近所の喫茶店で開く、コーヒー豆の飲み比べの集まり
- 別名：マメカイ、コーヒー部
- 取り違え：「お茶の会」は日本茶の集まりで、別のもの
- 正本：groups/mame-no-kai.md
```

Entry rules:

- An entry runs from a level-2 heading (`## `) up to just before the next heading of level 2 or higher.
- A heading whose range contains not a single labeled bullet item — one of `- 意味：` (meaning), `- 別名：` (aliases), `- 取り違え：` (commonly confused with), `- 正本：` (source of truth), or `- 選定：` (selection) — is not treated as an entry (so that explanatory sections and the like are not picked up).
- A label line may use any of `-`, `*`, `+`, `1.`, or `1)` as its marker, and may include emphasis such as `- **別名**：` or a parenthetical such as `- 別名（読み）：`. The separator may be either `：` or `:`.
- The names used for matching are taken from the heading and the aliases.
  - Heading: the part before the parenthesis (`（` or `(`), with everything from it onward removed. If it is separated by `／` or `⇄`, each part becomes a name. The contents of the parentheses do not become names (in the example, "お茶の会" is a different thing that is easily confused with it, not an alias).
  - Aliases: each piece of the `- 別名：` line's contents, split on `,`, `、`, `，`, `;`, `；`, `／`, or a half-width `/` with spaces on both sides. Surrounding whitespace, corner brackets, quotation marks, and emphasis markers are removed, and if there is a trailing parenthetical, the form without it is added as well. If the contents are empty, the indented child items that follow are read as aliases. "なし", "無し", "ない", "特になし" (Japanese for "none"), "-", "—", "none", "n/a" and the like are not treated as aliases.
- The 意味, 取り違え, 正本, and 選定 labels only serve as markers that make a heading count as an entry; the tool does not interpret their contents (they are information for the reader).

Matching (an entry matches if either of the following applies):

- The query contains the name. Before comparing, both are NFKC-normalized, letter case is ignored, and runs of whitespace are collapsed into one. If an end of the name is alphanumeric, it counts as a match only when the adjacent character on the query side is not alphanumeric ("AI" does not match inside "OpenAI"). Japanese parts match if they are contained anywhere, regardless of character boundaries.
- After the same normalization, the name is identical to one of the terms automatically extracted from the query (runs of 2 or more katakana or kanji characters, and runs of 2 or more alphanumeric characters; up to 6 terms).

Merging:

- From the lexicon chunks (each line such as `- 意味：`) within the range of the matched entries (all of them, if there are several), up to 5 that are not in the top 20 semantic-search results are taken, in descending order of e5 score.
- These are combined with the top (20 − number merged) semantic-search results and re-sorted by e5 score. Because the merged lines were outside the top 20, their scores are lower, and they always land at the bottom (ranks 16–20 if 5 are merged). What gets pushed out are the lower semantic-search lines; ranks 1–15 are never moved by the merge.
- What gets merged are the lexicon lines themselves (meaning, aliases, source of truth, and so on). As for the contents of the source of truth, the reader looks at the `- 正本：` line and opens it.
- The lexicon is also indexed as an ordinary record, so it can be retrieved by semantic search as well.
- If there is no lexicon, or not a single entry can be read, build prints a warning and search falls back to semantic search only.
- The counts (50, 20, 5) and the rules are fixed and cannot be changed with arguments.

### Correction marks (superseded)

If a file contains an item that corrects an older statement by quoting it, the older chunk gets a mark.

```markdown
- バジルの水やりは毎朝2回。
- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ、土の表面が乾いているときにする。
```

- How to write a correction item: quote part of the old statement with `「…」` or `『…』` (4–80 characters), and immediately follow it with `を` (the Japanese object particle) and one of `superseded`, `置き換え` (replace), `上書き` (overwrite), or `撤回` (retract) (spaces before and after `を` are allowed).
- A chunk gets marked if it is in the same file, comes before the correction item, and contains the quoted phrase verbatim (chunks already marked are excluded).
- In search, `⚠ superseded → 現行版 <ファイル>:<行範囲>：<現行版の抜粋>` (current version: file, line range, excerpt) is attached below the marked candidate's excerpt. In JSON, `superseded_by` holds `"<ファイル>:<開始行>"` (file:start line).
- The old chunk is neither deleted nor demoted (it appears at its semantic-search rank). The reader looks at the mark and judges which one is the current fact.
- Because the method is heuristic, some corrections are missed. Corrections across files, corrections not in quoted form, and quotations whose wording has been changed are not caught.

## Reading the output

### Detailed form (--full)

```text
質問：<質問文>
辞書合流：<下の3通りのどれか>
語（自動抽出）：<語、語…／なし>
※ 索引を作った後に更新された記録が <ファイル数> ファイルある（例：…）。新しい内容は build し直すまで検索に出ない

1. [<スコア>] <ファイル>:<開始行>-<終了行>（意味 <順位>）〔<見出しの道筋>〕
   <抜粋>
2. [<スコア>] <ファイル>:<開始行>-<終了行>（意味 <順位>）〔<見出しの道筋>〕
   <抜粋>
   ⚠ superseded → 現行版 <ファイル>:<開始行>-<終了行>：<現行版の抜粋>
…
20. [<スコア>] <ファイル>:<開始行>-<終了行>（意味 <順位>・辞書合流）〔<見出しの道筋>〕
   <抜粋>
-- 20件（意味検索 <件数>・辞書合流 <件数>）・抜粋 <字数>字・<秒>s・索引 <作成日時>（<チャンク数> チャンク）
```

Header lines:

- The `辞書合流：` (lexicon merge) line takes one of the following three forms.
  - `辞書合流：発動。一致 <項目数> 項目（<一致の内訳>）→ 上位20件に <合流件数> 件を合流（意味検索の <開始>〜20位を押し出した）` (fired: matched entries → lines merged into the top 20, pushing out the lowest semantic-search ranks)
  - `辞書合流：一致あり・合流 0 件（<一致の内訳>。該当する辞書チャンクは意味検索の上位20件にすでにある）` (matched, 0 merged: the relevant lexicon chunks are already in the semantic top 20)
  - `辞書合流：なし（辞書の見出し・別名に当たる語が質問文に無い）` (none: the query contains no word matching a lexicon heading or alias)

  The match breakdown takes the form `「<項目の見出し>」← <名前>（<見出し か 別名>、<理由>）` ("entry heading" ← name (heading or alias, reason)), where the reason is "質問文に含まれる" (contained in the query), "抽出語と一致" (matches an extracted term), or both (joined with `／`). Multiple names are joined with `・`, and multiple entries with `；`. Searching the bundled sample for `マメカイの次の集まりはいつ？` gives `「豆の会（⇄ お茶の会）」← マメカイ（別名、質問文に含まれる／抽出語と一致）`.
- `語（自動抽出）：` (terms, auto-extracted) shows the terms extracted from the query. They are used only for lexicon matching (not for keyword search).
- The `※` line appears only when in-scope files have been updated since the index was built (noting it if the lexicon is among them).

Candidate lines:

- `1.`–`20.`: the output rank, in descending order of e5 score (ties go to the lower chunk number).
- `[<スコア>]` (score): the inner product of the query embedding and the chunk embedding (both are normalized to length 1, so it corresponds to cosine similarity). Shown to 4 decimal places; higher means closer in meaning. There is no fixed reference value, and the tool does not use it for cutoffs either. Compare it among the candidates for the same query.
- `<ファイル>:<開始行>-<終了行>` (file:start line-end line): the path relative to the memory folder and the 1-based line range (inclusive at both ends). For a table row, that single line. For a long bullet item that was split, the line range of its child items, not including the parent line prepended to it.
- `（意味 <順位>）` (semantic rank): the rank when ordered by semantic search alone. Lines marked `・辞書合流` (lexicon merge) came in through the lexicon merge, and their semantic-search rank is 21 or lower.
- `〔<見出しの道筋>〕` (heading path): the headings above that chunk, joined with `>` (truncated with `…` beyond 40 characters).
- Excerpt: the chunk's text with whitespace and line breaks collapsed into single spaces, up to 200 characters (`…` if longer). Table rows appear with the header row prepended. For the surrounding context, open `<ファイル>:<行範囲>` and read it.
- `⚠ superseded → 現行版 …`: the correction mark. The location and excerpt (up to 100 characters) of the current version (the correcting item). If the current version cannot be found in the index, it shows `現行版 <ファイル>:<開始行>（索引に見当たらない）` (not found in the index).

The last line shows the count and its breakdown, the total number of excerpt characters (including current-version excerpts; a rough guide to how much the reader has to read), the elapsed time, and the index's creation time and chunk count.

### Machine-readable form (--json)

With `--json`, it outputs one line of JSON (with Japanese text left as is).

| Key | Contents |
|---|---|
| `query`, `terms` | The query and the automatically extracted terms |
| `top` | The candidates (up to 20). Each element has `rank`, `id` (the chunk number; may change after a rebuild), `path`, `start`, `end`, `heading` (not truncated), `score` (6 decimal places), `sem_rank`, `source` (`"意味"` for semantic or `"辞書合流"` for lexicon merge), `superseded_by` (`"<ファイル>:<開始行>"` or `null`), `excerpt` (up to 200 characters) |
| `sem_top50` | Chunk numbers of the top 50 semantic-search results |
| `dict` | Lexicon-merge breakdown: `fired` (whether there was a match), `merged_count`, `hits` (for each matched entry: `entry`, `heading`, `why` [`name`, `from`, `reasons`], `chunk_ids`), `merged`, `displaced` (the numbers pushed out), `in_sem_top` (lexicon chunks that were already in the top 20) |
| `index` | `built_at`, `chunks`, `files` (stored as a string), `lexicon_entries`, `path` (location of the SQLite file) |
| `stale` | Staleness notice: `count`, `lexicon` (whether the lexicon is included), `examples` (up to 3). `null` if it cannot be determined |
| `settings` | Merge settings (the 50/20/5 counts, the lexicon location, labels, etc.) |
| `tool_version` | Tool version |
| `timing` | Elapsed time (seconds): `open_tokenize`, `model_load`, `rank`, `total`. Also includes the route used, `variant` |
| `mem` | This process's memory (MB, from `/proc/self/status`): `VmHWM` (peak), `VmRSS`, `RssAnon`, `RssFile`, `RssShmem` |
| `modules` | External modules loaded (for checking dependencies) |

Unlike the human-readable form, the JSON does not include the current-version excerpt (only its location, in `superseded_by`).

## Keeping memory from bloating

However light the search is, **conversations get heavy when the files your agent reads every time grow.** The author ran into exactly this. Search was the first suspect, but measurement showed it was hardly being called during conversations. The weight came from `MEMORY.md`, which is read every time, and from accumulated conversation history.

Results in the author's environment (one person, one environment, two days; not guaranteed elsewhere):

| | Before | After |
|---|---|---|
| `MEMORY.md` | 82,314 bytes | 22,582 bytes |
| First input right after clearing history | 106,693 tokens | 92,420 tokens (−13%) |
| Moved entries found by paraphrase | ― | 3 of 3 |

The input shrank less than `MEMORY.md` did because most of the rest is system instructions and other parts the user cannot change.

### Writing rules

- **Replace, don't append.** An entry says only how things stand now and where the details are.
- **History goes to `topics/`.** Move the earlier state there first, with its date and a pointer to the current entry. Replace the entry only after confirming the save.
- **Set a limit.** The author uses 24,576 bytes per file (target 22,000) and 400 characters per entry. To add one entry, move one out.
- **Never shorten boundaries, promises, or secrets automatically.** Even if they are long, ask the owner first.
- **Keep the key points before moving anything to `archive/`.** Files under `archive/` are not indexed and never appear in search. Keep what you want to find in `topics/`.

```markdown
✕ Training: finished B on 4/2. Started C on 4/4. Finished A on 4/8. Next… (keeps growing)
◯ Training: next is A. History in topics/training.md (always one line)
```

### Turning this into agent rules (templates/AGENTS-snippet.en.md)

Installing the kit does not change how your agent behaves. To have it follow the writing rules above, add them to its instruction file, such as `AGENTS.md`. The [template](templates/AGENTS-snippet.en.md) has text to paste, along with steps for backing up and getting approval. Ask your agent:

> Read `templates/AGENTS-snippet.en.md`, follow the steps, and show me a proposal. Do not write anything until I approve.

### Checking and light reading (slim.py)

It uses only the standard library, so it works even before setup.sh. Its messages are in Japanese.

```bash
python3 slim.py check ~/MEMORY.md                        # report the size and any overlong entries
python3 slim.py view ~/memory/2030-04-02.md -o copy.md   # make a copy without the ID lines
```

- `check` only reports; it never edits. Given several files, it also prints the total. The exit code is 1 if any file is over the limit. Run it right after writing to `MEMORY.md`.
- `view` removes only the `- claim:` and `- sources:` lines added by automatic extraction, and leaves the original alone. One of the author's daily notes went from 105,488 to 80,303 bytes. Read the original when you need the source.
- If `view` stops with exit code 2 (unreadable file or empty result), read the original. Any scheduled job that relies on the copy must include this fallback.

### On the conversation side

- At a natural break, save what you need to continue, then clear the conversation history.
- In casual chat, use tools only when needed. Each tool call makes the model read the whole context again.
- For scheduled jobs, gather the material into one file with a script so the model is called fewer times.

## About the evaluation method

Improvements to this kit presuppose measurement with evaluation questions. Only the method is shared here (the author's questions themselves are not included, because they were created from private records. The author's memory data itself and operational logs are likewise not included).

- Build the questions in types such as "rule lookup," "paraphrase," and "proper names"
- Do not show the answers to the held-out questions to whoever implements the improvements
- Decide on adoption not only by accuracy but also by resource usage such as peak memory (something can pass and still be rejected if it is too heavy)
- Log questions that could not be recalled in real use and use them as seeds for the next set of questions (the kit itself keeps no record of searches)

## Exit codes and troubleshooting

### Exit codes

When `memsearch.py` stops for an anticipated reason, it prints one line, `停止（<段階>）：<理由と次の手>` (stopped (stage): reason and next step), to standard error and exits with one of the exit codes below. The same applies with `--json`: when it stops, nothing is printed to standard output (whoever reads the JSON should first check that the exit code is 0).

```text
停止（索引を開く）：索引が無い（<索引の置き場>/memsearch.sqlite）。先に `memsearch.py build` で作る
```

| Exit code | Meaning | Main cases |
|---|---|---|
| 0 | Success | info exits with 0 even if `model/` or the index is missing (judge readiness by the output, not the exit code) |
| 1 | Unexpected failure | After a traceback, `停止（<段階>）：<例外の型>: <内容>` (stage, exception type, message) is printed. This can also happen when onnxruntime cannot load the model (a `model/` copied from another machine, a different onnxruntime version, etc.) or when only some of the files in `model/` are missing |
| 2 | Not set up | `model/` is missing. The index is missing, unreadable, or not in this version's format (including one left by a rebuild that stopped partway). Dependency modules cannot be loaded (not running with `.venv/bin/python`, etc.). The query is empty |
| 2 | Argument error | A mistyped subcommand, a forgotten query for search, an unknown argument, a non-integer value for `--min-available-mb`, etc. Python's argparse prints the usage, starting with `usage:`, and a line containing `error:`, then stops |
| 3 | Memory folder problem (build) | The memory folder is missing. No chunks could be made. The index exceeded the limit (500MiB; the message says 524MB) (it stops without swapping, and the current index remains) |
| 4 | Insufficient free memory (build) | MemAvailable at start is below the minimum. It cannot be read from `/proc/meminfo` |
| 130 | Interrupted with Ctrl-C | Prints `中断した` (interrupted). For build, the work in progress is deleted and the current index stays as it is |

Exit code 2 has two meanings, so tell them apart by the form of the output. A `停止（…）：` line means not set up; follow the next step given on that line (run setup.sh, build the index, etc.). `usage:` and `error:` lines mean an argument error; check the arguments with `.venv/bin/python memsearch.py <サブコマンド> -h` (`-h` exits with 0). Enclose the query in quotes. If you forget and it is split at spaces, the later parts are treated as unknown arguments and you get an argument error.

setup.sh also stops with codes following the same idea. 2 is a failure of Python, venv, or pip, a failed model download or sha256 mismatch, or a failure copying into `model/`. 3 is a failure in building the derived artifacts (including a vocabulary mismatch). 4 is MemAvailable below the minimum. The reason appears on a `停止（setup）：`, `停止（prep_model）：`, or `停止（install_model）：` line, or on a `prep：<段> が失敗` (step failed) line. If you fix the cause and run it again, parts already prepared are skipped.

### Troubleshooting

First, run `info` (`.venv/bin/python memsearch.py info`). Even if `model/` or the index is missing, it does not stop, and shows the status in the following form.

```text
muse-kioku-kit <版>（<キットのフォルダ>）
Python <版>（<実行ファイル>）
  numpy: <版>
  onnxruntime: <版>
  sentencepiece: <版>
モデル：<置き場>（経路 A0、写した日時 <日時>、ファイルは記録どおり）
索引：<置き場>（作成 <日時>、<ファイル数> ファイル → <チャンク数> チャンク、辞書 <項目数> 項目、<MB>MB、作成時のピークRSS <MB>MB）
MemAvailable: <MB>MB（build の下限 800MB）
```

Typical cases, and how they look in info:

- **Dependencies cannot be loaded** (search and build stop with 2): in info, the `Python` line is not `.venv/bin/python`, or a dependency line says `入っていない（setup.sh を流す）` (not installed; run setup.sh). → Run with `.venv/bin/python`. If there is no `.venv/`, run `bash setup.sh`. If a dependency line shows `← requirements.txt の固定 … と違う` (differs from the pin in requirements.txt), run `bash setup.sh` to go back to the pinned version.
- **`model/` is missing** (build and search exit with 2 and `モデルのファイルが無い` (model files missing)): in info, the `モデル：` (model) line says `MODEL-LOCK.json が無い（setup.sh を流す）` (MODEL-LOCK.json missing; run setup.sh) or `記録と違う・無いファイル：…` (files that differ from the record or are missing: …). → `bash setup.sh` (if anything is lacking, it prepares the model again from the download). If it stops with an onnxruntime error (1), especially when info shows `注意：最適化済みグラフは onnxruntime <版> で作ったもの…` (Note: the optimized graph was built with onnxruntime version …), rebuild it for this machine with `MODEL_FORCE=1 bash setup.sh` (see "Rebuilding and cleanup").
- **The index is missing** (search exits with 2 and `索引が無い` (no index)): in info, the `索引：` (index) line also says `索引が無い（…）`. → Run build. If you passed `--index-dir` to build, pass the same to search and info (otherwise they look at the default `index/`). When it says the index cannot be read, its format does not match, or its vector shape does not match, rebuilding with build also fixes it. If `※ 索引を作った後に更新された記録が…` (records updated after the index was built…) appears below the index line, the index is stale (run build again).
- **The lexicon has no effect** (nothing stops, but the second line of `search --full` is always `辞書合流：なし` (lexicon merge: none)): if the index line in info says `辞書 0 項目` (lexicon: 0 entries), the lexicon is not being read. `注意：辞書（topics/lexicon.md）が見つからない…` and `注意：topics/lexicon.md から項目を1つも読めなかった…` in build's output signal the same thing. → The location must be exactly `topics/lexicon.md` in the memory folder (with exactly this upper/lower case). An entry needs a level-2 heading (`## `) and label lines such as `- 意味：` and `- 別名：` (see "The lexicon (topics/lexicon.md) and lexicon merge"). If the first-pass line's `項目と見なさなかった見出し` (headings not treated as entries) is higher than you expect, some headings lack label lines. The lexicon is read only at build time, so after fixing it, run build again. Note that even when the lexicon is read correctly, the result is `辞書合流：なし` if the query contains no name or alias (this is normal).
- **Not enough free memory** (build exits with 4 and `MemAvailable <MB>MB < 下限 <MB>MB…` (below the minimum); setup.sh also exits with 4): the last line of info is the current MemAvailable. → Run it again once other heavy processes have settled down. If you are in a hurry, the check can be skipped with build's `--force` or setup.sh's `FORCE=1`, and the minimum can be changed with build's `--min-available-mb <n>` or setup.sh's `MIN_AVAILABLE_MB=<n>` (the minimum shown in info is the default value). If info says `MemAvailable: 読めない` (cannot be read), build needs `--force`. search does not check, so searching keeps working as is.

## Model provenance and license

The embedding model is [intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small) (MIT License), distributed on Hugging Face. This repository does not include the model files (`model/` is covered by `.gitignore`). setup.sh downloads it from the distributor with `prep_model.py`, builds the derived artifacts, and places them in `model/`.

- Revision: pinned in `E5_REVISION` in `prep_model.py` (`614241f622f53c4eeff9890bdc4f31cfecc418b3`). This is the revision used for measurements during development, and it is the one downloaded unless you change it with `MODEL_REVISION`.
- Files downloaded (default revision; before downloading, the file list for that revision is checked via the Hugging Face API):
  - `tokenizer.json`: used only for calibration during derivation and for checking the vocabulary
  - `onnx/model_qint8_avx512_vnni.onnx`: the ONNX quantized to int8 by the distributor. The basis of the derived artifacts (`e5.ext.opt.onnx`, `e5.ext.opt.data`)
  - `sentencepiece.bpe.model`: used for tokenization when building the index and searching (placed in `model/` as downloaded)
- What gets placed in `model/`: `sentencepiece.bpe.model`, the derived artifacts (`e5.ext.opt.onnx`, `e5.ext.opt.data`, `tok_compat.json`, `MANIFEST.json`, `ADOPTED.json` under `lite/`), and the records (`SOURCE.json`, `SPM-SOURCE.json`, `MODEL-LOCK.json`). `tokenizer.json` and the original ONNX are not placed there; they are deleted along with the working folder (`model/prep-work/`).
- sha256 verification: for the default revision, the sha256 of each of the three downloaded files is checked against the known values written in `prep_model.py` (`KNOWN_SHA256`), and it stops if even one differs (setup.sh exits with 2). Files downloaded last time that match the known values are not downloaded again. If you change the revision, there are no known values, so no check is done, and the record notes "既知の値なし（照合していない）" (no known value; not verified). The derived artifacts are made locally (tailored to the CPU of the machine that made them and to the onnxruntime version), so there are no known values for them; instead, the sha256 values are confirmed to be identical before and after copying into `model/`, and each file's size and sha256 are recorded in `model/MODEL-LOCK.json`. setup.sh and info only check that the sizes match the record; to re-verify the sha256 values as well, run `.venv/bin/python install_model.py --check --verify --to model` in the kit's folder (exit code 0 if they match, 1 if not).
- When you change the revision: if that revision has no int8 ONNX, the fp32 `onnx/model.onnx` is downloaded and quantized to int8 locally (the fp32 file is deleted after quantization). If that revision has no `sentencepiece.bpe.model`, it is taken from [FacebookAI/xlm-roberta-base](https://huggingface.co/FacebookAI/xlm-roberta-base) (MIT License; the same XLM-R tokenizer as e5) (at the revision current when it is downloaded). For any revision, the derivation step checks that `sentencepiece.bpe.model` has the same vocabulary as `tokenizer.json`, and stops if it does not.
- Provenance record: the repository, revision, license, downloaded ONNX, and quantization type are kept in `e5` and `spm` in `model/MODEL-LOCK.json` (the records made at download time themselves are `model/SOURCE.json` and `model/SPM-SOURCE.json`). The license field holds the value the Hugging Face API returned at download time.
- License: the model, and the contents of `model/` made from it, are subject to the distributor's license (MIT License). This is separate from the license of the kit's code ("License" at the end). The dependency libraries (numpy, onnxruntime, sentencepiece, etc.) are not bundled either; setup.sh installs them from PyPI. Each is subject to its own license.

## Rebuilding and cleanup

Everything created inside the kit's folder is a derived artifact. Any of it can be deleted and recreated with the steps below. Nothing is written to the memory folder, so your records remain intact whether you rebuild or clean up.

| Location | Contents | If deleted |
|---|---|---|
| `index/` | The index (SQLite and `.npy`) | Recreate it with build (with the same `--memory` and so on as before) |
| `model/` | The model (downloaded files, derived artifacts, records) | `bash setup.sh` prepares it again from the download (uses the network and several hundred MB of memory) |
| `.venv/` | Runtime dependencies | Reinstall with `bash setup.sh` (if `model/` is complete, the model is used as is) |

- Rebuild the index: run build again. It builds everything every time and swaps the result in once complete, so there is no need to delete `index/` first. This fixes things when you have edited records or the lexicon, when a staleness notice appears, or when search stops because of the index format or the like (exit code 2).
- Rebuild the model: `MODEL_FORCE=1 bash setup.sh`. Without deleting `model/`, it starts over from the download and derivation (the working folder was deleted the last time it succeeded, so normally the download is redone too). Use it when you have copied the kit to another machine, changed the onnxruntime version, or when onnxruntime stops because it cannot load the model. After rebuilding, it is safest to rebuild the index with build too (so that the index vectors and the query embeddings come from the same `model/`).
- Reinstall dependencies: delete `.venv/` and run `bash setup.sh`.
- Things that may be left behind: `model/prep-work/` (setup.sh's working folder, containing the downloaded original model and the working venv) is normally deleted by setup.sh once preparation is complete. If setup.sh stopped partway and it remains, you may delete it (if you keep it, for the default revision, already-downloaded files are reused when you run it again). Files in `index/` with `.building` in their names are work in progress from a build that was forcibly terminated; the next build deletes them (you may also delete them by hand). `__pycache__/` is Python's cache and can be deleted.
- `index/` contains the text of your records (the chunk text) and the location of the memory folder. Do not hand it to others or put it in a repository (`index/`, `model/`, `.venv/`, and `__pycache__/` are covered by `.gitignore`).

To remove the kit entirely, just delete the kit's folder. setup.sh leaves no pip cache (`--no-cache-dir`), downloads the model only into `model/`, and creates no resident processes or scheduled jobs, so nothing is left outside the folder. However, if you gave build an `--index-dir` outside the kit, delete that location too.

## Changelog

**Added 2026-12-28 (tool version stays at 1.1.0)**

- Added a template of rules for `AGENTS.md` (`templates/`, in Japanese, English, and Chinese).

**1.1.0 (2026-12-28)**

- `search` now prints a short list, one line per candidate, by default. The 20 candidates and their order are the same as in 1.0.0. `show` prints only the texts you pick. Over 8 queries on the author's memory (107 files, 6,887 chunks), the amount read per search fell from about 3,100 to 1,070 tokens on average, or about 1,440 including two entries read with `show`. (This measures output size only, using a stand-in embedder; tokens were counted with o200k_base.)
- Removed `- claim:` and `- sources:` lines from human-readable output.
- Added `slim.py` and "Keeping memory from bloating."
- Changed the agent instructions to "do not search every turn, do not open whole files."
- Stated in the measurements that the two results use different depths (5 and 20).

Not yet verified: whether shortening excerpts from 200 to 60 characters makes readers miss the right candidate more often. If in doubt, use `--full` or raise `COMPACT_CHARS` in `memsearch.py`.

## License

MIT License (see `LICENSE`).

This is a snapshot, taken at one point in time, of a tool running in the author's environment. **No maintenance is promised.** It will be archived once it has served its purpose. Forking it and adapting it to your own environment is the intended way to use it.
