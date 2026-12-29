# Muse 思い出ボックス（muse-omoide-box）

**日本語** | [English](README.en.md) | [简体中文](README.zh-CN.md)

**Muse の記憶を軽く保ち、必要な時に意味で思い出すための道具です。**

使い込んだエージェントは、記憶が増えるほど重くなり、言い回しが少し違うだけで昔のことを思い出せなくなります。このキットは、その両方に手を打ちます。

- **思い出す**：Markdown の記憶フォルダを、言葉ではなく意味で探す。一覧から選んだ本文だけを読むので、ファイルを丸ごと開かずに済む
- **太らせない**：毎回読まれる `MEMORY.md` の大きさを検査する道具と、書き方の決まりのひな形

CPU だけで動き、常駐せず、有料の API は使いません。元のノートは書き換えません。

> 個人が作った非公式の道具です。Meta とは関係ありません。

## 向いている人

| あなたの状況 | おすすめ |
|---|---|
| Muse を使い込み、重くなってきた・昔のことを引けない | 全部 |
| 使い始めたばかり | [書き方の決まり](docs/ja/slim-memory.md)だけ。検索はノートが増えてからで十分 |
| ほかの AI エージェントを使っている | 考え方は使える。記憶フォルダの形が違えば手直しが要る |

## はじめる

**Muse に頼むだけです。** Muse の中で動くので、あなたのパソコンに準備は要りません。次の文をそのまま送ってください。

> https://github.com/wataly/muse-omoide-box を取得して、`docs/ja/for-agents.md` を読んで導入して。終わったら `templates/AGENTS-snippet.md` を読んで、手順どおりに案を見せて。私が承認するまで、AGENTS.md と MEMORY.md には書き込まないで。

後半が肝心です。**キットを入れただけでは、エージェントの動きは変わりません。** 決まりを `AGENTS.md` に足して、はじめて効きます。

<details>
<summary>コマンドで自分で入れる</summary>

Linux と Python 3 で動きます。必要な環境は[リファレンス](docs/ja/reference.md#動く環境)にあります。

```bash
bash setup.sh                                          # 準備（初回はモデルの取得がある）
.venv/bin/python memsearch.py build --memory ~/memory  # 索引を作る
.venv/bin/python memsearch.py search "質問文"           # 引く
```

自分のノートの前に、同梱の[架空のサンプル](docs/ja/reference.md#同梱のサンプルで試すexamplesmemory)で試せます。

</details>

## 使う

ふだんは Muse が使うので、覚えなくてかまいません。

| したいこと | コマンド |
|---|---|
| 候補を20件、短い一覧で見る | `.venv/bin/python memsearch.py search "質問文"` |
| 選んだ番号の本文を読む | `.venv/bin/python memsearch.py show 12 34` |
| ノートが増えたので索引を作り直す | `.venv/bin/python memsearch.py build` |
| 状態を見る | `.venv/bin/python memsearch.py info` |
| `MEMORY.md` の大きさを検査する | `python3 slim.py check ~/MEMORY.md` |
| 日付ノートの軽い写しを作る | `python3 slim.py view <ノート> -o <写し>` |

サンプルで引いた例です（抜粋）。古い記述には `⚠旧` が付き、今の記述の番号を示します。

```text
$ .venv/bin/python memsearch.py search "バジルの水やりは今どうしている？"
#19 topics/balcony-garden〔世話の決まり〕- バジルの水やりは毎朝2回。 ⚠旧→#22
#22 topics/balcony-garden〔世話の決まり〕- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ…
…
$ .venv/bin/python memsearch.py show 22
#22 topics/balcony-garden.md:12-12〔ベランダ菜園（サンプル） > 世話の決まり〕
- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ、土の表面が乾いているときにする。…
```

どれが答えかは道具が決めず、読み手が選びます。索引は自動では更新されません。

## どのくらい効くか

作者1人・1環境での実測です。**ほかの環境での再現は保証しません。**

| | 結果 |
|---|---|
| 言い換えた質問で、候補20件に正解が入っていた割合 | 83%（24問中20問） |
| 別に取り置いた質問で、正解が候補にあった割合 | 10問中6問 |
| 検索1回で読む量（1.0.0 → 1.1.0） | 約 3,100 → 1,070 トークン |
| 検索の時間・メモリ | 約1秒・124MB |
| 書き方を見直した後の `MEMORY.md` | 82KB → 23KB |
| 会話の履歴を消した直後の入力 | 106,693 → 92,420 トークン（−13%） |

測り方、標準の検索との比較、数字を読む時の注意は[実測と評価の方法](docs/ja/measurements.md)にあります。

## 詳しい説明

| 文書 | 中身 |
|---|---|
| [導入する Muse への指示](docs/ja/for-agents.md) | エージェントが読む手順 |
| [記憶を太らせないために](docs/ja/slim-memory.md) | 書き方の決まりと `slim.py` |
| [AGENTS.md に足す決まりのひな形](templates/AGENTS-snippet.md) | そのまま貼れる文面 |
| [リファレンス](docs/ja/reference.md) | コマンド、辞書、出力、終了コード、困ったとき、モデルの出所 |
| [実測と評価の方法](docs/ja/measurements.md) | 数字の条件と測り方 |
| [変更履歴](CHANGELOG.md) | 版ごとの変更と、上げ方 |

## 注意

`index/` には、ノートの本文がそのまま入ります。人に渡したり、リポジトリに入れたりしないでください（`.gitignore` の対象にしてあります）。

## ライセンスと保守

MIT License（`LICENSE` を参照）。

これは作者の環境で動いている道具の、ある時点での切り出しです。**保守は約束しません。** 役目を終えたらアーカイブします。フォークして自分の環境に合わせるのが、想定している使われ方です。
