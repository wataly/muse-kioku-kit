#!/usr/bin/env python3
"""muse-omoide-box：エージェントが毎回読むファイルと、日付ノートの読み込みを軽くする小さな道具。標準ライブラリだけで動く。

  python3 slim.py check ~/MEMORY.md [ほかのファイル …] [--soft 22000] [--hard 24576] [--item 400]
  python3 slim.py view  ~/memory/2030-04-02.md [-o 写し.md]

check：大きさと、長すぎる項目を知らせる。ファイルは直さない（何を外へ移すかは、読み手が決める）。
       --soft・--hard は1ファイルごとの上限（バイト）、--item は1項目の上限（字）。
view ：行頭が「- claim:」「- sources:」の行（自動の抽出が付ける識別番号や出所）を除いた写しを出す。原本は変えない。
終了コード：0 問題なし、1 check で --hard を超えたファイルがある、2 読めない・書けない・写しが空になる（原本を読むこと）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from memidx import BULLET, HEADING, strip_noise  # noqa: E402  標準ライブラリだけを読む


def fail(msg: str):
    print(f"停止：{msg}", file=sys.stderr)
    sys.exit(2)


def read(path: str) -> str:
    p = Path(path).expanduser()
    try:
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        fail(f"読めない（{p}）：{e}")


def items(text: str):
    """字下げの無い箇条書き1項目（続きの字下げ行を含む）を、(行番号, 見出し, 字数) で返す。"""
    head, cur, code = "", None, False
    for i, line in enumerate(text.split("\n"), 1):
        if line.strip().startswith("```"):
            code = not code
        m = None if code else HEADING.match(line)
        b = None if code else BULLET.match(line)
        if m or (b and not b.group(1)) or (cur and line.strip() and line[:1] not in (" ", "\t")):
            if cur:
                yield tuple(cur)
            cur = None
        if m:
            head = m.group(2).strip()
        elif b and not b.group(1):
            cur = [i, head, len(line)]
        elif cur and line.strip():
            cur[2] += len(line.strip())
    if cur:
        yield tuple(cur)


def cmd_check(a) -> int:
    if not 0 < a.soft <= a.hard or a.item < 1:
        fail("--soft は 1 以上かつ --hard 以下、--item は 1 以上にする")
    total, over = 0, False
    for f in a.files:
        text = read(f)
        size = len(text.encode("utf-8"))
        total += size
        state = "上限を超えた" if size > a.hard else "目安を超えた。今のうちに、急がない項目を外へ移す" if size > a.soft else "OK"
        over |= size > a.hard
        print(f"{f}：{size:,} バイト（目安 {a.soft:,}・上限 {a.hard:,}）{state}")
        for line, head, n in sorted(items(text), key=lambda x: -x[2]):
            if n > a.item:
                print(f"  {line} 行目〔{head[:40]}〕{n} 字（1項目の目安 {a.item} 字）")
    if len(a.files) > 1:
        print(f"合計：{total:,} バイト")
    return 1 if over else 0


def cmd_view(a) -> int:
    text = read(a.file)
    out = strip_noise(text)
    if not out.strip():
        fail("写しが空になる。原本を読むこと")
    if not a.out:
        sys.stdout.write(out)
        return 0
    dst, src = Path(a.out).expanduser(), Path(a.file).expanduser()
    if dst.exists() and dst.samefile(src):
        fail("写しの置き場が原本と同じ")
    try:
        dst.write_text(out, encoding="utf-8")
    except OSError as e:
        fail(f"書けない（{dst}）：{e}")
    print(f"{len(text.encode()):,} → {len(out.encode()):,} バイト：{dst}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="毎回読むファイルの大きさの検査と、日付ノートの軽い写し")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="大きさと長すぎる項目を知らせる（直さない）")
    c.add_argument("files", nargs="+")
    c.add_argument("--soft", type=int, default=22000, help="1ファイルの目安（バイト、既定 22000）")
    c.add_argument("--hard", type=int, default=24576, help="1ファイルの上限（バイト、既定 24576）")
    c.add_argument("--item", type=int, default=400, help="1項目の目安（字、既定 400）")
    v = sub.add_parser("view", help="claim・sources の行を除いた写しを出す（原本は変えない）")
    v.add_argument("file")
    v.add_argument("-o", "--out", help="写しの置き場（省くと標準出力）")
    a = ap.parse_args(argv)
    return {"check": cmd_check, "view": cmd_view}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
