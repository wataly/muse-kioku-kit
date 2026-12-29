#!/usr/bin/env python3
"""muse-omoide-box のモデルの用意：Hugging Face の intfloat/multilingual-e5-small（MIT）を取得し、memsearch が使う派生物を作る。

setup.sh が作業用の venv（requirements-prep.txt）で呼ぶ。出力先は --out（setup.sh では model/prep-work）。setup.sh は、
そこから install_model.py で model/ に写したあと、作業フォルダごと消す（取得した元のモデル・作業用の venv を含む）。

  python prep_model.py --out model/prep-work [--revision <版>] [--force] [--keep-tmp]
  python prep_model.py --out <出力先> --step ext|optimize-A|compat     （1段だけ。内部用：各段は別プロセスで動かす）

手順（取得から派生物づくりまで、この1回の実行で通しで流れる）：
  1. 取得（e5）：Hugging Face の API で版のファイル一覧を見て、tokenizer.json と int8 量子化済みの ONNX を取る。
     版は既定で固定（E5_REVISION）。その版に int8 の ONNX が無いときは、fp32 の onnx/model.onnx を取って onnxruntime.quantization で
     int8 に動的量子化する（同じモデルの量子化で、別のモデルへの切り替えではない。fp32 は量子化のあとに消す）。
     既定の版では、取得したファイルの sha256 を既知の値（KNOWN_SHA256）と照らし、違えば止まる。
  2. 取得（sentencepiece）：同じ版の sentencepiece.bpe.model（約5MB）。その版に無ければ FacebookAI/xlm-roberta-base（MIT。e5 と同じ
     XLM-R のトークナイザ）のもの。同じトークナイザかは、3 の compat 段の語彙照合で確かめる。
  3. 派生物づくり（<出力先>/lite/）。各段は別プロセスで動かす（重い段どうしのメモリを重ねない）：
       ext         元の ONNX（初期値を中に持つ）を、初期値を別ファイルに出した外部データ形式で保存し直す（lite/tmp/。最後に消す）
       optimize-A  ORT にグラフ最適化をさせて保存する：lite/e5.ext.opt.onnx＋lite/e5.ext.opt.data。単語埋め込み表を含む初期値は
                   .data の側にあり、検索のときは ORT がこれを mmap するので、表がメモリに常駐しない（語彙表の外部化）
       compat      sentencepiece で tokenizer.json と同じ番号列を作るための設定 lite/tok_compat.json を作り、tokenizer.json を実際に
                   叩いて較正する（末尾の空白・書記素・本文中の特殊トークン）。語彙が一致しなければ止まる
     最後に lite/MANIFEST.json（一覧・形・版・各段のピークRSS）と lite/ADOPTED.json（経路 A0・バッチ stage4。開発時の計測で決めた
     値をそのまま書く）を書く。入力と版が前回と同じなら作り直さない（--force で作り直す）。
外に出るのは Hugging Face への取得の要求だけ（User-Agent は muse-omoide-box）。個人の情報は送らない。
終了コード：0 成功、2 取得の失敗・入力の不足、3 派生物づくりの失敗。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.metadata as md
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # compat 段が lite.py（SpmTokenizer）を使う

UA = {"User-Agent": "muse-omoide-box/1.0"}
E5_REPO = "intfloat/multilingual-e5-small"
E5_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"  # 開発時の計測で使った版（固定）
XLMR_REPO = "FacebookAI/xlm-roberta-base"
SPM = "sentencepiece.bpe.model"
SPM_MIN_BYTES = 1_000_000  # XLM-R の sentencepiece モデルは約5MB。これより小さければエラーページなどとみなす
KNOWN_SHA256 = {  # 既定の版で取れるファイルの sha256（開発時に取得して記録した値）
    E5_REVISION: {
        "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
        "onnx/model_qint8_avx512_vnni.onnx": "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88",
        SPM: "cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865",
    },
}
MATCHED, NOT_KNOWN = "既知の値と一致", "既知の値なし（照合していない）"

PREP_VERSION = "kioku-prep-1"
STEPS = ("ext", "optimize-A", "compat")
DERIVED = ("e5.ext.opt.onnx", "e5.ext.opt.data", "tok_compat.json", "ADOPTED.json", "MANIFEST.json")
ADOPTED = {
    "variant": "A0",
    "rule": ("開発時の計測で決めた値をそのまま書く（このスクリプトは計測しない）。表を常駐させない2つの経路（A：外部データ形式のグラフを"
             "ORT の既定の読み込みで使う／B：グラフを単語埋め込みの直後で切り、表を numpy の memmap で持つ）を、1回の推論後の RssAnon と"
             " VmHWM で比べ、A0 が B と同じ水準に収まったので、自前の仕掛けの要らない A0 を採った。"),
    "build_batches": "stage4",
    "build_batches_rule": ("同じく開発時の計測で、基準の経路と同じバッチ（長さ順、≤64件、件数×T² ≤ 2×512×512）の索引作成のピークRSS が"
                           "上限 400MB 以下だったので、stage4（基準の経路と同じ埋め込みを保つ）を採った。"),
    "note": "decided_at・build_batches_decided_at は、このファイルを書いた日時（値そのものは開発時の計測で決めたもの）。",
}


class PrepError(Exception):
    """想定内の失敗（理由を1行で出して止まる）。"""


def stop(msg: str, code: int):
    print(f"停止（prep_model）：{msg}", file=sys.stderr)
    sys.exit(code)


# ---------------------------------------------------------------- 取得（Hugging Face）

def api(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return json.load(r)


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def get(url: str, dest: Path, min_bytes: int = 0):
    """url を dest に取る（書きかけは .part に置き、取れてから差し替える。失敗したら .part は消す）。戻り値：(sha256, バイト数)。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    h, n = hashlib.sha256(), 0
    print(f"  取得中：{dest.name}", flush=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(tmp, "wb") as f:
            for b in iter(lambda: r.read(1 << 20), b""):
                h.update(b)
                n += len(b)
                f.write(b)
        if n < min_bytes:  # PrepError ではなく RuntimeError：sentencepiece の取得では次の取得元を試す
            raise RuntimeError(f"{dest.name} が小さすぎる（{n} バイト）。エラーページなどを取った可能性がある")
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    print(f"  取得した：{dest.name}（{n / 1e6:.1f}MB）", flush=True)
    return h.hexdigest(), n


def license_of(info: dict):
    lic = (info.get("cardData") or {}).get("license")
    if lic:
        return lic
    for t in info.get("tags", []) or []:
        if isinstance(t, str) and t.startswith("license:"):
            return t.split(":", 1)[1]
    return None


def pick_int8(files):
    """リポジトリが配る int8 量子化済みの ONNX を選ぶ（無ければ None）。"""
    cands = [f for f in files if f.startswith("onnx/") and f.endswith(".onnx")
             and re.search(r"quantized|int8", f)]
    for pref in (r"model_quantized\.onnx$", r"qint8_avx2", r"qint8(?!_avx512)", r"int8"):
        for f in cands:
            if re.search(pref, f):
                return f
    return None


def check_known(revision: str, rel: str, sha: str) -> str:
    """既定の版のファイルなら既知の sha256 と照らす（違えば止まる）。戻り値：記録用の文字列。"""
    known = KNOWN_SHA256.get(revision, {}).get(rel)
    if known is None:
        return NOT_KNOWN
    if sha != known:
        raise PrepError(f"{rel} の sha256 {sha[:12]}… が既知の値 {known[:12]}… と違う（取得の破損か、配布元の変更）。"
                        "取り直すなら setup.sh を流し直す")
    return MATCHED


def read_json_or_none(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def files_match(base: Path, files: dict) -> bool:
    return all((base / f).is_file() and sha256_of(base / f) == s for f, s in files.items())


def fetch_e5(model_dir: Path, revision: str) -> dict:
    """e5 の tokenizer.json と int8 の ONNX を取り、SOURCE.json に記録する。取り済みで記録どおりなら取らない。"""
    src_file = model_dir / "SOURCE.json"
    old = read_json_or_none(src_file)
    if old and revision in (old.get("revision"), old.get("requested_revision")):
        files = old.get("files") or {}
        if old.get("onnx_local") in files and "tokenizer.json" in files and files_match(model_dir, files):
            print(f"e5：取得済み（{old['onnx_local']}、版 {str(old.get('revision'))[:12]}…）", flush=True)
            return old
    print(f"e5：{E5_REPO}@{revision[:12]}… を取得する", flush=True)
    info = api(f"https://huggingface.co/api/models/{E5_REPO}/revision/{revision}")
    sha = info.get("sha") or revision
    listing = [s["rfilename"] for s in info.get("siblings", [])]
    if "tokenizer.json" not in listing:
        raise PrepError(f"{E5_REPO}@{sha} に tokenizer.json が無い（ファイル {len(listing)} 個）")
    base = f"https://huggingface.co/{E5_REPO}/resolve/{sha}/"
    record = {"repo": E5_REPO, "revision": sha, "requested_revision": revision, "license": license_of(info),
              "files": {}, "verified": {}, "fetched_then_deleted": {}}

    def take(rel: str):
        dest = model_dir / rel
        known = KNOWN_SHA256.get(sha, {}).get(rel)
        if known and dest.is_file() and sha256_of(dest) == known:  # 既定の版で、前回取れていたファイルは使い回す
            print(f"  取得済み：{rel}", flush=True)
            s = known
        else:
            s, _ = get(base + rel, dest)
        record["files"][rel] = s
        record["verified"][rel] = check_known(sha, rel, s)
        print(f"  sha256：{rel} … {record['verified'][rel]}", flush=True)

    take("tokenizer.json")
    q = pick_int8(listing)
    if q:
        take(q)
        record["onnx_local"] = q
        record["quantization"] = "repo-provided int8"
    elif "onnx/model.onnx" in listing:
        fp32 = ["onnx/model.onnx"] + [f for f in listing if f.startswith("onnx/model.onnx_data")]  # 外部データ形式のときは .onnx_data も
        for rel in fp32:
            take(rel)
        from onnxruntime.quantization import QuantType, quantize_dynamic

        out_rel = "onnx/model_int8_local.onnx"
        quantize_dynamic(str(model_dir / "onnx/model.onnx"), str(model_dir / out_rel), weight_type=QuantType.QInt8)
        for rel in fp32:
            (model_dir / rel).unlink()
            record["fetched_then_deleted"][rel] = record["files"].pop(rel)
        record["files"][out_rel] = sha256_of(model_dir / out_rel)
        record["verified"][out_rel] = "手元で量子化（照合の対象外）"
        record["onnx_local"] = out_rel
        record["quantization"] = "local quantize_dynamic QInt8 from repo fp32 (fp32 deleted)"
    else:
        raise PrepError(f"{E5_REPO}@{sha} に ONNX が無い（onnx/ の下に無い）。別のモデルには切り替えずに止める")
    record["fetched_at"] = dt.datetime.now().isoformat(timespec="seconds")
    src_file.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"e5：{record['onnx_local']}（{record['quantization']}）、版 {sha[:12]}…、ライセンス {record['license']}", flush=True)
    return record


def fetch_spm(model_dir: Path, e5: dict) -> dict:
    """sentencepiece.bpe.model を取り、SPM-SOURCE.json に記録する。取り済みで記録どおりなら取らない。"""
    dest, rec_path = model_dir / SPM, model_dir / "SPM-SOURCE.json"
    rev = e5["revision"]
    old = read_json_or_none(rec_path)
    if old and dest.is_file() and old.get("sha256") == sha256_of(dest) and (old.get("repo") != E5_REPO or old.get("revision") == rev):
        print(f"sentencepiece：取得済み（{old.get('repo')}@{str(old.get('revision'))[:12]}…）", flush=True)
        return old
    tried = []
    candidates = [
        (E5_REPO, f"https://huggingface.co/api/models/{E5_REPO}/revision/{rev}", rev),
        (XLMR_REPO, f"https://huggingface.co/api/models/{XLMR_REPO}", None),
    ]
    for repo, api_url, fixed_rev in candidates:
        try:
            info = api(api_url)
            listing = {s.get("rfilename") for s in info.get("siblings", [])}
            if SPM not in listing:
                tried.append(f"{repo}: {SPM} が無い")
                continue
            use_rev = fixed_rev or info.get("sha") or "main"
            url = f"https://huggingface.co/{repo}/resolve/{use_rev}/{SPM}"
            sha, size = get(url, dest, min_bytes=SPM_MIN_BYTES)
            verified = check_known(use_rev, SPM, sha) if repo == E5_REPO else NOT_KNOWN
            print(f"  sha256：{SPM} … {verified}", flush=True)
            rec = {
                "repo": repo, "revision": use_rev, "url": url, "license": license_of(info),
                "sha256": sha, "bytes": size, "verified": verified,
                "fetched_at": dt.datetime.now().isoformat(timespec="seconds"),
                "tried": tried + [f"{repo}: 取得"],
                "note": "e5 の tokenizer.json と同じトークナイザかは、prep_model.py の compat 段の語彙照合で確かめる",
            }
            rec_path.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"sentencepiece：{repo}@{use_rev[:12]}…、{size} バイト、ライセンス {rec['license']}", flush=True)
            return rec
        except PrepError:
            raise
        except Exception as e:  # noqa: BLE001  次の取得元を試す
            tried.append(f"{repo}: 取得失敗（{type(e).__name__}: {e}）")
    raise PrepError("sentencepiece.bpe.model を取得できなかった：" + " / ".join(tried))


