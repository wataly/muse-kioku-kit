# Keeping memory from bloating

[日本語](../ja/slim-memory.md) | **English** | [简体中文](../zh-CN/slim-memory.md) ・ [Back to README](../../README.en.md)

However light the search is, **conversations get heavy when the files your agent reads every time grow.** The author ran into exactly this. Search was the first suspect, but measurement showed it was hardly being called during conversations. The weight came from `MEMORY.md`, which is read every time, and from accumulated conversation history.

Results in the author's environment (one person, one environment, two days; not guaranteed elsewhere):

| | Before | After |
|---|---|---|
| `MEMORY.md` | 82,314 bytes | 22,582 bytes |
| First input right after clearing history | 106,693 tokens | 92,420 tokens (−13%) |
| Moved entries found by paraphrase | ― | 3 of 3 |

The input shrank less than `MEMORY.md` did because much of the rest lies outside that file, such as system instructions and lists the product inserts.

## Writing rules

- **Replace, don't append.** An entry says only how things stand now and where the details are.
- **History goes to `topics/`.** Move the earlier state there first, with its date and a pointer to the current entry. Replace the entry only after confirming the save.
- **Set a limit.** The author uses 24,576 bytes per file (target 22,000) and 400 characters per entry. To add one entry, move one out.
- **Act as soon as the target is passed.** At first the author had not decided what to do at that point, and by the morning after slimming down, the file was back just under the maximum. A maximum alone does not stop growth.
- **Keep only what every conversation needs.** If you cannot say why in one line, put it in `topics/`.
- **Never shorten boundaries, promises, or secrets automatically.** Even if they are long, ask the owner first.
- **Keep the key points before moving anything to `archive/`.** Files under `archive/` are not indexed and never appear in search. Keep what you want to find in `topics/`.

```markdown
✕ Training: finished B on 4/2. Started C on 4/4. Finished A on 4/8. Next… (keeps growing)
◯ Training: next is A. History in topics/training.md (always one line)
```

## Why it gets heavy

The weight is roughly **(what is read every time + conversation history) × the number of model calls**. Even for a single reply, everything is read again each time a tool is used.

| What grows | Read every time? |
|---|---|
| Standing files such as `MEMORY.md` and `AGENTS.md` | Yes. **You have to enforce the limit yourself** |
| Conversation history | Yes. You can clear it at a natural break |
| Dated notes and files in `topics/` and `people/` | Only when needed. Their growth does not add to every call |

So before adding a rule, a note, or an integration, ask three questions. **Will it be read every time? Does it have a limit? Is there a way for it to shrink?**

## Turning this into agent rules (templates/AGENTS-snippet.en.md)

Installing the kit does not change how your agent behaves. To have it follow the writing rules above, add them to its instruction file, such as `AGENTS.md`. The [template](../../templates/AGENTS-snippet.en.md) has text to paste, along with steps for backing up and getting approval. Ask your agent:

> Read `templates/AGENTS-snippet.en.md`, follow the steps, and show me a proposal. Do not write anything until I approve.

## Checking and light reading (slim.py)

It uses only the standard library, so it works even before setup.sh. Its messages are in Japanese.

```bash
python3 slim.py check ~/MEMORY.md                        # report the size and any overlong entries
python3 slim.py view ~/memory/2030-04-02.md -o copy.md   # make a copy without the ID lines
```

- `check` only reports; it never edits. Given several files, it also prints the total. The exit code is 1 if any file is over the limit. Run it right after writing to `MEMORY.md`.
- `view` removes only the `- claim:` and `- sources:` lines added by automatic extraction, and leaves the original alone. One of the author's daily notes went from 105,488 to 80,303 bytes. Read the original when you need the source.
- If `view` stops with exit code 2 (unreadable file or empty result), read the original. Any scheduled job that relies on the copy must include this fallback.

## On the conversation side

- At a natural break, save what you need to continue, then clear the conversation history.
- In casual chat, use tools only when needed. Each tool call makes the model read the whole context again.
- For scheduled jobs, gather the material into one file with a script so the model is called fewer times.
