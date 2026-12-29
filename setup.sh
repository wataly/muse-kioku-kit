#!/usr/bin/env bash
# muse-omoide-box の準備（何度流してもよい）：
#   venv → 実行時の依存（版固定）→ モデルの用意 → 状態の表示
#   モデルの用意：model/ が用意済みなら何もしない。無ければ Hugging Face から intfloat/multilingual-e5-small（MIT）を取得し、
#   派生物を作って（prep_model.py）、model/ に写す（install_model.py）。作業フォルダ model/prep-work（取得した元のモデル・
#   作業用の venv を含む）は、写し終えたら消す。
#
#   使い方: bash setup.sh
#   環境変数：PYTHON=<python>      … venv を作る Python（既定 python3。依存の版固定は Python 3.12 で確かめた）
#            MODEL_FORCE=1         … model/ を作り直す（取得と派生物づくりからやり直す）
#            MODEL_SRC=<置き場>    … 取得・派生物づくりをせず、用意済みの置き場（別の環境の prep_model.py の出力など）から写す
#            MODEL_REVISION=<版>   … 取得する e5 の版（既定は prep_model.py に固定した版。変えると既知の sha256 との照合は効かない）
#            FORCE=1               … 派生物づくりの前の MemAvailable の確認を飛ばす
#            MIN_AVAILABLE_MB=<n>  … その下限（既定 800。派生物づくりは数百MB を使う）
# 外に出るのは pip の取得（PyPI）と、モデルの取得（Hugging Face）だけ。個人の情報は送らない。常駐・定期実行は作らない。
# 取得した wheel は ~/.cache/pip に残さない（--no-cache-dir）。索引は作らない（次に `.venv/bin/python memsearch.py build`）。
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
PREP_DIR="model/prep-work"

make_venv() {  # $1：venv の場所
  if [ ! -x "$1/bin/python" ]; then
    if ! command -v "$PY" >/dev/null 2>&1; then
      echo "停止（setup）：$PY が無い（PYTHON=<python> で指定できる）" >&2
      exit 2
    fi
    if ! "$PY" -m venv "$1"; then
      echo "停止（setup）：venv を作れない（python3-venv が入っているか確かめる）。作りかけの $1/ は消してから流し直す" >&2
      exit 2
    fi
  fi
}

pip_install() {  # $1：venv の場所、$2：requirements のファイル
  if ! "$1/bin/pip" install -q --disable-pip-version-check --no-cache-dir -r "$2"; then
    echo "停止（setup）：依存の導入（pip install -r $2）に失敗。上の pip の出力を見る（ネットワーク・ディスクの空き・Python の版）" >&2
    exit 2
  fi
}

make_venv .venv
pip_install .venv requirements.txt

if [ -n "${MODEL_SRC:-}" ]; then
  # 用意済みの置き場から写す（取得・派生物づくりはしない）
  install_args=(--from "$MODEL_SRC" --to model)
  if [ "${MODEL_FORCE:-0}" = "1" ]; then install_args+=(--force); fi
  .venv/bin/python install_model.py "${install_args[@]}"
elif [ "${MODEL_FORCE:-0}" != "1" ] && .venv/bin/python install_model.py --check --to model; then
  :  # 用意済み（install_model.py が状態を1行で出す）
else
  if [ "${FORCE:-0}" != "1" ] && [ -r /proc/meminfo ]; then
    avail_mb=$(awk '/^MemAvailable:/ {print int($2/1024)}' /proc/meminfo)
    min_mb="${MIN_AVAILABLE_MB:-800}"
    if [ -n "$avail_mb" ] && [ "$avail_mb" -lt "$min_mb" ]; then
      echo "停止（setup）：MemAvailable ${avail_mb}MB < 下限 ${min_mb}MB。派生物づくりは数百MB を使うので、余裕のある時間帯に流し直す（FORCE=1 で確認を飛ばせる）" >&2
      exit 4
    fi
  fi
  mkdir -p "$PREP_DIR"
  make_venv "$PREP_DIR/.venv"
  pip_install "$PREP_DIR/.venv" requirements-prep.txt
  prep_args=(--out "$PREP_DIR")
  if [ -n "${MODEL_REVISION:-}" ]; then prep_args+=(--revision "$MODEL_REVISION"); fi
  if [ "${MODEL_FORCE:-0}" = "1" ]; then prep_args+=(--force); fi
  "$PREP_DIR/.venv/bin/python" prep_model.py "${prep_args[@]}"
  install_args=(--from "$PREP_DIR" --to model)
  if [ "${MODEL_FORCE:-0}" = "1" ]; then install_args+=(--force); fi
  .venv/bin/python install_model.py "${install_args[@]}"
  rm -rf "$PREP_DIR"
  echo "作業フォルダ $PREP_DIR を消した（取得した元のモデル・作業用の venv を含む。作り直すときは MODEL_FORCE=1 で取得からやり直す）"
fi

.venv/bin/python memsearch.py info
