"""muse-omoide-box の準備：用意済みのモデルの置き場（prep_model.py の出力など）から、memsearch が使う派生物を model/ に写す（setup.sh から呼ぶ）。

  python install_model.py --from <用意済みの置き場> --to model [--force] [--verify]
  python install_model.py --check --to model [--verify]   （写し済みかを確かめるだけ。写し済みなら終了コード 0、でなければ 1）

写すもの（写し元の lite/ADOPTED.json が指す経路の分だけ。prep_model.py が用意するのは A0）：
  sentencepiece.bpe.model、SOURCE.json、SPM-SOURCE.json、lite/MANIFEST.json、lite/ADOPTED.json、lite/tok_compat.json、
  経路 A：MANIFEST の A.model・A.data（e5.ext.opt.onnx・e5.ext.opt.data）／経路 B：B.model・B.data・表の .npy 3つ
確かめること：MANIFEST.json が完成（complete）、sentencepiece.bpe.model の sha256 が SPM-SOURCE.json と MANIFEST の記録に一致、
  経路 A の2ファイルの大きさの合計が MANIFEST の記録に一致、写した後の sha256 が写す前と一致。
記録：model/MODEL-LOCK.json（出所・版・各ファイルの大きさと sha256・写した日時）。
何度流してもよい：MODEL-LOCK.json があり、記録どおりの大きさのファイルが揃っていれば何もしない（写し元が無くても通る）。
  --force で写し直す、--verify で写したファイルの sha256 を記録と照らし直す。
写し元のファイルは読むだけで、動かさない・書き換えない。標準ライブラリだけを使う。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.metadata as md
import json
import os
import sys
from pathlib import Path

LOCK = "MODEL-LOCK.json"


def die(msg: str):
    print(f"停止（install_model）：{msg}", file=sys.stderr)
    sys.exit(2)


def read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        die(f"{p} が無い")
    except ValueError as e:
        die(f"{p} を JSON として読めない（{e}）")


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def copy_hashed(src: Path, dst: Path) -> dict:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part")
    h, n = hashlib.sha256(), 0
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        for b in iter(lambda: fi.read(1 << 20), b""):
            h.update(b)
            n += len(b)
            fo.write(b)
        fo.flush()
        os.fsync(fo.fileno())
    want, got = h.hexdigest(), sha256_of(tmp)
    if got != want:
        tmp.unlink()
        die(f"{dst.name} の写しが壊れた（写した後の sha256 が写す前と違う）。ディスクの空きと状態を確かめて流し直す")
    os.replace(tmp, dst)
    return {"bytes": n, "sha256": got}


def lock_ok(dst: Path, verify: bool):
    """戻り値：(写し済みとして使えるか, 理由)。"""
    p = dst / LOCK
    if not p.exists():
        return False, "MODEL-LOCK.json が無い"
    try:
        lock = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return False, "MODEL-LOCK.json を読めない"
    files = lock.get("files") or {}
    if not files:
        return False, "MODEL-LOCK.json にファイルの記録が無い"
    for f, x in files.items():
        q = dst / f
        if not q.exists():
            return False, f"{f} が無い"
        if q.stat().st_size != x.get("bytes"):
            return False, f"{f} の大きさが記録と違う"
        if verify and sha256_of(q) != x.get("sha256"):
            return False, f"{f} の sha256 が記録と違う"
    return True, f"経路 {lock.get('variant')}、{len(files)} ファイル、写した日時 {lock.get('copied_at')}"


def plan(src: Path):
    man = read_json(src / "lite" / "MANIFEST.json")
    if not man.get("complete"):
        die(f"{src / 'lite' / 'MANIFEST.json'} が未完（complete でない）。派生物づくり（prep_model.py）が途中で止まった可能性がある。"
            "setup.sh を MODEL_FORCE=1 で流し直す")
    adopted = read_json(src / "lite" / "ADOPTED.json")
    variant = adopted.get("variant")
    if variant not in ("A0", "A1", "B"):
        die(f"ADOPTED.json の経路 {variant!r} が分からない（A0／A1／B のはず）")
    mode = "B" if variant == "B" else "A"
    part = man.get(mode) or {}
    if not part.get("model"):
        die(f"MANIFEST.json に経路 {mode} の派生物の記録が無い")
    files = ["sentencepiece.bpe.model", "SOURCE.json", "SPM-SOURCE.json", "lite/MANIFEST.json", "lite/ADOPTED.json",
             "lite/tok_compat.json", f"lite/{part['model']}"]
    if part.get("data"):
        files.append(f"lite/{part['data']}")
    if mode == "B":
        t = man.get("table") or {}
        files += [f"lite/{t[k]}" for k in ("npy", "scale_npy", "zp_npy") if t.get(k)]
    return man, adopted, variant, mode, part, files


def main():
    ap = argparse.ArgumentParser(description="用意済みのモデルの置き場から muse-omoide-box の model/ へ、memsearch が使う派生物を写す")
    ap.add_argument("--from", dest="src", help="写し元（prep_model.py の出力など。読むだけ。--check のときは要らない）")
    ap.add_argument("--to", dest="dst", required=True, help="muse-omoide-box の model/")
    ap.add_argument("--force", action="store_true", help="写し済みでも写し直す")
    ap.add_argument("--verify", action="store_true", help="写し済みのファイルの sha256 を記録と照らし直す")
    ap.add_argument("--check", action="store_true", help="写し済みかを確かめるだけ（写し済みなら終了コード 0、でなければ 1。何も写さない）")
    a = ap.parse_args()
    dst = Path(a.dst).expanduser().resolve()
    if a.check:
        ok, why = lock_ok(dst, a.verify)
        print(f"model/ は用意済み（{why}）" if ok else f"model/ はまだ用意されていない（{why}）")
        sys.exit(0 if ok else 1)
    if not a.src:
        ap.error("--from が要る（--check のときだけ省ける）")
    src = Path(a.src).expanduser().resolve()

    if not a.force:
        ok, why = lock_ok(dst, a.verify)
        if ok:
            print(f"model/ は写し済み（{why}）。写し直すなら --force")
            return
        if (dst / LOCK).exists():
            print(f"model/ の写しが記録と合わない（{why}）。写し直す")
    if not src.is_dir():
        die(f"写し元 {src} が無い。setup.sh を MODEL_SRC なしで流すと、Hugging Face から取得して作り直す")

    man, adopted, variant, mode, part, files = plan(src)
    missing = [f for f in files if not (src / f).exists()]
    if missing:
        die("写し元に無いファイル：" + "、".join(missing) + "。setup.sh を MODEL_FORCE=1 で流し直す（派生物を作り直す）")

    spm_rec = read_json(src / "SPM-SOURCE.json")
    spm_sha = sha256_of(src / "sentencepiece.bpe.model")
    want_spm = {x for x in (spm_rec.get("sha256"), (man.get("key") or {}).get("spm_sha256")) if x}
    if not want_spm:
        die("sentencepiece.bpe.model の sha256 の記録が SPM-SOURCE.json にも MANIFEST.json にも無い")
    if want_spm != {spm_sha}:
        die(f"sentencepiece.bpe.model の sha256 {spm_sha[:12]}… が記録（SPM-SOURCE.json・MANIFEST.json）と合わない")
    if mode == "A" and part.get("bytes"):
        a_files = [f"lite/{part['model']}"] + ([f"lite/{part['data']}"] if part.get("data") else [])
        total = sum((src / f).stat().st_size for f in a_files)
        if total != part["bytes"]:
            die(f"経路 A の派生物の大きさ {total} バイトが MANIFEST.json の記録 {part['bytes']} バイトと違う。"
                "setup.sh を MODEL_FORCE=1 で流して派生物を作り直す")

    lock_p = dst / LOCK
    if lock_p.exists():
        lock_p.unlink()  # 写し終わるまで「写し済み」に見えないように（記録は最後に書く）
    copied = {}
    for f in files:
        copied[f] = copy_hashed(src / f, dst / f)
        print(f"  写した：{f}（{copied[f]['bytes'] / 1e6:.1f}MB）")

    src_rec = read_json(src / "SOURCE.json")
    key = man.get("key") or {}
    lock = {
        "copied_at": dt.datetime.now().isoformat(timespec="seconds"),
        "from": str(src),
        "variant": variant,
        "mode": mode,
        "build_batches": adopted.get("build_batches", "stage4"),
        "files": copied,
        "e5": {k: src_rec.get(k) for k in ("repo", "revision", "license", "onnx_local", "quantization")},
        "e5_source_sha256": key.get("source_sha256"),
        "spm": {k: spm_rec.get(k) for k in ("repo", "revision", "license", "url", "sha256")},
        "prep": {"prep_version": key.get("prep_version"), "versions": key.get("versions"),
                 "manifest_created_at": man.get("created_at"), "adopted_decided_at": adopted.get("decided_at"),
                 "build_batches_decided_at": adopted.get("build_batches_decided_at")},
        "note": ("prep_model.py が作った派生物（または用意済みの置き場にあった派生物）の写し。"
                 "最適化済みグラフは、作った onnxruntime の版と、作ったマシンの CPU 向け（ORT の NchwcTransformer の警告どおり）。"
                 "CPU や onnxruntime の版を変えて動かなくなったら、setup.sh を MODEL_FORCE=1 で流して作り直す。"),
    }
    lock_p.write_text(json.dumps(lock, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"model/ に写した：経路 {variant}、{len(copied)} ファイル、合計 {sum(x['bytes'] for x in copied.values()) / 1e6:.1f}MB"
          f"（記録：{lock_p}）")
    prep_ort = (key.get("versions") or {}).get("onnxruntime")
    try:
        ort_v = md.version("onnxruntime")
    except md.PackageNotFoundError:
        ort_v = None
    if prep_ort and ort_v and prep_ort != ort_v:
        print(f"注意：最適化済みグラフは onnxruntime {prep_ort} で作ったもの。入っているのは {ort_v}。"
              "動かなければ requirements.txt の版を戻すか、setup.sh を MODEL_FORCE=1 で流して作り直す")


if __name__ == "__main__":
    main()
