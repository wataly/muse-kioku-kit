#!/usr/bin/env python3
"""muse-omoide-box：Markdown の記憶フォルダ（既定 ~/memory）を意味検索で引き、読み手（人やエージェント）が読んで選ぶ上位20件の候補を出す。

  .venv/bin/python memsearch.py build  [--memory ~/memory] [--force] [--min-available-mb 800]
  .venv/bin/python memsearch.py search "質問文" [--full | --json]
  .venv/bin/python memsearch.py show <番号> [<番号> …] [--max-chars 2000] [--raw]
  .venv/bin/python memsearch.py info

構成：
  - 索引：軽い経路（sentencepiece＋外部データ形式の e5-small int8〔経路 A0〕、基準の経路と同じバッチ構成、fp16 のベクトル）。
    「基準の経路」「軽い経路」は lite.py の先頭を参照
  - 候補生成：意味検索だけ（上位50件）→ 辞書の合流（H2）→ 上位20件を出す。最後に読み手が読んで選ぶ
  - キーワード検索との融合（RRF）や再ランクは入れない
H2（辞書の合流）の規則は下の H2_RULES。計測の前に固定した。値を後から動かさない。

範囲：記憶フォルダ直下の日付ノート（YYYY-MM-DD….md）と、topics/・people/・groups/ の下の .md（パスに side-chats・archive を含むものは除く）。
常駐しない（1回の検索で終わる）。cron・外部送信なし。依存は numpy・onnxruntime・sentencepiece（版は requirements.txt で固定）。
索引（index/）は派生物で、いつ消しても build で作り直せる。終了コード：0 成功、1 想定外の失敗（traceback つき）、
2 準備の不足（依存・モデル・索引が無い等）、3 コーパスの問題（チャンクが作れない・索引が上限超え）、4 MemAvailable が下限未満。
"""
from __future__ import annotations

import argparse
import datetime as dt
import gc
import importlib.metadata as md
import json
import os
import re
import resource
import sqlite3
import sys
import time
import traceback
import unicodedata
from array import array
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lite  # noqa: E402  標準ライブラリだけを読む（numpy・onnxruntime・sentencepiece は使う直前に読む）
import memidx  # noqa: E402  標準ライブラリだけを読む

TOOL_VERSION = "1.1.1（2027-01-04）"
INDEX_FORMAT = "memsearch-1"
DEFAULT_MODEL = HERE / "model"
DEFAULT_INDEX = HERE / "index"
INDEX_NAME = "memsearch.sqlite"
VEC_NAME = "memsearch.vec.f16.npy"
LIMIT_BYTES = 500 * 1024 * 1024      # 索引（sqlite＋npy）の上限（超えたら作らずに止める）
MIN_AVAILABLE_MB = 800               # build の開始時の MemAvailable の下限
REC_BUILD_PEAK_MB = 258              # 案内の文言だけに使う：索引作成のピークの目安

EXIT_SETUP, EXIT_CORPUS, EXIT_MEMORY = 2, 3, 4

# ---------------------------------------------------------------- 候補生成と H2 の値（計測の前に固定）
SEM_POOL = 50            # 意味検索から取る件数
TOP = 20                 # 出す件数（読み手が読む）
MERGE_MAX = 5            # 上位 TOP 件のうち、辞書の合流で入れてよい件数の上限
EXCERPT_CHARS = 200      # 候補1件の抜粋の字数
CURRENT_EXCERPT_CHARS = 100  # superseded の現行版の抜粋の字数
HEADING_CHARS = 40       # 見出しの表示の字数
COMPACT_CHARS = 60       # 短い表示（search の既定）の抜粋の字数
COMPACT_HEADING_CHARS = 16  # 短い表示の見出し（いちばん下の見出しだけ）の字数
SHOW_MAX_CHARS = 2000    # show が1回に出す本文の合計の字数（既定）
LEXICON_REL = "topics/lexicon.md"
LEX_ENTRY_LEVEL = 2
LEX_LABELS = ("意味", "別名", "取り違え", "正本", "選定")
LEX_ALIAS_LABEL = "別名"
NO_ALIAS = {"なし", "無し", "ない", "特になし", "—", "―", "-", "ー", "none", "n/a"}
H2_SETTINGS = {"sem_pool": SEM_POOL, "top": TOP, "merge_max": MERGE_MAX, "lexicon": LEXICON_REL,
               "entry_level": LEX_ENTRY_LEVEL, "entry_labels": list(LEX_LABELS), "alias_label": LEX_ALIAS_LABEL,
               "auto_terms": "memidx.auto_terms（最大6語）", "normalize": "NFKC＋casefold＋空白の連続を1つに"}
H2_RULES = """\
1. 辞書は記憶フォルダの topics/lexicon.md（索引の中では path が topics/lexicon.md のチャンク）。索引作成のときに読み、項目（見出し・名前・
   行範囲・チャンク）を索引の lexicon 表に入れる。検索は索引の中身だけを使う（索引と辞書の食い違いが起きない。辞書を直したら build し直す）。
2. 項目＝レベル2の見出し（「## 」）から、次のレベル2以上の見出しの手前まで。範囲の中にラベルつきの箇条書き（「- 意味：」「- 別名：」
   「- 取り違え：」「- 正本：」「- 選定：」のどれか）が1つも無い見出しは、項目と見なさない（説明の節などを拾わないため）。
3. 項目の名前：
   - 見出し：末尾の括弧書き（「（⇄ …）」「（旧 …）」のような注記）を除いた部分。「／」「⇄」で区切られていれば、それぞれを名前にする。
     括弧の中身は名前にしない（「⇄ …」は対比の語で、別名ではないため）。
   - 別名：「- 別名：」の行の中身を「,」「、」「，」「;」「；」「／」「 / 」で区切ったもの。前後の空白・かぎ括弧・引用符・強調記号を除き、
     末尾に括弧書きがあれば、それを除いた形も名前に足す。中身が空なら、続く字下げの子項目を別名として読む。「なし」等は別名にしない。
4. 照合（次のどちらかで一致。理由は両方とも記録する）：
   - 質問文に含まれる：比べる前に両方を NFKC で正規化し、英字は大文字小文字を区別せず（casefold）、空白の連続を1つにまとめる。
     名前の先頭（末尾）が英数字なら、質問文の直前（直後）の字が英数字でないときだけ一致とする（「AI」が「OpenAI」の中で当たらないように）。
     日本語の部分は字の境目を問わず、含まれれば一致。
   - 抽出語と一致：質問文から自動抽出した語（memidx.auto_terms、最大6語）のどれかと、同じ正規化のあとで同じ。
5. 一致した項目の辞書チャンク（その見出しの範囲にある lexicon.md のチャンク全部）を候補に合流させる。合流分＝そのうち意味検索の
   上位20件に入っていないもの。e5 のスコア（質問の埋め込みとの内積）の高い順に最大5件を取り、意味検索の上位（20−合流件数）件と合わせて
   e5 のスコア順に並べ直す。合流分は意味検索の上位20件よりスコアが低いので、並べ直すと必ず下位（5件なら16〜20位）に入り、
   押し出されるのは意味検索の下位の件。上位15位までは合流で動かない（意味検索の枠を食い潰さない）。
6. 印：search の出力の頭に「辞書合流：発動／一致あり・合流0件／なし」と、一致した見出し・名前・理由・合流件数を出し、合流で入った行に
   「辞書合流」と付ける。--json にも同じ値が出る。"""

