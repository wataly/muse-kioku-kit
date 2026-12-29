# Template: rules to add to AGENTS.md

[日本語](AGENTS-snippet.md) | **English** | [简体中文](AGENTS-snippet.zh-CN.md)

This kit is a tool. Installing it does not change how your agent behaves. To have the agent keep its memory light, add the rules below to its instruction file (such as `AGENTS.md`).

To start, the owner only needs to ask the agent: "Read `templates/AGENTS-snippet.en.md`, follow the steps, and show me a proposal."

## Steps (for the agent)

1. Back up the current `AGENTS.md` and `MEMORY.md`, and tell the owner where the copies are.
2. Compare the existing rules with this template. Merge any that overlap, and ask the owner which to keep when they conflict.
3. Replace `<kit folder>` and any file or folder names to match your environment.
4. Show the owner the proposed change. **Do not write anything until they approve.** Any rule can be left out.
5. If you later fail to recall something or cannot follow a rule, restore the backup.

## Core rules (paste from here)

```markdown
- Memory search: use muse-omoide-box (location: <kit folder>). Run `search` once, only when you need a past fact that is neither in the current conversation nor in your always-loaded notes, and read 1-3 entries with `show`. Do not open whole memory files or search the same topic again. If the answer is not among the candidates, say it is not on record.
- Writing MEMORY.md: do not append to an existing entry; replace it with how things stand now. First write the earlier state to `topics/` with its date and a pointer to the current entry, confirm the save, then replace. Limits: 400 characters per entry; 22,000 bytes as the target and 24,576 as the maximum for the file. Right after writing, run `python3 <kit folder>/slim.py check`; **as soon as the file passes the target**, move the least urgent entries to `topics/`. The maximum is a line never to cross. Add a new entry only if you can say in one line why every conversation needs it; otherwise write it to `topics/`.
- Three questions before adding a rule, a standing note, a scheduled job, or an integration: Will it be read every time? Does it have a limit? Is there a way for it to shrink?
- Never fix automatically: do not shorten or move boundaries, promises, or secrets, even if they are long. Tell the owner instead.
- Light conversation: when the owner is not asking for work, use tools only if needed to answer. Leave tidying and record-keeping for a break in the conversation or the next task. Write down at once anything you are asked to remember, plus boundaries, promises, and corrections.
```

Also consider putting this line at the top of `MEMORY.md`, because processes that write memory outside a conversation may not read `AGENTS.md`.

```markdown
To whoever writes here: do not append to existing entries. Replace them with the current state and put history in topics/. Do not change boundaries, promises, or secrets without asking the owner.
```

## Optional rules

```markdown
- Monthly review: move finished errands, expired items, and entries not updated for three months from MEMORY.md to `topics/`. Leave boundaries, promises, and secrets alone. Never delete originals. Files moved to `archive/` no longer appear in search, so leave their key points in `topics/` first. Report only how many entries moved and the current size.
- Making changes: before changing AGENTS.md or how memory works, take a backup and get the owner's approval. Try the same few questions before and after, and restore the backup if even one boundary is no longer respected.
- Long conversations: at a natural break, save what is needed to continue and suggest that the owner clear the conversation history.
```

The owner decides whether the review runs on a schedule.

## What changes and what doesn't

- These rules change how the agent searches and writes memory and how it uses tools. They do not change its personality, its way of speaking, or what it remembers.
- How much you save depends on your usage and environment. If `MEMORY.md` is already small, expect little difference.
- The product's own instructions may take priority over these rules. If the agent cannot follow one, it should tell the owner.
- The limits come from the author's environment. Adjust them to suit yours.