# ---------------------------------------------------------------- 派生物づくり（各段は別プロセス）

def lite_paths(model_dir: Path):
    lite = model_dir / "lite"
    return lite, lite / "tmp"


def source_info(model_dir: Path):
    src = json.loads((model_dir / "SOURCE.json").read_text(encoding="utf-8"))
    return model_dir / src["onnx_local"], src


def versions() -> dict:
    out = {}
    for name in ("numpy", "onnxruntime", "onnx", "sentencepiece", "tokenizers"):
        try:
            out[name] = md.version(name)
        except md.PackageNotFoundError:
            out[name] = None
    return out


def load_tokenizer(model_dir: Path):
    """基準の経路のトークナイザ（tokenizers＋tokenizer.json、最大512）。compat 段の較正と語彙照合だけで使う。"""
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(Path(model_dir) / "tokenizer.json"))
    if hasattr(tok, "compile"):
        # tokenizers >= 1.0: 設定は Tokenizer のプロパティ → compile() で不変の CompiledTokenizer を得て encode する
        from tokenizers import Truncation

        tok.truncation = Truncation(max_length=512)
        tok.padding = None  # パディングはしない（len(e.ids) を実トークン長のまま保つ）
        return tok.compile()
    # tokenizers 0.x: 旧 API
    tok.enable_truncation(max_length=512)
    tok.no_padding()
    return tok


