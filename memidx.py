"""muse-omoide-box：コーパスの範囲・チャンク化・語の自動抽出。

chunk_file() の text 引数：索引作成が辞書の解析と同じ本文を使えるように渡す（省略時はファイルを読む）。
標準ライブラリだけを import する。
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- コーパス
# 記憶フォルダ直下の日付ノート（YYYY-MM-DD….md）と、下の3つのサブフォルダの .md だけを読む（ほかのサブフォルダは対象外）。

DATE_NOTE = re.compile(r"^\d{4}-\d{2}-\d{2}.*\.md$")
SUBDIRS = ("topics", "people", "groups")
# パスのどこかに次の名前のフォルダを含むものは弾く（非公開の区画・保管庫を誤って拾わないため）。
EXCLUDE_PARTS = ("side-chats", "archive")


def iter_corpus(root: Path):
    root = Path(root)
    for p in sorted(root.glob("*.md")):
        if DATE_NOTE.match(p.name):
            yield p
    for d in SUBDIRS:
        base = root / d
        if base.is_dir():
            for p in sorted(base.rglob("*.md")):
                if not any(part in EXCLUDE_PARTS for part in p.relative_to(root).parts):
                    yield p


# ---------------------------------------------------------------- チャンク化
# 方針：1事実≒1チャンク。
#  - 行頭（字下げなし）の箇条書き1項目＋その字下げ行（claim/quote/sources、子項目）＝1チャンク
#  - 表は1行＝1チャンク（見出し行を前置）
#  - 地の文は段落＝1チャンク、コードブロックは1塊
#  - 見出しはチャンクにせず、各チャンクの文脈（heading path）として持つ
#  - 切れ目は必ず行の境目なので、snake_case やハイフン名が途中で割れることはない
#  - 長すぎる箇条書き（子項目が多い topic の項目）は子項目の境目で分け、親の1行目を前置する

BULLET = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")
TABLE_SEP = re.compile(r"^\s*\|[\s:\-|]+\|\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
NOISE_LINE = re.compile(r"^\s*-\s*(claim|sources)\s*:")  # 埋め込みと、人が読む表示から除く
MAX_CHUNK_CHARS = 1500


def strip_noise(text: str) -> str:
    """自動の抽出が付ける claim・sources の行（識別番号や出所）を除く。ほかの行はそのまま。"""
    return "\n".join(l for l in text.split("\n") if not NOISE_LINE.match(l))


@dataclass
class Chunk:
    path: str
    start: int
    end: int
    heading: str
    kind: str
    lines: list = field(default_factory=list)
    superseded_by: str | None = None

    @property
    def body(self) -> str:
        return "\n".join(self.lines)

    def embed_text(self) -> str:
        return f"passage: [{self.path}] {self.heading}\n{strip_noise(self.body)}"


def _split_long_bullet(c: Chunk) -> list:
    if c.kind != "bullet" or len(c.body) <= MAX_CHUNK_CHARS or len(c.lines) < 3:
        return [c]
    parent = c.lines[0]
    prefix = parent if len(parent) <= 200 else parent[:200] + "…"
    groups, cur, cur_start, cur_len = [], [], None, 0
    for off, line in enumerate(c.lines[1:], start=1):
        is_child_bullet = bool(BULLET.match(line))
        if is_child_bullet and cur and cur_len + len(line) > MAX_CHUNK_CHARS:
            groups.append((cur_start, cur))
            cur, cur_start, cur_len = [], None, 0
        if cur_start is None:
            cur_start = c.start + off
        cur.append(line)
        cur_len += len(line) + 1
    if cur:
        groups.append((cur_start, cur))
    out = [Chunk(c.path, c.start, c.start, c.heading, "bullet", [parent])]
    for start, lines in groups:
        out.append(Chunk(c.path, start, start + len(lines) - 1, c.heading, "bullet-part", [prefix] + lines))
    # 前置した親の行は検索結果の位置表示に含めない（start/end は子の行範囲）
    return out


def chunk_file(path: Path, root: Path, text: str | None = None) -> list:
    rel = str(path.relative_to(root))
    if text is None:
        text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.split("\n")
    heads: dict = {}
    chunks: list = []
    cur: Chunk | None = None
    in_code = False
    table_header = None

    def heading_path():
        return " > ".join(heads[k] for k in sorted(heads))

    def flush():
        nonlocal cur
        if cur is not None and any(l.strip() for l in cur.lines):
            cur.end = cur.start + len(cur.lines) - 1
            chunks.extend(_split_long_bullet(cur))
        cur = None

    for i, raw in enumerate(lines, start=1):
        s = raw.rstrip("\r")
        if in_code:
            cur.lines.append(s)
            if s.strip().startswith("```"):
                in_code = False
                flush()
            continue
        if s.strip().startswith("```"):
            flush()
            cur = Chunk(rel, i, i, heading_path(), "code", [s])
            in_code = True
            continue
        m = HEADING.match(s)
        if m:
            flush()
            level = len(m.group(1))
            for k in [k for k in heads if k >= level]:
                del heads[k]
            heads[level] = m.group(2).strip()
            table_header = None
            continue
        if not s.strip():
            flush()
            table_header = None
            continue
        if s.lstrip().startswith("|"):
            flush()
            if TABLE_SEP.match(s):
                continue
            if table_header is None:
                table_header = s
                continue
            chunks.append(Chunk(rel, i, i, heading_path(), "table", [table_header, s]))
            continue
        table_header = None
        b = BULLET.match(s)
        if b:
            indent = len(b.group(1))
            if indent == 0 or cur is None or cur.kind != "bullet":
                flush()
                cur = Chunk(rel, i, i, heading_path(), "bullet", [])
            cur.lines.append(s)
            continue
        if s[:1] in (" ", "\t") and cur is not None:
            cur.lines.append(s)
            continue
        if cur is None or cur.kind != "para":
            flush()
            cur = Chunk(rel, i, i, heading_path(), "para", [])
        cur.lines.append(s)
    flush()  # 閉じていないコードブロックもここで1塊として出す
    _mark_superseded(chunks)
    return chunks


# superseded の印：同じファイルの中で「『…』を superseded」「「…」を置き換え」と引用している訂正項目があれば、
# その引用句を含む先行チャンクに印を付け、現行版（訂正項目）の位置を併記する。発見的な方法で、取りこぼしはある。
SUPERSEDE_QUOTE = re.compile(r"[「『]([^」』]{4,80})[」』]\s*を\s*(superseded|置き換え|上書き|撤回)")


def _mark_superseded(chunks: list) -> None:
    for idx, c in enumerate(chunks):
        for m in SUPERSEDE_QUOTE.finditer(c.body):
            phrase = m.group(1)
            for prev in chunks[:idx]:
                if prev.superseded_by is None and phrase in prev.body:
                    prev.superseded_by = f"{c.path}:{c.start}"


# ---------------------------------------------------------------- 語の自動抽出

TERM_RUN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-./@:]*[A-Za-z0-9]|[\u30A0-\u30FFー]{2,}|[\u4E00-\u9FFF々〆]{2,}")
STOP = {"どう", "だっけ", "って", "何", "いつ", "どこ"}


def auto_terms(q: str, cap: int = 6) -> list:
    """質問文だけから語を取る（人手の語抽出なし）。カタカナ・漢字・英数の連なりを2字以上で拾う。"""
    seen, out = set(), []
    for m in TERM_RUN.finditer(q):
        t = m.group(0)
        if t in STOP or t.lower() in seen:
            continue
        seen.add(t.lower())
        out.append(t)
    return out[:cap]


def connect(db: Path):
    return sqlite3.connect(str(db))
