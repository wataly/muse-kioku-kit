"""muse-omoide-box：トークナイザ・埋め込み・/proc の観測。

用語：
  - 基準の経路：tokenizers＋tokenizer.json でトークン化し、Hugging Face の intfloat/multilingual-e5-small が配る int8 の ONNX
    （単語埋め込み表を中に持つ）をそのまま ORT で動かす経路。tokenizers と大きな表をメモリに常駐させるので重い。
  - 軽い経路：基準の経路と同じ番号列・同じ埋め込みになるように、sentencepiece と、表を外に出した（外部データ形式の）グラフで
    作る経路（ごく稀に、分割の同点の扱いの差でトークン列が食い違うことがある）。memsearch はこちらだけを使う。
    派生物（model/lite/）は prep_model.py が作る。

- SpmTokenizer：sentencepiece＋sentencepiece.bpe.model（約5MB）で、基準の経路（tokenizer.json）と同じ番号列を作る。
  XLM-R 式の番号のずれ（spm の番号 i → i+1、spm の <unk>(0) → 3、前後に <s>=0／</s>=2）を自前で写す。
  tokenizer.json 経路との細かい差は model/lite/tok_compat.json の設定で写す（設定は prep_model.py が tokenizer.json を叩いて較正したもの）：
    - trailing_space_token：正規化後の末尾が空白なら "▁" を1つ足す
    - grapheme_emulation：6バイト以上の書記素は、字の間に「正規化で消える字」（blocker）を挟んで1字ずつ処理させる
    - split_specials：本文中の "<s>" "<mask>" 等は特殊トークンとして切り出す
- Embedder：単語埋め込み表を常駐させない2つの経路。使うのは model/lite/ADOPTED.json の経路（開発時の計測で A0 に決まった）。
    A：外部データ形式で保存した最適化済みグラフを ORT に読ませる（ORT が外部データを mmap する。実測で確認済み）
    B：グラフを単語埋め込みの直後で切り、表は numpy の memmap で持つ（setup.sh が用意する model/ には A の派生物だけが入るので、B は使わない）
- ベクトル：fp16 の .npy を np.load(mmap_mode="r") で読む。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

LITE_DIR = "lite"
SPM_FILE = "sentencepiece.bpe.model"
MAX_LEN = 512                 # tokenizer.json 経路の Truncation(max_length=512) と同じ（中身は 510＋<s></s>）
DIM = 384
TOKEN_BUDGET = 2 * 512 * 512  # 基準の経路のバッチの予算と同じ
MAX_BATCH = 64                # 同上

# 埋め込み経路の候補（ADOPTED.json の値を読むための定義）
VARIANTS = {
    "A0": {"mode": "A", "ort_config": {},
           "note": "外部データ形式＋ORT の既定の読み込み"},
    "A1": {"mode": "A", "ort_config": {"session.external_data_loader.min_size_bytes": str(1 << 40)},
           "note": "A0＋external_data_loader を大きな閾値で外す試し（開発時の計測では動かなかった）"},
    "B": {"mode": "B", "ort_config": {},
          "note": "単語埋め込みの直後でグラフを分割し、表は numpy memmap"},
}
DEFAULT_VARIANT = "B"


# ---------------------------------------------------------------- メモリの観測（/proc を読むだけ）

def mem_status(pid="self") -> dict:
    """/proc/<pid>/status の VmHWM・VmRSS・RssAnon・RssFile・RssShmem（MB）。読めなければ空の dict。"""
    out = {}
    try:
        with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as f:
            for line in f:
                key, _, val = line.partition(":")
                if key in ("VmHWM", "VmRSS", "RssAnon", "RssFile", "RssShmem"):
                    out[key] = int(val.split()[0]) / 1024.0
    except (OSError, ValueError, IndexError):
        pass
    return out


def third_party_modules() -> list:
    """このプロセスが読み込んだ site-packages のモジュール（最上位名）。依存の確認用。"""
    import sys
    import sysconfig

    roots = {sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"]}
    out = set()
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if f and any(f.startswith(r) for r in roots):
            out.add(name.split(".")[0])
    return sorted(out)


# ---------------------------------------------------------------- バッチ（基準の経路と同じ規則）

def plan_batches(lens, token_budget: int = TOKEN_BUDGET, max_batch: int = MAX_BATCH) -> list:
    """基準の経路と同じ並べ方・同じ切れ目：長さ順（安定ソート）、1バッチ ≤64件、件数×T² ≤ 予算。
    int8 の動的量子化はバッチ全体の値域で尺度を決めるので、同じ埋め込みを得るにはバッチの組み方まで揃える必要がある。"""
    order = sorted(range(len(lens)), key=lambda i: lens[i])
    batches = []
    i = 0
    while i < len(order):
        j = i + 1
        while j < len(order) and j - i < max_batch:
            T = lens[order[j]]
            if (j - i + 1) * T * T > token_budget:
                break
            j += 1
        batches.append(order[i:j])
        i = j
    return batches


def pool_normalize(out, mask):
    """基準の経路と同じ：last_hidden_state なら平均プーリング、そのあと L2 正規化、float32。"""
    import numpy as np

    if out.ndim == 3:
        m = mask[..., None].astype(out.dtype)
        out = (out * m).sum(1) / np.clip(m.sum(1), 1e-9, None)
    out = out / np.clip(np.linalg.norm(out, axis=1, keepdims=True), 1e-12, None)
    return out.astype(np.float32)


# ---------------------------------------------------------------- トークナイザ

def _cls_range(a: int, b: int) -> str:
    def esc(c):
        return "\\U%08x" % c

    return esc(a) if a == b else esc(a) + "-" + esc(b)


def load_compat(model_dir) -> dict:
    p = Path(model_dir) / LITE_DIR / "tok_compat.json"
    if not p.exists():
        raise FileNotFoundError(f"{p} が無い。muse-omoide-box の setup.sh を流して model/ を用意し直す")
    return json.loads(p.read_text(encoding="utf-8"))


class SpmTokenizer:
    """sentencepiece で tokenizer.json 経路と同じ番号列を作る。encode() は <s>…</s> 込み・512 で切った番号列を返す。
    processor：読み込み済みの SentencePieceProcessor を使い回すとき（省略時は読み込む）。"""

    BOS, PAD, EOS, UNK = 0, 1, 2, 3
    OFFSET = 1  # fairseq の辞書は先頭に <s> <pad> </s> <unk> の4つを持ち、spm の番号から1ずれる

    def __init__(self, model_dir, compat: dict | None = None, processor=None):
        model_dir = Path(model_dir)
        if processor is None:
            import sentencepiece as spm

            processor = spm.SentencePieceProcessor(model_file=str(model_dir / SPM_FILE))
        self.sp = processor
        self.compat = load_compat(model_dir) if compat is None else compat
        c = self.compat
        self.spm_unk = self.sp.unk_id()
        sid = self.sp.piece_to_id("\u2581")
        if sid == self.spm_unk:
            raise RuntimeError("sentencepiece モデルに '▁' の piece が無い（XLM-R のモデルではない可能性）")
        self.space_id = sid + self.OFFSET
        self.trailing = bool(c.get("trailing_space_token", True))
        self.space_chars = frozenset(chr(x) for x in c.get("space_chars", []))
        self.zero_chars = frozenset(chr(x) for x in c.get("zero_chars", []))
        self.blocker = None
        self._ext_re = None
        if c.get("grapheme_emulation", True) and c.get("blocker") is not None and c.get("ext_ranges"):
            self.blocker = chr(c["blocker"])
            cls = "".join(_cls_range(a, b) for a, b in c["ext_ranges"])
            self._ext_re = re.compile("(?s).[" + cls + "]+")
        self.specials = dict(c.get("specials", {})) if c.get("split_specials", True) else {}
        self._special_re = None
        if self.specials:
            alts = "|".join(re.escape(s) for s in sorted(self.specials, key=len, reverse=True))
            self._special_re = re.compile("(" + alts + ")")
        self.stats = {"trailing_space": 0, "grapheme_blocked": 0, "special_split": 0, "truncated": 0}

    def _block(self, m) -> str:
        g = m.group(0)
        if len(g.encode("utf-8")) < 6:
            return g
        self.stats["grapheme_blocked"] += 1
        return self.blocker.join(g)

    def _ends_with_space(self, s: str) -> bool:
        i = len(s) - 1
        while i >= 0 and s[i] in self.zero_chars:
            i -= 1
        return i >= 0 and s[i] in self.space_chars

    def _segment_ids(self, seg: str) -> list:
        if not seg:
            return []
        s = self._ext_re.sub(self._block, seg) if self._ext_re is not None else seg
        ids = [self.UNK if i == self.spm_unk else i + self.OFFSET for i in self.sp.encode(s)]
        if self.trailing and self._ends_with_space(seg):
            ids.append(self.space_id)
            self.stats["trailing_space"] += 1
        return ids

    def encode(self, text: str) -> list:
        if self._special_re is not None and self._special_re.search(text):
            ids = []
            for k, part in enumerate(self._special_re.split(text)):
                if k % 2:
                    ids.append(int(self.specials[part]))
                    self.stats["special_split"] += 1
                else:
                    ids.extend(self._segment_ids(part))
        else:
            ids = self._segment_ids(text)
        if len(ids) > MAX_LEN - 2:
            ids = ids[: MAX_LEN - 2]
            self.stats["truncated"] += 1
        return [self.BOS] + ids + [self.EOS]


# ---------------------------------------------------------------- 埋め込み

def _read_json(p: Path) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def adopted_variant(model_dir) -> str:
    p = Path(model_dir) / LITE_DIR / "ADOPTED.json"
    if p.exists():
        return _read_json(p).get("variant", DEFAULT_VARIANT)
    return DEFAULT_VARIANT


class Embedder:
    """経路 A／B で e5-small の埋め込みを作る。encode_ids() は SpmTokenizer.encode() の番号列のリストを受け取る。
    mem_pattern：ORT のメモリパターン（enable_mem_pattern）。None は ORT の既定のまま（検索はこれ）。索引作成は False を渡す
    （バッチごとに形が変わるので使い回しが効かない。計算の値は変わらない）。"""

    def __init__(self, model_dir, variant: str | None = None, threads: int | None = None,
                 mem_pattern: bool | None = None):
        import numpy as np
        import onnxruntime as ort

        model_dir = Path(model_dir)
        lite = model_dir / LITE_DIR
        man = _read_json(lite / "MANIFEST.json")
        variant = variant or adopted_variant(model_dir)
        if variant not in VARIANTS:
            raise ValueError(f"未知の経路 {variant}（候補：{', '.join(VARIANTS)}）")
        self.variant = variant
        self.mode = VARIANTS[variant]["mode"]
        part = man.get(self.mode) or {}
        if not part.get("model"):
            raise RuntimeError(f"経路 {self.mode} の派生物が MANIFEST.json に無い。muse-omoide-box の setup.sh を流して model/ を用意し直す")
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or min(4, os.cpu_count() or 1)
        so.enable_cpu_mem_arena = False  # 都度起動なので RSS を優先（基準の経路と同じ）
        if mem_pattern is not None:
            so.enable_mem_pattern = bool(mem_pattern)
        self.mem_pattern = so.enable_mem_pattern
        # 最適化済みのグラフは最適化を切って読む（セッション作成時の膨らみと時間を削る）
        so.graph_optimization_level = (ort.GraphOptimizationLevel.ORT_DISABLE_ALL if part.get("optimized")
                                       else ort.GraphOptimizationLevel.ORT_ENABLE_ALL)
        for k, v in VARIANTS[variant]["ort_config"].items():
            so.add_session_config_entry(k, v)
        self.model_path = lite / part["model"]
        self.data_files = [lite / part["data"]] if part.get("data") else []
        for f in [self.model_path] + self.data_files:
            if not f.exists():
                raise FileNotFoundError(f"{f} が無い。muse-omoide-box の setup.sh を流して model/ を用意し直す")
        self.table = None
        if self.mode == "B":
            t = man["table"]
            self.table = np.load(str(lite / t["npy"]), mmap_mode="r")  # 触った行のページだけが常駐する
            self.data_files.append(lite / t["npy"])
            self.embeds_input = part["embeds_input"]
            self.qkind = t["pattern"]              # gather_then_dq / dq_then_gather / float
            self.layout = t.get("layout", "scalar")  # scalar / col / row
            if self.qkind != "float":
                self.scale = np.load(str(lite / t["scale_npy"])).astype(np.float32)
                self.zp = np.load(str(lite / t["zp_npy"])).astype(np.int32)
        self.sess = ort.InferenceSession(str(self.model_path), so, providers=["CPUExecutionProvider"])
        self.input_names = {i.name for i in self.sess.get_inputs()}
        self.out_name = self.sess.get_outputs()[0].name  # 基準の経路の run(None)[0] と同じ出力（先頭）

    def _embeds(self, ids):
        import numpy as np

        rows = self.table[ids]  # memmap から必要な行だけを読む（[B, T, 384]）
        if self.qkind == "float":
            return np.ascontiguousarray(rows, dtype=np.float32)
        scale, zp = self.scale, self.zp
        if self.layout == "row":
            scale = scale[ids][..., None]
            zp = zp[ids][..., None]
        # DequantizeLinear と同じ式：(x − zero_point) × scale を float32 で
        return np.ascontiguousarray((rows.astype(np.int32) - zp).astype(np.float32) * scale)

    def encode_ids(self, id_lists):
        import numpy as np

        T = max(len(x) for x in id_lists)
        ids = np.full((len(id_lists), T), SpmTokenizer.PAD, dtype=np.int64)
        mask = np.zeros((len(id_lists), T), dtype=np.int64)
        for r, x in enumerate(id_lists):
            ids[r, : len(x)] = x
            mask[r, : len(x)] = 1
        feed = {}
        if "input_ids" in self.input_names:
            feed["input_ids"] = ids
        if "attention_mask" in self.input_names:
            feed["attention_mask"] = mask
        if "token_type_ids" in self.input_names:
            feed["token_type_ids"] = np.zeros_like(ids)
        if self.mode == "B":
            feed[self.embeds_input] = self._embeds(ids)
        out = self.sess.run([self.out_name], feed)[0]
        return pool_normalize(out, mask)


# ---------------------------------------------------------------- ベクトル（fp16 .npy、memmap）

def open_vectors(path):
    import numpy as np

    return np.load(str(path), mmap_mode="r")