def step_ext(model_dir: Path) -> dict:
    """元の .onnx（初期値を中に持つ約118MB）を、初期値を別ファイルに出した外部データ形式で保存し直す。"""
    import onnx

    orig, _ = source_info(model_dir)
    lite, tmp = lite_paths(model_dir)
    out, data = tmp / "e5.ext.onnx", tmp / "e5.ext.data"
    for p in (out, data):
        if p.exists():
            p.unlink()  # onnx は既存の外部データに追記するので、必ず消してから書く
    m = onnx.load(str(orig))
    init_names = {t.name for t in m.graph.initializer}
    info = {"inputs": [i.name for i in m.graph.input if i.name not in init_names],
            "outputs": [o.name for o in m.graph.output], "ir_version": m.ir_version,
            "opsets": {o.domain or "ai.onnx": o.version for o in m.opset_import}}
    cwd = os.getcwd()
    os.chdir(tmp)  # onnx は location の既存確認を作業ディレクトリ基準で行うので、出力先に移ってから保存する
    try:
        onnx.save_model(m, str(out), save_as_external_data=True, all_tensors_to_one_file=True,
                        location=data.name, size_threshold=1024)
    finally:
        os.chdir(cwd)
    del m
    info.update(model="tmp/" + out.name, data="tmp/" + data.name, data_bytes=data.stat().st_size)
    return {"ext": info}