BATCH_CONFIGS = {  # 索引作成のバッチの組み方（model/lite/ADOPTED.json の build_batches で選ぶ）
    "stage4": {"token_budget": lite.TOKEN_BUDGET, "max_batch": lite.MAX_BATCH,
               "note": "基準の経路と同じバッチ（長さ順、≤64件、件数×T² ≤ 2×512×512）"},
    "small": {"token_budget": 512 * 256, "max_batch": 16,
              "note": "小さいバッチ（長さ順、≤16件、件数×T² ≤ 512×256）。埋め込みは基準の経路と同じにならない"},
}
DEFAULT_BATCHES = "stage4"
M_MMAP_THRESHOLD = -3          # glibc の mallopt の番号（malloc.h）
MMAP_THRESHOLD_BYTES = 1 << 20

SCHEMA = """
CREATE TABLE chunks(id INTEGER PRIMARY KEY, path TEXT, start INTEGER, "end" INTEGER,
                    heading TEXT, kind TEXT, body TEXT, superseded_by TEXT);
CREATE TABLE lexicon(entry INTEGER PRIMARY KEY, heading TEXT, line INTEGER, "end" INTEGER, names TEXT, chunk_ids TEXT);
CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
"""


# ---------------------------------------------------------------- 失敗の伝え方

class Stop(Exception):
    """想定内の停止（理由を1行で出して、決まった終了コードで終わる）。"""

    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


_STAGE = ["開始"]


def stage(name: str):
    _STAGE[0] = name


def current_stage() -> str:
    return _STAGE[0]


# ---------------------------------------------------------------- 小道具

def mem_available_mb():
    try:
        with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024.0
    except (OSError, ValueError, IndexError):
        return None
    return None


def _libc():
    try:
        import ctypes

        libc = ctypes.CDLL("libc.so.6")
        libc.malloc_trim.argtypes = [ctypes.c_size_t]
        libc.malloc_trim.restype = ctypes.c_int
        libc.mallopt.argtypes = [ctypes.c_int, ctypes.c_int]
        libc.mallopt.restype = ctypes.c_int
        return libc
    except (OSError, AttributeError):
        return None


def malloc_trim(libc=None):
    libc = libc or _libc()
    if libc is not None:
        libc.malloc_trim(0)


def glibc_tune():
    """索引作成用：glibc の malloc で 1MB 以上の確保を mmap に固定する。戻り値：(libc か None, 記録)。"""
    libc = _libc()
    if libc is None:
        return None, {"glibc": False}
    return libc, {"glibc": True, "mmap_threshold_bytes": MMAP_THRESHOLD_BYTES,
                  "mallopt_ok": bool(libc.mallopt(M_MMAP_THRESHOLD, MMAP_THRESHOLD_BYTES))}


def excerpt(body: str, n: int = EXCERPT_CHARS) -> str:
    s = " ".join((body or "").split())
    return s if len(s) <= n else s[:n] + "…"


def short_heading(h: str) -> str:
    h = h or ""
    return h if len(h) <= HEADING_CHARS else h[:HEADING_CHARS] + "…"


