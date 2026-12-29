# Muse 回忆盒（muse-omoide-box）

[日本語](README.md) | [English](README.en.md) | **简体中文**

**让 Muse 的记忆保持轻量，并在需要时按含义回想的工具。**

智能体用得越久，记忆就越多、越重；而且只要说法稍有不同，就想不起以前的事。这个工具包针对的正是这两个问题。

- **回想**：在 Markdown 记忆文件夹中按含义而不是按字面查找。只读从列表中选中的正文，不必打开整个文件
- **不膨胀**：检查每次都会读取的 `MEMORY.md` 大小的工具，以及写法规则的模板

只用 CPU 运行，不常驻，不使用付费 API，也不会改写原有的笔记。

> 这是个人制作的非官方工具，与 Meta 无关。

工具的提示信息为日文，检索使用多语言模型。

## 适合谁

| 你的情况 | 建议 |
|---|---|
| 长期使用 Muse，变重了，或想不起以前的事 | 全部使用 |
| 刚开始使用 | 只用[写法规则](docs/zh-CN/slim-memory.md)，等笔记多了再用检索 |
| 使用其他 AI 智能体 | 思路可以借鉴；如果记忆文件夹结构不同，需要自行调整 |

## 开始使用

**只需告诉你的 Muse。** 它在 Muse 内部运行，你的电脑不需要做任何准备。把下面这段话原样发给它：

> 获取 https://github.com/wataly/muse-omoide-box，阅读 `docs/zh-CN/for-agents.md` 并完成安装。然后阅读 `templates/AGENTS-snippet.zh-CN.md`，按步骤给我看方案。在我同意之前，不要写入 AGENTS.md 和 MEMORY.md。

后半句很关键。**仅仅安装工具包并不会改变智能体的行为。** 把规则加入 `AGENTS.md` 之后才会生效。

<details>
<summary>用命令自己安装</summary>

在 Linux 和 Python 3 上运行。所需环境见[参考手册](docs/zh-CN/reference.md#运行环境)。

```bash
bash setup.sh                                          # 准备（首次会下载模型）
.venv/bin/python memsearch.py build --memory ~/memory  # 建立索引
.venv/bin/python memsearch.py search "你的问题"         # 检索
```

在用自己的笔记之前，可以先用附带的[虚构示例](docs/zh-CN/reference.md#用附带的示例试用examplesmemory)试一试。

</details>

## 使用

平时由 Muse 来执行，不需要记住。

| 想做的事 | 命令 |
|---|---|
| 以简短列表查看 20 个候选 | `.venv/bin/python memsearch.py search "你的问题"` |
| 阅读所选编号的正文 | `.venv/bin/python memsearch.py show 12 34` |
| 笔记增加后重建索引 | `.venv/bin/python memsearch.py build` |
| 查看状态 | `.venv/bin/python memsearch.py info` |
| 检查 `MEMORY.md` 的大小 | `python3 slim.py check ~/MEMORY.md` |
| 生成日期笔记的轻量副本 | `python3 slim.py view <笔记> -o <副本>` |

下面是用示例笔记检索的结果（节选），问题是“现在怎么给罗勒浇水”。过时的记述带有 `⚠旧` 标记，并给出现行记述的编号。

```text
$ .venv/bin/python memsearch.py search "バジルの水やりは今どうしている？"
#19 topics/balcony-garden〔世話の決まり〕- バジルの水やりは毎朝2回。 ⚠旧→#22
#22 topics/balcony-garden〔世話の決まり〕- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ…
…
$ .venv/bin/python memsearch.py show 22
#22 topics/balcony-garden.md:12-12〔ベランダ菜園（サンプル） > 世話の決まり〕
- 訂正（2030-04-20）：「バジルの水やりは毎朝2回」を置き換え。水やりは朝に1回だけ、土の表面が乾いているときにする。…
```

哪一条是答案由读者来选，工具不做决定。索引不会自动更新。

## 效果如何

以下是作者 1 人、1 个环境的实测，**不保证能在其他环境中复现。**

| | 结果 |
|---|---|
| 改述的问题中，20 个候选里含有正确答案的比例 | 83%（24 题中 20 题） |
| 留出题中，候选里含有正确答案的数量 | 10 题中 6 题 |
| 每次检索的阅读量（1.0.0 → 1.1.0） | 约 3,100 → 1,070 token |
| 检索时间与内存 | 约 1 秒、124MB |
| 调整写法后的 `MEMORY.md` | 82KB → 23KB |
| 清除对话历史后的首次输入 | 106,693 → 92,420 token（−13%） |

测量方法、与自带检索的比较，以及解读数字时的注意事项，见[实测与评测方法](docs/zh-CN/measurements.md)。

## 详细文档

| 文档 | 内容 |
|---|---|
| [给负责安装的 Muse 的指示](docs/zh-CN/for-agents.md) | 供智能体阅读的步骤 |
| [如何避免记忆膨胀](docs/zh-CN/slim-memory.md) | 写法规则与 `slim.py` |
| [添加到 AGENTS.md 的规则模板](templates/AGENTS-snippet.zh-CN.md) | 可以直接粘贴的文字 |
| [参考手册](docs/zh-CN/reference.md) | 命令、词条表、输出、退出码、故障排查、模型来源 |
| [实测与评测方法](docs/zh-CN/measurements.md) | 数字的条件与测量方法 |
| [更新记录](CHANGELOG.zh-CN.md) | 各版本的变化与升级方法 |

## 注意

`index/` 中包含笔记的全文。请不要交给他人，也不要提交到仓库（已列入 `.gitignore`）。

## 许可证与维护

MIT License（参见 `LICENSE`）。

这是作者环境中正在运行的工具在某个时间点的切片。**不承诺维护。** 完成使命后会归档。设想的使用方式是 fork 后改造以适应自己的环境。