def step_optimize(model_dir: Path) -> dict:
    """ORT にグラフ最適化をさせて保存する（初期値は外部データ形式）。検索時は最適化を切って読む。"""
    import onnxruntime as ort

    lite, tmp = lite_paths(model_dir)
    src = tmp / "e5.ext.onnx"
    if not src.exists():
        raise PrepError(f"{src.name} が無い（前の段が失敗）")
    out = lite / "e5.ext.opt.onnx"
    data_name = out.name[: -len(".onnx")] + ".data"
    data = lite / data_name
    for p in (out, data):
        if p.exists():
            p.unlink()
    # 外部データの書き先が「モデルの隣」でも「作業ディレクトリ」でも同じ場所になるよう、出力先に移ってから作る（この段専用のプロセス）
    os.chdir(lite)
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL  # 基準の経路の実行時と同じ水準
    so.optimized_model_filepath = str(out)
    so.add_session_config_entry("session.optimized_model_external_initializers_file_name", data_name)
    so.add_session_config_entry("session.optimized_model_external_initializers_min_size_in_bytes", "1024")
    so.intra_op_num_threads = min(4, os.cpu_count() or 1)
    so.enable_cpu_mem_arena = False
    t0 = time.time()
    sess = ort.InferenceSession(str(src), so, providers=["CPUExecutionProvider"])
    ins = [i.name for i in sess.get_inputs()]
    outs = [o.name for o in sess.get_outputs()]
    del sess
    if not out.exists():
        raise PrepError("ORT が最適化済みグラフを書かなかった")
    # 検索時と同じ条件（最適化なし）で読み直せるかをここで確かめる。読めなければ、最適化前のグラフで動かす
    so2 = ort.SessionOptions()
    so2.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    so2.intra_op_num_threads = 1
    so2.enable_cpu_mem_arena = False
    try:
        check = ort.InferenceSession(str(out), so2, providers=["CPUExecutionProvider"])
        del check
    except Exception as e:  # noqa: BLE001
        for p in (out, data):  # 使えない派生物は残さない（MANIFEST は最適化前のグラフを指す）
            if p.exists():
                p.unlink()
        raise PrepError(f"最適化済みグラフを最適化なしで読み直せない（{type(e).__name__}: {str(e)[:300]}）") from e
    return {"A": {"model": out.name, "data": data_name if data.exists() else None, "optimized": True,
                  "opt_level": "ORT_ENABLE_ALL", "inputs": ins, "outputs": outs,
                  "seconds": round(time.time() - t0, 2),
                  "bytes": out.stat().st_size + (data.stat().st_size if data.exists() else 0)}}