def check_model(model_dir: Path):
    need = [model_dir / lite.SPM_FILE, model_dir / lite.LITE_DIR / "tok_compat.json",
            model_dir / lite.LITE_DIR / "MANIFEST.json", model_dir / lite.LITE_DIR / "ADOPTED.json"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        raise Stop(EXIT_SETUP, "モデルのファイルが無い：" + "、".join(missing) + "。muse-omoide-box の setup.sh を流す")


def adopted_batches(model_dir: Path) -> str:
    p = Path(model_dir) / lite.LITE_DIR / "ADOPTED.json"
    try:
        v = json.loads(p.read_text(encoding="utf-8")).get("build_batches")
    except (OSError, ValueError):
        v = None
    return v if v in BATCH_CONFIGS else DEFAULT_BATCHES


# ---------------------------------------------------------------- H2：辞書の読み取りと照合（規則は H2_RULES）

_LEX_LABEL_LINE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+[*_]*\s*(" + "|".join(LEX_LABELS)
                             + r")\s*(?:[（(][^）)]*[）)])?\s*[*_]*\s*[:：]\s*[*_]*\s*(.*?)\s*$")
_LEX_CHILD = re.compile(r"^\s+(?:[-*+]|\d+[.)])\s+(.*?)\s*$")
_ALIAS_SPLIT = re.compile(r"[,、，;；／]|\s/\s")
_HEAD_SPLIT = re.compile(r"[／⇄]")
_PAREN = re.compile(r"[（(]")
_TRAILING_HASHES = re.compile(r"\s+#+\s*$")
_STRIP_CHARS = " \t\u3000「」『』“”‘’\"'`*_"


def norm(s: str) -> str:
    """照合の前の正規化：NFKC、casefold、空白の連続を1つに。"""
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


def _clean(s: str) -> str:
    return s.replace("**", "").replace("`", "").strip(_STRIP_CHARS)


def _core(s: str) -> str:
    """末尾の括弧書きを除いた部分（括弧が先頭にあるときは、そのまま）。"""
    m = _PAREN.search(s)
    if m and m.start() > 0:
        c = _clean(s[: m.start()])
        if c:
            return c
    return _clean(s)


def heading_names(h: str) -> list:
    return [p for p in (_clean(x) for x in _HEAD_SPLIT.split(_core(h))) if p]


def alias_names(content: str) -> list:
    out = []
    for a in _ALIAS_SPLIT.split(content):
        a = _clean(a)
        if not a or norm(a) in NO_ALIAS:
            continue
        out.append(a)
        c = _core(a)
        if c and c != a:
            out.append(c)
    return out


def parse_lexicon(lines: list):
    """lines：lexicon.md の行（lines[0] が1行目）。戻り値：(項目のリスト, 項目と見なさなかった見出しのリスト)。
    項目：{"heading", "line"（見出しの行番号、1始まり）, "end"（項目の最後の行）, "names": [{"name", "norm", "from"}], "chunk_ids": []}"""
    heads, in_code = [], False
    for i, raw in enumerate(lines, start=1):
        s = raw.rstrip("\r")
        if s.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = memidx.HEADING.match(s)
        if m:
            heads.append((i, len(m.group(1)), _TRAILING_HASHES.sub("", m.group(2).strip())))
    entries, skipped = [], []
    for k, (ln, level, text) in enumerate(heads):
        if level != LEX_ENTRY_LEVEL:
            continue
        end = len(lines)
        for ln2, level2, _ in heads[k + 1:]:
            if level2 <= LEX_ENTRY_LEVEL:
                end = ln2 - 1
                break
        body = [x.rstrip("\r") for x in lines[ln:end]]  # 見出しの次の行（行番号 ln+1）〜 end
        labels, aliases = 0, []
        for j, s in enumerate(body):
            m = _LEX_LABEL_LINE.match(s)
            if not m:
                continue
            labels += 1
            if m.group(1) != LEX_ALIAS_LABEL:
                continue
            content = m.group(2)
            if content:
                aliases += alias_names(content)
                continue
            for s2 in body[j + 1:]:  # 「- 別名：」の中身が空なら、続く字下げの子項目を読む
                cm = _LEX_CHILD.match(s2)
                if not cm:
                    break
                aliases += alias_names(cm.group(1))
        if not labels:
            skipped.append(text)
            continue
        names, seen = [], set()
        for src, lst in (("見出し", heading_names(text)), ("別名", aliases)):
            for nm in lst:
                n = norm(nm)
                if n and n not in seen:
                    seen.add(n)
                    names.append({"name": nm, "norm": n, "from": src})
        entries.append({"heading": text, "line": ln, "end": end, "names": names, "chunk_ids": []})
    return entries, skipped


def assign_lexicon_chunks(entries: list, chunk_starts: list):
    """chunk_starts：[(チャンク id, 開始行)]（lexicon.md のチャンク）。項目の範囲（見出しの次の行〜end）に入るチャンクを項目に付ける。"""
    for cid, start in chunk_starts:
        for e in entries:
            if e["line"] < start <= e["end"]:
                e["chunk_ids"].append(cid)
                break


def _ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def contains_name(nq: str, name: str) -> bool:
    """正規化した質問文 nq に、正規化した名前 name が含まれるか（英数字の端だけ語の境目を見る）。"""
    if not name:
        return False
    head, tail = _ascii_alnum(name[0]), _ascii_alnum(name[-1])
    i = nq.find(name)
    while i >= 0:
        j = i + len(name)
        if not (head and i > 0 and _ascii_alnum(nq[i - 1])) and not (tail and j < len(nq) and _ascii_alnum(nq[j])):
            return True
        i = nq.find(name, i + 1)
    return False


def match_lexicon(q: str, entries: list, terms: list) -> list:
    nq = norm(q)
    nterms = {norm(t) for t in terms}
    hits = []
    for e in entries:
        why = []
        for nm in e["names"]:
            reasons = []
            if contains_name(nq, nm["norm"]):
                reasons.append("質問文に含まれる")
            if nm["norm"] in nterms:
                reasons.append("抽出語と一致")
            if reasons:
                why.append({"name": nm["name"], "from": nm["from"], "reasons": reasons})
        if why:
            hits.append({"entry": e["entry"], "heading": e["heading"], "why": why, "chunk_ids": list(e["chunk_ids"])})
    return hits


# ---------------------------------------------------------------- 索引（読む側）

class Index:
    def __init__(self, index_dir):
        self.dir = Path(index_dir).expanduser().resolve()
        self.db = self.dir / INDEX_NAME
        if not self.db.exists():
            raise Stop(EXIT_SETUP, f"索引が無い（{self.db}）。先に `memsearch.py build` で作る")
        try:
            self.con = sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)
            self.meta = dict(self.con.execute("SELECT k, v FROM meta"))
        except sqlite3.Error as e:
            raise Stop(EXIT_SETUP, f"索引を読めない（{type(e).__name__}: {e}）。`memsearch.py build` で作り直す")
        if self.meta.get("index_format") != INDEX_FORMAT:
            raise Stop(EXIT_SETUP, f"索引の形式 {self.meta.get('index_format')!r} がこの版（{INDEX_FORMAT}）と合わない。"
                                   "`memsearch.py build` で作り直す")
        self.n = int(self.meta["chunks"])
        self.vec_path = self.dir / self.meta["vec_file"]
        self.lexicon = []
        for entry, heading, line, end, names, cids in self.con.execute(
                'SELECT entry, heading, line, "end", names, chunk_ids FROM lexicon ORDER BY entry'):
            self.lexicon.append({"entry": entry, "heading": heading, "line": line, "end": end,
                                 "names": json.loads(names), "chunk_ids": json.loads(cids)})

    def vectors(self):
        import numpy as np

        if not self.vec_path.exists():
            raise Stop(EXIT_SETUP, f"ベクトルのファイルが無い（{self.vec_path}）。`memsearch.py build` で作り直す")
        M = np.load(str(self.vec_path), mmap_mode="r")
        if M.ndim != 2 or M.shape[0] != self.n or M.shape[1] != lite.DIM:
            raise Stop(EXIT_SETUP, f"ベクトルの形 {M.shape} が索引（{self.n} チャンク）と合わない。作り直しの途中だった可能性がある。"
                                   "`memsearch.py build` で作り直す")
        return M

    def rows(self, ids) -> dict:
        ids = list(dict.fromkeys(int(c) for c in ids))
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        return {r[0]: r[1:] for r in self.con.execute(
            f'SELECT id, path, start, "end", heading, body, superseded_by FROM chunks WHERE id IN ({marks})', ids)}

    def current_version(self, sup: str):
        """superseded_by（"path:start"）が指すチャンク (id, path, start, end, heading, body)。見つからなければ None。"""
        path, _, start = (sup or "").rpartition(":")
        try:
            start = int(start)
        except ValueError:
            return None
        return self.con.execute('SELECT id, path, start, "end", heading, body FROM chunks WHERE path = ? AND start = ? '
                                'ORDER BY id LIMIT 1', (path, start)).fetchone()

    def all_chunks(self) -> dict:
        """{id: (path, start, end, body)}（索引の全チャンク。外から評価するスクリプト向け。CLI では使わない）。"""
        return {r[0]: (r[1], r[2], r[3], r[4]) for r in self.con.execute('SELECT id, path, start, "end", body FROM chunks')}

    def stale(self):
        """索引を作るときに記録を読み始めた時刻より後に更新された対象ファイル。読めなければ None。"""
        root = Path(self.meta.get("memory_root", ""))
        try:
            since = float(self.meta.get("corpus_read_epoch") or 0)
        except ValueError:
            since = 0.0
        if not since or not root.is_dir():
            return None
        newer = []
        for p in memidx.iter_corpus(root):
            try:
                if p.stat().st_mtime > since:
                    newer.append(p.relative_to(root).as_posix())
            except OSError:
                continue
        return {"count": len(newer), "lexicon": LEXICON_REL in newer, "examples": newer[:3]}


