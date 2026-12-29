# muse-omoide-box: a memory box for your Muse

[日本語](README.md) | **English** | [简体中文](README.zh-CN.md)

**A tool for keeping your Muse's memory light and recalling things by meaning when you need them.**

The more you use an agent, the heavier its memory gets, and a slight change of wording is enough for it to miss something from the past. This kit addresses both.

- **Recall**: searches a folder of Markdown notes by meaning rather than by exact words. You read only the entries you pick from a list, without opening whole files.
- **Stay light**: a tool that checks the size of `MEMORY.md`, which is read every time, and a template of writing rules.

It runs on the CPU alone, does not stay resident, and uses no paid APIs. It never modifies your original notes.

> This is an unofficial tool made by an individual. It is not affiliated with Meta.

The tool's messages are in Japanese. The search itself uses a multilingual model.

## Who it is for

| Your situation | Recommended |
|---|---|
| You use Muse heavily, and it is getting slow or missing older facts | Everything |
| You just started | Only the [writing rules](docs/en/slim-memory.md); search can wait until you have more notes |
| You use another AI agent | The ideas apply, but a different memory folder layout will need adjustments |

## Getting started

**Just ask your Muse.** Everything runs inside Muse, so there is nothing to set up on your computer. Send this as is:

> Get https://github.com/wataly/muse-omoide-box, read `docs/en/for-agents.md`, and install it. Then read `templates/AGENTS-snippet.en.md`, follow the steps, and show me a proposal. Do not write to AGENTS.md or MEMORY.md until I approve.

The second half matters. **Installing the kit does not change how your agent behaves.** It takes effect only once the rules are in `AGENTS.md`.

<details>
<summary>Install it yourself from the command line</summary>

It runs on Linux with Python 3. See the [reference](docs/en/reference.md#runtime-environment) for the requirements.

```bash
bash setup.sh                                          # setup (downloads the model the first time)
.venv/bin/python memsearch.py build --memory ~/memory  # build the index
.venv/bin/python memsearch.py search "your question"   # search
```

You can try it on the bundled [fictional sample](docs/en/reference.md#trying-the-bundled-sample-examplesmemory) before using your own notes.

</details>

## Usage

Your Muse runs these for you, so you do not need to remember them.

| To do this | Run |
|---|---|
| See 20 candidates as a short list | `.venv/bin/python memsearch.py search "your question"` |
| Read the entries you picked | `.venv/bin/python memsearch.py show 12 34` |
| Rebuild the index after adding notes | `.venv/bin/python memsearch.py build` |
| Check the status | `.venv/bin/python memsearch.py info` |
| Check the size of `MEMORY.md` | `python3 slim.py check ~/MEMORY.md` |
| Make a lighter copy of a dated note | `python3 slim.py view <note> -o <copy>` |

An example from the sample notes, shortened. The question asks how the basil is watered now. An outdated entry is marked `⚠旧` (old) with the number of the current one.

```text
$ .venv/bin/python memsearch.py search "バジルの水やりは今どうしている？"
#19 topics/balcony-garden〔世話の決まり〕- バジルの水やりは毎朝2回。 ⚠旧→#22
#22 topics/balcony-garden〔世話の決まり〕- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ…
…
$ .venv/bin/python memsearch.py show 22
#22 topics/balcony-garden.md:12-12〔ベランダ菜園（サンプル） > 世話の決まり〕
- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ、土の表面が乾いているときにする。…
```

The tool does not decide which entry is the answer; the reader does. The index is not updated automatically.

## How well it works

Measured by one author in one environment. **Results elsewhere are not guaranteed.**

| | Result |
|---|---|
| Paraphrased questions with the answer among the 20 candidates | 83% (20 of 24) |
| Held-out questions with the answer among the candidates | 6 of 10 |
| Amount read per search (1.0.0 → 1.1.0) | about 3,100 → 1,070 tokens |
| Search time and memory | about 1 second, 124MB |
| `MEMORY.md` after revising how it is written | 82KB → 23KB |
| Input right after clearing conversation history | 106,693 → 92,420 tokens (−13%) |

For how these were measured, the comparison with the built-in search, and what to watch for when reading the numbers, see [Measurements and evaluation method](docs/en/measurements.md).

## Documentation

| Document | Contents |
|---|---|
| [Instructions for the Muse installing this kit](docs/en/for-agents.md) | Steps for the agent to read |
| [Keeping memory from bloating](docs/en/slim-memory.md) | Writing rules and `slim.py` |
| [Template of rules for AGENTS.md](templates/AGENTS-snippet.en.md) | Text you can paste as is |
| [Reference](docs/en/reference.md) | Commands, lexicon, output, exit codes, troubleshooting, model provenance |
| [Measurements and evaluation method](docs/en/measurements.md) | Conditions behind the numbers |
| [Changelog](CHANGELOG.en.md) | Changes in each version and how to upgrade |

## Caution

`index/` contains the full text of your notes. Do not share it or commit it to a repository (it is listed in `.gitignore`).

## License and maintenance

MIT License (see `LICENSE`).

This is a snapshot, taken at one point in time, of a tool running in the author's environment. **No maintenance is promised.** It will be archived once it has served its purpose. Forking it and adapting it to your own environment is the intended way to use it.