def step_compat(model_dir: Path) -> dict:
    """tok_compat.json を作る：spm の正規化の分類・書記素をつなぐ字の範囲を調べ、tokenizer.json を叩いて各設定を較正し、語彙を照合する。
    較正で設定を変えて SpmTokenizer を作り直すときは、読み込み済みの sentencepiece を使い回す（写しを何個も並べない）。"""
    import unicodedata

    import sentencepiece as spm

    import lite as L

    lite_dir, _ = lite_paths(model_dir)
    out_path = lite_dir / "tok_compat.json"
    sp = spm.SentencePieceProcessor(model_file=str(model_dir / L.SPM_FILE))
    n_pieces = sp.get_piece_size()

    # (1) 1字ずつの正規化の分類：spm に "a"+c+"b" を通し、"a b" と同じなら「空白に写る字」、"ab" と同じなら「消える字」
    base, spaced = sp.encode("ab"), sp.encode("a b")
    space, zero = [], []
    block = 1 << 15
    for start in range(1, 0x110000, block):
        cps = [cp for cp in range(start, min(start + block, 0x110000)) if not 0xD800 <= cp <= 0xDFFF]
        if not cps:
            continue
        res = sp.encode(["a" + chr(cp) + "b" for cp in cps])
        for cp, r in zip(cps, res):
            if r == spaced:
                space.append(cp)
            elif r == base:
                zero.append(cp)
    if 0x20 not in space:
        raise PrepError("spm の正規化で空白の判定ができない（' ' が空白に分類されない）")

    # (2) 書記素をつなぐ字（結合文字、半角の濁点・半濁点、ハングルの中声・終声）
    ranges = []
    for cp in range(0x110000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        if (unicodedata.category(chr(cp)) in ("Mn", "Me", "Mc") or cp in (0xFF9E, 0xFF9F)
                or 0x1160 <= cp <= 0x11FF or 0xD7B0 <= cp <= 0xD7FF):
            if ranges and cp == ranges[-1][1] + 1:
                ranges[-1][1] = cp
            else:
                ranges.append([cp, cp])

    compat = {
        "version": 1,
        "created_at": dt.datetime.now().isoformat(timespec="seconds"),
        "trailing_space_token": True,
        "grapheme_emulation": True,
        "split_specials": True,
        "specials": {"<s>": 0, "<pad>": 1, "</s>": 2, "<unk>": 3, "<mask>": n_pieces + 1},
        "space_chars": space,
        "zero_chars": zero,
        "blocker": zero[0] if zero else None,
        "ext_ranges": ranges,
        "spm": {"pieces": n_pieces, "unk_id": sp.unk_id(), "space_piece_id": sp.piece_to_id("\u2581")},
        "calibration": {"done": False},
    }
    calib = compat["calibration"]

    # (3) 較正：基準の経路（tokenizers＋tokenizer.json）を実際に叩いて各設定を決める
    try:
        hf = load_tokenizer(model_dir)
    except Exception as e:  # noqa: BLE001
        hf = None
        calib["note"] = f"tokenizer.json 経路を読めないので較正なし（{type(e).__name__}: {e}）。既定値のまま"
    if hf is not None:
        dec = hf.added_tokens if hasattr(hf, "added_tokens") else hf.get_added_tokens_decoder()
        sp_map = {t.content: int(i) for i, t in dec.items()}
        if sp_map:
            compat["specials"] = sp_map

        def hf_ids(t):
            return list(hf.encode(t).ids)

        groups = [
            # 末尾の空白（半角・全角・改行）
            ("trailing_space_token", ["passage: abc ", "passage: abc\u3000", "query: x\n", "passage: a b  "]),
            # 6バイト以上の書記素：半角ｶﾅ＋半角濁点（ｳﾄﾞﾝ、ﾗｲﾌｵｸﾄﾞｶｲﾄﾞｳﾃﾝ）と、分解形のかな（か＋結合濁点）
            ("grapheme_emulation", ["query: \uff73\uff84\uff9e\uff9d",
                                    "passage: \uff97\uff72\uff8c\uff75\uff78\uff84\uff9e\uff76\uff72\uff84\uff9e\uff73\uff83\uff9d",
                                    "query: \u304b\u3099\u304d\u3099"]),
            # 本文中の特殊トークンの文字列
            ("split_specials", ["passage: a <mask> b", "x<unk>y</s>", "<s>z <pad>"]),
        ]
        for key, probes in groups:
            want = [hf_ids(p) for p in probes]
            chosen = None
            for val in (compat[key], not compat[key]):
                st = L.SpmTokenizer(model_dir, compat=dict(compat, **{key: val}), processor=sp)
                if [st.encode(p) for p in probes] == want:
                    chosen = val
                    break
            calib[key] = {"matched": chosen is not None, "value": compat[key] if chosen is None else chosen}
            if chosen is not None:
                compat[key] = chosen
            else:
                st = L.SpmTokenizer(model_dir, compat=compat, processor=sp)
                calib[key]["examples"] = [{"text": p, "tokenizer_json": w, "spm": st.encode(p)}
                                          for p, w in zip(probes, want)]

        # 語彙の照合：spm の番号 i（3以上）と tokenizer.json の番号 i+1 が同じ文字列か（取得したモデルが同じトークナイザかの確認）
        mism, first = 0, []
        for i in range(3, n_pieces):
            a, b = sp.id_to_piece(i), hf.id_to_token(i + 1)
            if a != b:
                mism += 1
                if len(first) < 5:
                    first.append([i, a, b])
        calib["vocab"] = {"spm_pieces": n_pieces, "tokenizer_json_vocab": hf.get_vocab_size(),
                          "mismatch": mism, "first_mismatches": first, "mask_id": hf.token_to_id("<mask>")}
        calib["tokenizers_version"] = versions().get("tokenizers")
        calib["done"] = True
        if mism:
            raise PrepError(f"語彙が一致しない（{mism} 件、例 {first[:2]}）：取得した sentencepiece.bpe.model は "
                            "e5 の tokenizer.json と別物。SPM-SOURCE.json の取得元を確かめる")

    out_path.write_text(json.dumps(compat, ensure_ascii=False), encoding="utf-8")
    summary = {k: compat[k] for k in ("trailing_space_token", "grapheme_emulation", "split_specials", "specials", "blocker")}
    summary.update(space_chars=len(space), zero_chars=len(zero), ext_ranges=len(ranges), calibration=calib)
    return {"compat": summary}


def run_step(model_dir: Path, step: str):
    fns = {"ext": step_ext, "optimize-A": step_optimize, "compat": step_compat}
    _, tmp = lite_paths(model_dir)
    tmp.mkdir(parents=True, exist_ok=True)
    res = fns[step](model_dir)
    (tmp / f"step-{step}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


def run_child(model_dir: Path, step: str) -> dict:
    cmd = [sys.executable, str(Path(__file__).resolve()), "--out", str(model_dir), "--step", step]
    t0 = time.time()
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(cmd, stdout=fo, stderr=fe)
        _, status, ru = os.wait4(p.pid, 0)  # 子プロセスのピークRSS（ru_maxrss）を取るため wait4 で回収
        p.returncode = os.waitstatus_to_exitcode(status)
        fo.seek(0)
        fe.seek(0)
        out = fo.read().decode("utf-8", "replace")
        err = fe.read().decode("utf-8", "replace")
    if out.strip():
        print(out.rstrip())
    return {"rc": p.returncode, "peak_rss_mb": round(ru.ru_maxrss / 1024, 1),
            "seconds": round(time.time() - t0, 1), "stderr_tail": err[-1500:]}


def run_all(model_dir: Path, force: bool, keep_tmp: bool) -> int:
    lite, tmp = lite_paths(model_dir)
    lite.mkdir(parents=True, exist_ok=True)
    man_path = lite / "MANIFEST.json"
    orig, src = source_info(model_dir)
    spm_rec = read_json_or_none(model_dir / "SPM-SOURCE.json") or {}
    key = {"prep_version": PREP_VERSION, "source_sha256": (src.get("files") or {}).get(src["onnx_local"]),
           "spm_sha256": spm_rec.get("sha256"), "versions": versions()}
    if not force and man_path.exists():
        old = read_json_or_none(man_path) or {}
        if (old.get("complete") and old.get("key") == key and (lite / "ADOPTED.json").exists()
                and all((lite / f).exists() for f in old.get("files", []))):
            print("prep：既存の派生物を使う（入力と版が前回と同じ。作り直すときは --force）", flush=True)
            return 0
    if not (model_dir / SPM).exists():
        print(f"prep：{SPM} が無い（取得が済んでいない）", file=sys.stderr)
        return 2
    for name in DERIVED:  # 前回の派生物を片付けてから作る
        p = lite / name
        if p.exists():
            p.unlink()
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    steps, results = {}, {}
    for step in STEPS:
        r = run_child(model_dir, step)
        steps[step] = r
        if r["rc"] == 0:
            results.update(json.loads((tmp / f"step-{step}.json").read_text(encoding="utf-8")))
            print(f"prep：{step} ok（{r['seconds']}s、ピークRSS {r['peak_rss_mb']}MB）", flush=True)
        else:
            print(f"prep：{step} が失敗（終了コード {r['rc']}）\n{r['stderr_tail']}", file=sys.stderr)
            if step == "ext":
                break
            if step == "optimize-A":  # 書きかけの最適化済みグラフは残さない（最適化前のグラフで動かす）
                for suffix in (".onnx", ".data"):
                    p = lite / ("e5.ext.opt" + suffix)
                    if p.exists():
                        p.unlink()

    man = {"created_at": dt.datetime.now().isoformat(timespec="seconds"), "key": key, "steps": steps,
           "source_onnx": orig.relative_to(model_dir).as_posix(), "complete": False}
    files = []
    if "A" in results:
        man["A"] = results["A"]
    elif "ext" in results:  # 最適化済みの保存に失敗：元の形のまま、実行時に最適化をかける
        man["A"] = {"model": results["ext"]["model"], "data": results["ext"]["data"], "optimized": False}
    if "A" in man:
        files += [man["A"]["model"]] + ([man["A"]["data"]] if man["A"].get("data") else [])
    if "compat" in results:
        man["compat"] = results["compat"]
        files.append("tok_compat.json")
    if "ext" in results:
        man["original"] = {k: results["ext"][k] for k in ("inputs", "outputs", "ir_version", "opsets")}
    man["files"] = files
    man["complete"] = bool("A" in man and "compat" in results)
    need_tmp = man.get("A", {}).get("optimized") is False
    if not keep_tmp and not need_tmp:
        shutil.rmtree(tmp, ignore_errors=True)
        man["tmp_removed"] = True
    if man["complete"]:
        now = dt.datetime.now().isoformat(timespec="seconds")
        adopted = dict(ADOPTED, decided_at=now, build_batches_decided_at=now, written_by=f"prep_model.py（{PREP_VERSION}）")
        (lite / "ADOPTED.json").write_text(json.dumps(adopted, ensure_ascii=False, indent=1), encoding="utf-8")
    man_path.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    sizes = {f: round((lite / f).stat().st_size / 1e6, 1) for f in files if (lite / f).exists()}
    print(f"prep：{'完了' if man['complete'] else '未完'}　派生物(MB) {sizes}", flush=True)
    return 0 if man["complete"] else 3


def main():
    ap = argparse.ArgumentParser(description="muse-omoide-box のモデルを Hugging Face から取得し、派生物を作る（setup.sh から呼ぶ）")
    ap.add_argument("--out", default=str(HERE / "model" / "prep-work"), help="出力先（既定：このフォルダの model/prep-work）")
    ap.add_argument("--revision", default=E5_REVISION,
                    help=f"取得する e5 の版（既定 {E5_REVISION[:12]}…。変えると既知の sha256 との照合は効かない）")
    ap.add_argument("--force", action="store_true", help="派生物を作り直す（取得済みのファイルは記録どおりなら使い回す）")
    ap.add_argument("--keep-tmp", action="store_true", help="途中の作業ファイル（lite/tmp/）を残す")
    ap.add_argument("--step", choices=STEPS, help="1段だけ動かす（内部用）")
    a = ap.parse_args()
    model_dir = Path(a.out).expanduser().resolve()
    if a.step:
        try:
            run_step(model_dir, a.step)
        except PrepError as e:
            print(f"prep {a.step}：{e}", file=sys.stderr)
            sys.exit(3)
        return
    model_dir.mkdir(parents=True, exist_ok=True)
    try:
        e5 = fetch_e5(model_dir, a.revision)
        fetch_spm(model_dir, e5)
    except PrepError as e:
        stop(str(e), 2)
    except Exception as e:  # noqa: BLE001  ネットワーク・ディスクなど
        stop(f"取得に失敗（{type(e).__name__}: {e}）。ネットワークとディスクの空きを確かめて、setup.sh を流し直す"
             "（既定の版なら、取れたファイルは使い回す）", 2)
    sys.exit(run_all(model_dir, a.force, a.keep_tmp))


if __name__ == "__main__":
    main()