def stale_text(st) -> str:
    if not st or not st["count"]:
        return ""
    lex = "。辞書（topics/lexicon.md）も含む" if st["lexicon"] else ""
    return (f"※ 索引を作った後に更新された記録が {st['count']} ファイルある（例：{'、'.join(st['examples'])}{lex}）。"
            "新しい内容は build し直すまで検索に出ない")


# ---------------------------------------------------------------- 検索（意味検索の上位50件 → H2 → 上位20件）

def tokenize_queries(model_dir: Path, queries: list) -> list:
    """質問文を "query: " つきで番号列にする。sentencepiece は使い終わったら捨てて OS に返す（ORT のセッションと同時に抱えない）。"""
    tok = lite.SpmTokenizer(model_dir)
    ids = [tok.encode("query: " + q) for q in queries]
    del tok
    gc.collect()
    malloc_trim()
    return ids


def similarities(M, qv, block: int = 4096):
    """全チャンクとの内積（fp16 をブロックごとに float32 にして掛ける）。行 k はチャンク id k+1。"""
    import numpy as np

    n = int(M.shape[0])
    q = np.asarray(qv, dtype=np.float32)
    sims = np.empty(n, dtype=np.float32)
    for s in range(0, n, block):
        e = min(n, s + block)
        sims[s:e] = np.asarray(M[s:e], dtype=np.float32) @ q
    return sims


def rank_query(index: Index, M, qv, q: str) -> dict:
    """1問分の候補。sem_top が「意味検索だけ」の上位20件、top が search の出力（意味検索＋辞書合流）。"""
    import numpy as np

    sims = similarities(M, qv)
    order = np.argsort(-sims, kind="stable")          # 同点はチャンク id の小さい順
    rank_of = np.empty(len(order), dtype=np.int64)
    rank_of[order] = np.arange(1, len(order) + 1)
    sem = [int(k) + 1 for k in order[:SEM_POOL]]
    sem_top = sem[:TOP]
    terms = memidx.auto_terms(q)
    hits = match_lexicon(q, index.lexicon, terms)
    top_set = set(sem_top)
    dict_ids = sorted({c for h in hits for c in h["chunk_ids"] if 1 <= c <= index.n})
    cands = sorted((c for c in dict_ids if c not in top_set), key=lambda c: (-float(sims[c - 1]), c))
    merged = cands[:MERGE_MAX]
    keep = sem_top[: max(0, TOP - len(merged))]
    displaced = sem_top[len(keep):]
    final = sorted(keep + merged, key=lambda c: (-float(sims[c - 1]), c))
    ids = set(sem) | set(dict_ids) | set(final)
    return {"q": q, "terms": terms, "sem": sem, "sem_top": sem_top, "top": final, "merged": merged, "displaced": displaced,
            "dict": {"fired": bool(hits), "hits": hits, "chunks": dict_ids, "in_sem_top": [c for c in dict_ids if c in top_set],
                     "merged": merged, "displaced": displaced},
            "score": {c: float(sims[c - 1]) for c in ids},
            "sem_rank": {c: int(rank_of[c - 1]) for c in ids},
            "_sims": sims, "_rank_of": rank_of}


def search_queries(queries: list, model_dir=None, index_dir=None, variant=None, timing: dict | None = None):
    """質問文のリストを、CLI の search と同じ手順で引く（まとめて引くスクリプトも、この関数を使えば search と同じ結果になる）。戻り値：(Index, 結果のリスト)。
    埋め込みは1問ずつ（バッチ1）作る。int8 の動的量子化はバッチの中身で値が変わるので、まとめて埋め込まない。"""
    model_dir = Path(model_dir or DEFAULT_MODEL).expanduser().resolve()
    t0 = time.time()
    stage("索引を開く")
    index = Index(index_dir or DEFAULT_INDEX)
    check_model(model_dir)
    stage("質問文のトークン化（sentencepiece）")
    ids = tokenize_queries(model_dir, queries)
    t1 = time.time()
    stage("埋め込みの準備（numpy・onnxruntime の読み込み、ORT のセッション）")
    emb = lite.Embedder(model_dir, variant or index.meta.get("variant"))
    M = index.vectors()
    t2 = time.time()
    stage("意味検索と辞書の合流")
    results = [rank_query(index, M, emb.encode_ids([x])[0], q) for q, x in zip(queries, ids)]
    t3 = time.time()
    if timing is not None:
        timing.update(open_tokenize=round(t1 - t0, 3), model_load=round(t2 - t1, 3), rank=round(t3 - t2, 3),
                      variant=emb.variant)
    return index, results


# ---------------------------------------------------------------- 表示（候補リストの形式）

