# Measurements and evaluation method

[日本語](../ja/measurements.md) | **English** | [简体中文](../zh-CN/measurements.md) ・ [Back to README](../../README.en.md)

## Measurements (author's environment)

Measured on the author's actual memory corpus (86 files / 5,669 chunks) with 40 self-made evaluation questions plus 10 held-out questions. Reproduction in other environments is not guaranteed.

| Metric | Platform's built-in memory search | muse-omoide-box (production setup) |
|---|---|---|
| Share of the 24 paraphrase questions whose answer was among the results shown | 8.3% (**top 5**) | 83% (20/24, **top 20**), 0 missed at selection |
| Correct answer present (held-out) | ― | 6/10 (4/10 in the prototype without lexicon merge) |
| Peak memory during search | (naive prototype implementation) 603MB | 124MB |
| Search time | ― | median about 1 s |
| Index size | ― | 8.0MB |

**These two percentages are not directly comparable.** One looks at 5 results and the other at 20, and more results make a hit more likely. A comparison at the same depth has not been done yet. The questions were also written by the author.

Note: "Platform's built-in memory search" is a measurement of the search tool that comes as standard in the author's environment. It is not the figure for a simple keyword search (keyword search, measured separately on the same paraphrase questions, scored 38%).

What worked and what didn't was also separated out by measurement. What worked: "candidate generation by semantic search alone" and "lexicon merge." What didn't: fusion with keyword search (RRF) and reranking; both did worse than semantic search alone, so neither was adopted.

## About the evaluation method

Improvements to this kit presuppose measurement with evaluation questions. Only the method is shared here (the author's questions themselves are not included, because they were created from private records. The author's memory data itself and operational logs are likewise not included).

- Build the questions in types such as "rule lookup," "paraphrase," and "proper names"
- Do not show the answers to the held-out questions to whoever implements the improvements
- Decide on adoption not only by accuracy but also by resource usage such as peak memory (something can pass and still be rejected if it is too heavy)
- Log questions that could not be recalled in real use and use them as seeds for the next set of questions (the kit itself keeps no record of searches)