def dict_status(r: dict) -> str:
    d = r["dict"]
    if not d["fired"]:
        return "辞書合流：なし（辞書の見出し・別名に当たる語が質問文に無い）"
    hs = "；".join(f"「{h['heading']}」← " + "・".join(f"{w['name']}（{w['from']}、{'／'.join(w['reasons'])}）" for w in h["why"])
                  for h in d["hits"])
    m, disp, n_sem = len(d["merged"]), d["displaced"], len(r["sem_top"])
    if m:
        pushed = f"意味検索の {n_sem - len(disp) + 1}〜{n_sem}位を押し出した" if disp else "押し出した件は無い"
        return f"辞書合流：発動。一致 {len(d['hits'])} 項目（{hs}）→ 上位{TOP}件に {m} 件を合流（{pushed}）"
    why = (f"該当する辞書チャンクは意味検索の上位{TOP}件にすでにある" if d["chunks"]
           else "該当する辞書チャンクが索引に無い")
    return f"辞書合流：一致あり・合流 0 件（{hs}。{why}）"


def render_candidates(index: Index, r: dict, rows: dict | None = None):
    """候補リストの行と、抜粋の字数の合計。各行は「順位. [e5 のスコア] ファイル:行範囲（意味検索の順位・辞書合流の印）〔見出し〕」、
    次の行が抜粋（200字まで）。superseded の印があれば現行版の位置と抜粋（100字まで）を併記する。"""
    rows = rows if rows is not None else index.rows(r["top"])
    merged = set(r["merged"])
    lines, chars = [], 0
    for n, c in enumerate(r["top"], 1):
        path, s, e, head, body, sup = rows[c]
        tag = f"意味 {r['sem_rank'][c]}" + ("・辞書合流" if c in merged else "")
        lines.append(f"{n}. [{r['score'][c]:.4f}] {path}:{s}-{e}（{tag}）〔{short_heading(head)}〕")
        ex = excerpt(memidx.strip_noise(body))
        chars += len(ex)
        lines.append(f"   {ex}")
        if sup:
            cur = index.current_version(sup)
            if cur:
                cex = excerpt(memidx.strip_noise(cur[5]), CURRENT_EXCERPT_CHARS)
                chars += len(cex)
                lines.append(f"   ⚠ superseded → 現行版 {cur[1]}:{cur[2]}-{cur[3]}：{cex}")
            else:
                lines.append(f"   ⚠ superseded → 現行版 {sup}（索引に見当たらない）")
    return lines, chars


def compact_excerpt(body: str, kind: str, terms: list, n: int = COMPACT_CHARS) -> str:
    """短い表示の抜粋。表は見出し行を省く。質問文の語が先頭 n 字の外にだけあれば、その語のあたりから切り出す。"""
    if kind == "table":
        body = (body or "").split("\n")[-1]
    s = " ".join(memidx.strip_noise(body or "").split())
    if len(s) <= n:
        return s
    low = s.lower()
    pos = [p for p in (low.find(t.lower()) for t in terms) if p >= 0]
    start = 0
    if pos and min(pos) + 4 > n:
        start = min(min(pos) - 10, len(s) - n)
    return ("…" if start else "") + s[start:start + n] + ("…" if start + n < len(s) else "")


def render_compact(index: Index, r: dict) -> list:
    """読み手のトークンを抑えた候補リスト（1候補1行）。順位と件数は --full と同じ。続きは show <番号> で読む。"""
    ids = r["top"]
    rows = index.rows(ids)
    kinds = dict(index.con.execute(f"SELECT id, kind FROM chunks WHERE id IN ({','.join('?' * len(ids))})", ids))
    lines = []
    for c in ids:
        path, s, _e, head, body, sup = rows[c]
        h = (head or "").split(" > ")[-1]
        h = h if len(h) <= COMPACT_HEADING_CHARS else h[:COMPACT_HEADING_CHARS] + "…"
        mark = ""
        if sup:
            cur = index.current_version(sup)
            mark = f" ⚠旧→#{cur[0]}" if cur else " ⚠旧"
        lines.append(f"#{c} {path.removesuffix('.md')}〔{h}〕{compact_excerpt(body, kinds[c], r['terms'])}{mark}")
    return lines


def result_json(index: Index, r: dict) -> dict:
    rows = index.rows(r["top"])
    merged = set(r["merged"])
    top = []
    for n, c in enumerate(r["top"], 1):
        path, s, e, head, body, sup = rows[c]
        top.append({"rank": n, "id": c, "path": path, "start": s, "end": e, "heading": head, "score": round(r["score"][c], 6),
                    "sem_rank": r["sem_rank"][c], "source": "辞書合流" if c in merged else "意味", "superseded_by": sup,
                    "excerpt": excerpt(body)})
    d = r["dict"]
    return {"query": r["q"], "terms": r["terms"], "top": top, "sem_top50": r["sem"],
            "dict": {"fired": d["fired"], "merged_count": len(d["merged"]), "hits": d["hits"], "merged": d["merged"],
                     "displaced": d["displaced"], "in_sem_top": d["in_sem_top"]}}


# ---------------------------------------------------------------- コマンド

def cmd_search(a):
    t0 = time.time()
    q = (a.q or "").strip()
    if not q:
        raise Stop(EXIT_SETUP, "質問文が空")
    timing = {}
    index, results = search_queries([q], a.model, a.index_dir, timing=timing)
    r = results[0]
    stage("表示")
    st = index.stale()
    if a.json:
        out = result_json(index, r)
        out.update(index={"built_at": index.meta.get("built_at"), "chunks": index.n, "files": index.meta.get("files"),
                          "lexicon_entries": len(index.lexicon), "path": str(index.db)},
                   stale=st, settings=H2_SETTINGS, tool_version=TOOL_VERSION,
                   timing=dict(timing, total=round(time.time() - t0, 3)), mem=lite.mem_status(),
                   modules=lite.third_party_modules())
        print(json.dumps(out, ensure_ascii=False))
        return
    if not a.full:
        if st and st["count"]:
            print(f"※ 索引より新しい記録が {st['count']} ファイルある（build で反映）")
        print("\n".join(render_compact(index, r)))
        print("-- 本文は show <番号>（要るものだけ1〜3件）。どれも違えば「記録に無い」と扱う")
        return
    lines, chars = render_candidates(index, r)
    print(f"質問：{q}")
    print(dict_status(r))
    print(f"語（自動抽出）：{'、'.join(r['terms']) if r['terms'] else 'なし'}")
    if st and st["count"]:
        print(stale_text(st))
    print("")
    print("\n".join(lines))
    m = len(r["merged"])
    print(f"-- {len(r['top'])}件（意味検索 {len(r['top']) - m}・辞書合流 {m}）・抜粋 {chars}字・{time.time() - t0:.2f}s・"
          f"索引 {index.meta.get('built_at')}（{index.n} チャンク）")


def cmd_show(a):
    """番号で選んだチャンクの本文だけを出す（索引の中身だけを使い、ファイルは開かない）。訂正済みなら現行版も続けて出す。"""
    stage("索引を開く")
    index = Index(a.index_dir)
    try:
        want = list(dict.fromkeys(int(x.lstrip("#")) for x in a.ids))
    except ValueError:
        raise Stop(EXIT_SETUP, f"番号が整数でない：{' '.join(a.ids)}（search の # の後ろの数を渡す）")
    if a.max_chars < 1:
        raise Stop(EXIT_SETUP, "--max-chars は 1 以上にする")
    stage("本文の表示")
    st = index.stale()
    if st and st["count"]:
        print(f"※ 索引より新しい記録が {st['count']} ファイルある（build で反映）")
    missing = [i for i in want if i not in index.rows(want)]
    if missing:
        raise Stop(EXIT_SETUP, "索引に無い番号：" + "、".join(map(str, missing)) + "。build し直すと番号は変わる。search からやり直す")
    queue, seen, left = list(want), set(), a.max_chars
    while queue:
        c = queue.pop(0)
        if c in seen:
            continue
        seen.add(c)
        path, s, e, head, body, sup = index.rows([c])[c]
        body = body if a.raw else memidx.strip_noise(body)
        cur = index.current_version(sup) if sup else None
        if cur and cur[0] not in seen:
            queue.insert(0, cur[0])
        print(f"#{c} {path}:{s}-{e}〔{head}〕" + (f" ⚠旧→#{cur[0]}" if cur else " ⚠旧" if sup else ""))
        if left <= 0:
            print("（字数の上限で省略。--max-chars で増やせる）")
            continue
        print(body if len(body) <= left else body[:left] + f"…（残り {len(body) - left} 字を省略。--max-chars で増やせる）")
        left -= len(body)


def cmd_build(a):
    stage("メモリの確認")
    avail = mem_available_mb()
    if a.force:
        print(f"MemAvailable の確認を飛ばした（--force）。今の MemAvailable: "
              f"{'読めない' if avail is None else f'{avail:.0f}MB'}", flush=True)
    elif avail is None:
        raise Stop(EXIT_MEMORY, "MemAvailable を /proc/meminfo から読めない。確認を飛ばして作るなら --force")
    elif avail < a.min_available_mb:
        raise Stop(EXIT_MEMORY, f"MemAvailable {avail:.0f}MB < 下限 {a.min_available_mb}MB。索引作成は数百MB を使う"
                                f"（ピークの目安 {REC_BUILD_PEAK_MB}MB 程度）ので、ほかのプロセスを押しのけないよう、余裕のある時間帯に"
                                "流し直す（急ぐときは --force で確認を飛ばせる）")
    else:
        print(f"開始時の MemAvailable: {avail:.0f}MB（下限 {a.min_available_mb}MB）", flush=True)
    stage("入力の確認")
    model_dir = Path(a.model).expanduser().resolve()
    index_dir = Path(a.index_dir).expanduser().resolve()
    root = Path(a.memory).expanduser().resolve()
    check_model(model_dir)
    if not root.is_dir():
        raise Stop(EXIT_CORPUS, f"記憶のフォルダが無い：{root}（--memory で指定できる）")
    index_dir.mkdir(parents=True, exist_ok=True)
    db, vec = index_dir / INDEX_NAME, index_dir / VEC_NAME
    tmp_db, tmp_vec = db.with_name(db.name + ".building"), vec.with_name(vec.name + ".building")
    for p in (tmp_db, tmp_vec):
        if p.exists():
            p.unlink()
    try:
        _build(root, model_dir, db, vec, tmp_db, tmp_vec, avail)
    except BaseException:
        for p in (tmp_db, tmp_vec):  # 作りかけは残さない（今の索引はそのまま）
            try:
                p.unlink()
            except FileNotFoundError:
                pass
        raise


def _build(root: Path, model_dir: Path, db: Path, vec: Path, tmp_db: Path, tmp_vec: Path, avail):
    """索引作成の手順（メモリの手当てを含む）に、辞書の読み取り（H2）を足したもの。メモリの手当ては埋め込みの値を変えない。"""
    stages = {"start": lite.mem_status()}
    libc, hygiene = glibc_tune()
    batches_name = adopted_batches(model_dir)
    cfg = BATCH_CONFIGS[batches_name]
    stage("トークナイザの読み込み（sentencepiece）")
    tok = lite.SpmTokenizer(model_dir)
    con = sqlite3.connect(str(tmp_db))
    try:
        con.executescript(SCHEMA)
        # 1周目：チャンク化して SQLite に書き、同時にトークン化する。番号列は詰めた整数配列で持つ。辞書の項目もここで読む
        stage("1周目：チャンク化・トークン化・辞書の読み取り")
        t0 = read_epoch = time.time()
        flat = array("i")          # 全チャンクの番号列をつなげたもの
        offs = array("q", [0])     # チャンク k の番号列は flat[offs[k]:offs[k+1]]
        lens = array("i")
        files, corpus_bytes, superseded, cid = 0, 0, 0, 0
        lex_found, lex_entries, lex_skipped = False, [], []
        for p in memidx.iter_corpus(root):
            rel = p.relative_to(root).as_posix()
            text = p.read_text(encoding="utf-8", errors="replace")
            chunks = memidx.chunk_file(p, root, text=text)
            is_lex = rel == LEXICON_REL
            if is_lex:
                lex_found = True
                lex_entries, lex_skipped = parse_lexicon(text.split("\n"))
            if not chunks:
                continue
            files += 1
            corpus_bytes += p.stat().st_size
            rows, lex_starts = [], []
            for c in chunks:
                cid += 1
                rows.append((cid, c.path, c.start, c.end, c.heading, c.kind, c.body, c.superseded_by))
                ids = tok.encode(c.embed_text())
                flat.extend(ids)
                offs.append(len(flat))
                lens.append(len(ids))
                superseded += 1 if c.superseded_by else 0
                if is_lex:
                    lex_starts.append((cid, c.start))
            con.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?)", rows)
            if is_lex:
                assign_lexicon_chunks(lex_entries, lex_starts)
            del chunks, rows
        for k, e in enumerate(lex_entries, start=1):
            e["entry"] = k
            con.execute("INSERT INTO lexicon VALUES (?,?,?,?,?,?)",
                        (k, e["heading"], e["line"], e["end"], json.dumps(e["names"], ensure_ascii=False),
                         json.dumps(e["chunk_ids"])))
        con.commit()
        n = len(lens)
        if n == 0:
            raise Stop(EXIT_CORPUS, f"{root} からチャンクが1つも作れなかった（対象は日付ノート・topics/・people/・groups/ の .md）")
        t_chunk = time.time() - t0
        tok_stats = dict(tok.stats, chunks=n)
        stages["after_pass1"] = lite.mem_status()
        lex_names = sum(len(e["names"]) for e in lex_entries)
        lex_chunks = sum(len(e["chunk_ids"]) for e in lex_entries)
        print(f"1周目：{files} ファイル → {n} チャンク（{t_chunk:.1f}s）。辞書：{len(lex_entries)} 項目（名前 {lex_names} 個・"
              f"チャンク {lex_chunks} 件）、項目と見なさなかった見出し {len(lex_skipped)} 個", flush=True)
        if not lex_found:
            print(f"注意：辞書（{LEXICON_REL}）が見つからない。辞書の合流（H2）は働かない（意味検索だけになる）", flush=True)
        elif not lex_entries:
            print(f"注意：{LEXICON_REL} から項目を1つも読めなかった。見出し（## ）と「- 意味：」「- 別名：」の行の形を確かめる"
                  "（このままでは辞書の合流は働かない）", flush=True)

        # sentencepiece を捨てて OS に返してから、埋め込みの部品を読み込む
        del tok
        gc.collect()
        if libc is not None:
            libc.malloc_trim(0)
        stages["after_free_tokenizer"] = lite.mem_status()

        stage("埋め込みの準備（numpy・onnxruntime の読み込み、ORT のセッション）")
        import numpy as np

        t1 = time.time()
        emb = lite.Embedder(model_dir, None, mem_pattern=False)
        stages["after_session"] = lite.mem_status()

        # 2周目：基準の経路と同じバッチの組み方（ADOPTED.json の build_batches）で埋め込み、fp16 で .npy に書く
        stage("2周目：埋め込み")
        plan = lite.plan_batches(lens, cfg["token_budget"], cfg["max_batch"])
        heavy = max(plan, key=lambda b: len(b) * lens[b[-1]] ** 2)   # 長さ順なので b[-1] がそのバッチの T
        wide = max(plan, key=lambda b: len(b) * lens[b[-1]])
        out = np.lib.format.open_memmap(str(tmp_vec), mode="w+", dtype=np.float16, shape=(n, lite.DIM))
        post_anon_max = 0.0
        for bi, batch in enumerate(plan, start=1):
            toks = [flat[offs[k]:offs[k + 1]] for k in batch]
            out[batch] = emb.encode_ids(toks).astype(np.float16)
            del toks
            if libc is not None:
                libc.malloc_trim(0)
            post_anon_max = max(post_anon_max, lite.mem_status().get("RssAnon", 0.0))
            if bi % 50 == 0 or bi == len(plan):
                print(f"  埋め込み {bi}/{len(plan)} バッチ（{time.time() - t1:.0f}s）", flush=True)
        out.flush()
        del out
        t_embed = time.time() - t1
        stages["after_embed"] = lite.mem_status()

        stage("索引の書き出し")
        peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        hygiene.update(mem_pattern=emb.mem_pattern, tokenizer_freed_before_session=True,
                       trim_after_each_batch=libc is not None, tokens_packed="array('i')")
        meta = {
            "index_format": INDEX_FORMAT,
            "tool_version": TOOL_VERSION,
            "built_at": dt.datetime.now().isoformat(timespec="seconds"),
            "corpus_read_epoch": f"{read_epoch:.3f}",
            "memory_root": str(root),
            "files": str(files),
            "corpus_bytes": str(corpus_bytes),
            "chunks": str(n),
            "superseded_marked": str(superseded),
            "vec_file": VEC_NAME,
            "vec_dtype": "float16",
            "vec_dim": str(lite.DIM),
            "variant": emb.variant,
            "model": str(emb.model_path),
            "tokenizer": f"sentencepiece {lite.SPM_FILE} + model/lite/tok_compat.json",
            "tok_stats": json.dumps(tok_stats, ensure_ascii=False),
            "modules": json.dumps(lite.third_party_modules()),  # 索引作成で読み込んだ外部モジュール（依存の確認用）
            "batches": batches_name,
            "token_budget": str(cfg["token_budget"]),
            "max_batch": str(cfg["max_batch"]),
            "n_batches": str(len(plan)),
            "heaviest_batch": json.dumps({"by_B_T2": {"B": len(heavy), "T": lens[heavy[-1]]},
                                          "by_B_T": {"B": len(wide), "T": lens[wide[-1]]}}),
            "mem_hygiene": json.dumps(hygiene, ensure_ascii=False),
            "mem_stages": json.dumps({k: {kk: round(vv, 1) for kk, vv in v.items()} for k, v in stages.items()}),
            "post_batch_anon_max_mb": f"{post_anon_max:.1f}",
            "mem_available_at_start_mb": "" if avail is None else f"{avail:.0f}",
            "build_seconds_chunk": f"{t_chunk:.1f}",
            "build_seconds_embed": f"{t_embed:.1f}",
            "build_peak_rss_mb": f"{peak_kb / 1024:.0f}",
            "lexicon_rel": LEXICON_REL,
            "lexicon_found": "1" if lex_found else "0",
            "lexicon_entries": str(len(lex_entries)),
            "lexicon_names": str(lex_names),
            "lexicon_chunks": str(lex_chunks),
            "lexicon_skipped_headings": str(len(lex_skipped)),
            "h2_settings": json.dumps(H2_SETTINGS, ensure_ascii=False),
        }
        con.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()
    size = tmp_db.stat().st_size + tmp_vec.stat().st_size
    if size > LIMIT_BYTES:
        raise Stop(EXIT_CORPUS, f"索引が {size / 1e6:.0f}MB で上限 {LIMIT_BYTES / 1e6:.0f}MB を超えた（作らずに止めた。今の索引はそのまま）")
    os.replace(tmp_vec, vec)  # ベクトル → SQLite の順に差し替える（検索側は行数の一致を確かめる）
    os.replace(tmp_db, db)
    print(f"索引を作った：{n} チャンク（{files} ファイル・{corpus_bytes / 1e6:.1f}MB）、辞書 {len(lex_entries)} 項目、"
          f"{size / 1e6:.1f}MB（sqlite＋npy）、経路 {emb.variant}・バッチ {batches_name}（{len(plan)} 個）、"
          f"埋め込み {t_embed:.0f}s、ピークRSS {peak_kb / 1024:.0f}MB → {db.parent}", flush=True)


def _pinned() -> dict:
    out = {}
    try:
        for line in (HERE / "requirements.txt").read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if "==" in line:
                k, v = line.split("==", 1)
                out[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return out


def cmd_info(a):
    print(f"muse-omoide-box {TOOL_VERSION}（{HERE}）")
    print(f"Python {sys.version.split()[0]}（{sys.executable}）")
    pins = _pinned()
    for name in ("numpy", "onnxruntime", "sentencepiece"):
        try:
            v = md.version(name)
        except md.PackageNotFoundError:
            v = None
        pin = pins.get(name)
        note = "入っていない（setup.sh を流す）" if v is None else v
        if v is not None and pin and v != pin:
            note += f"  ← requirements.txt の固定 {pin} と違う"
        print(f"  {name}: {note}")
    model_dir = Path(a.model).expanduser().resolve()
    lock_p = model_dir / "MODEL-LOCK.json"
    if lock_p.exists():
        lock = json.loads(lock_p.read_text(encoding="utf-8"))
        missing = [f for f, x in lock.get("files", {}).items()
                   if not (model_dir / f).exists() or (model_dir / f).stat().st_size != x.get("bytes")]
        print(f"モデル：{model_dir}（経路 {lock.get('variant')}、写した日時 {lock.get('copied_at')}、"
              f"{'ファイルは記録どおり' if not missing else '記録と違う・無いファイル：' + '、'.join(missing)}）")
        prep_ort = ((lock.get("prep") or {}).get("versions") or {}).get("onnxruntime")
        try:
            ort_v = md.version("onnxruntime")
        except md.PackageNotFoundError:
            ort_v = None
        if prep_ort and ort_v and prep_ort != ort_v:
            print(f"  注意：最適化済みグラフは onnxruntime {prep_ort} で作ったもの。今は {ort_v}。動かなければ setup.sh を MODEL_FORCE=1 で流して作り直す")
    else:
        print(f"モデル：{model_dir} に MODEL-LOCK.json が無い（setup.sh を流す）")
    try:
        index = Index(a.index_dir)
        m = index.meta
        size = index.db.stat().st_size + (index.vec_path.stat().st_size if index.vec_path.exists() else 0)
        print(f"索引：{index.db.parent}（作成 {m.get('built_at')}、{m.get('files')} ファイル → {index.n} チャンク、"
              f"辞書 {len(index.lexicon)} 項目、{size / 1e6:.1f}MB、作成時のピークRSS {m.get('build_peak_rss_mb')}MB）")
        st = index.stale()
        if st and st["count"]:
            print("  " + stale_text(st))
    except Stop as e:
        print(f"索引：{e}")
    avail = mem_available_mb()
    print(f"MemAvailable: {'読めない' if avail is None else f'{avail:.0f}MB'}（build の下限 {MIN_AVAILABLE_MB}MB）")


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--model", default=str(DEFAULT_MODEL), help="モデルの置き場（既定：このフォルダの model/）")
    common.add_argument("--index-dir", default=str(DEFAULT_INDEX), help="索引の置き場（既定：このフォルダの index/）")
    ap = argparse.ArgumentParser(prog="memsearch.py", description="muse-omoide-box：記憶フォルダ（Markdown）の意味検索＋辞書の合流")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", parents=[common], help="索引を作り直す（index/ は派生物）")
    b.add_argument("--memory", default=str(Path.home() / "memory"), help="記憶のフォルダ（既定：~/memory）")
    b.add_argument("--force", action="store_true", help="開始時の MemAvailable の確認を飛ばす")
    b.add_argument("--min-available-mb", type=int, default=MIN_AVAILABLE_MB, help=f"MemAvailable の下限（既定 {MIN_AVAILABLE_MB}）")
    s = sub.add_parser("search", parents=[common], help="上位20件の候補を出す（常駐しない）")
    s.add_argument("q", help="質問文")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--full", action="store_true", help="スコア・行範囲・200字の抜粋つきの詳しい形で出す")
    g.add_argument("--json", action="store_true", help="機械向けの JSON で出す")
    w = sub.add_parser("show", help="search の番号で選んだ候補の本文だけを出す")
    w.add_argument("ids", nargs="+", help="search の # の後ろの番号")
    w.add_argument("--index-dir", default=str(DEFAULT_INDEX), help="索引の置き場（既定：このフォルダの index/）")
    w.add_argument("--max-chars", type=int, default=SHOW_MAX_CHARS, help=f"本文の合計の字数の上限（既定 {SHOW_MAX_CHARS}）")
    w.add_argument("--raw", action="store_true", help="claim・sources の行も除かずに出す")
    sub.add_parser("info", parents=[common], help="版・モデル・索引・メモリの状態を出す")
    a = ap.parse_args(argv)
    try:
        {"build": cmd_build, "search": cmd_search, "show": cmd_show, "info": cmd_info}[a.cmd](a)
    except Stop as e:
        print(f"停止（{current_stage()}）：{e}", file=sys.stderr)
        sys.exit(e.code)
    except ImportError as e:
        print(f"停止（{current_stage()}）：依存のモジュールを読み込めない（{type(e).__name__}: {e}）。muse-omoide-box の setup.sh を流し、"
              ".venv/bin/python で動かしているか確かめる", file=sys.stderr)
        sys.exit(EXIT_SETUP)
    except KeyboardInterrupt:
        print("中断した（作りかけの索引は消した。今の索引はそのまま）" if a.cmd == "build" else "中断した", file=sys.stderr)
        sys.exit(130)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        print(f"停止（{current_stage()}）：{type(e).__name__}: {e}\n不具合を報告するときは、この出力（上の traceback を含む）を添える。",
              file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
