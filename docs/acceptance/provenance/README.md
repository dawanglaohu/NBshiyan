# M7-T8 恢复来源核对

**7 个候选中，3 个未见缺项，4 个仍有阻断。** 核对基线为 `1fdbbd3afa6e318a811063cb8f9da9a5338619c7`，GitHub 查询与扫描在 2026-12-05 12:50 UTC 完成。完整 SHA、逐项时间、检查作业、批准查询和阻断记录见[只读证据清单](evidence.json)。

| 恢复来源 | S1 HEAD → GitHub HEAD | 检查成功数 | 必需安全批准 | 扫描命中路径数¹ | 本次核对 |
| --- | --- | ---: | --- | ---: | --- |
| [#386 SEO 内容草稿](https://github.com/dawanglaohu/NBshiyan/pull/386) | `df58d08c` 一致 | 3/3 | 未触发 | 0 | 未见缺项 |
| [#387 JSON-LD URL](https://github.com/dawanglaohu/NBshiyan/pull/387) | `b8b49902` 一致 | 3/3 | 未触发 | 0 | 未见缺项 |
| [#388 后台绑定入口](https://github.com/dawanglaohu/NBshiyan/pull/388) | `222016a4` 一致 | 3/3 | 未触发 | 6 | 测试路径命中凭据特征，待核实 |
| [#389 IndexNow](https://github.com/dawanglaohu/NBshiyan/pull/389) | `aff2f8d9` 一致 | 3/3 | 未触发 | 0 | 未见缺项 |
| [#390 翻译源资料归档](https://github.com/dawanglaohu/NBshiyan/pull/390) | `362c0c14` → `34562490` | 3/3 | 未触发 | 0 | 来源 HEAD 不符 |
| [#391 语言发布接线](https://github.com/dawanglaohu/NBshiyan/pull/391) | `a6fcbbd8` → `9ebf3c95` | 2/3 | 缺失，0 条评审 | 0 | 来源 HEAD 不符，安全门禁失败 |
| [#392 Sanity 签名](https://github.com/dawanglaohu/NBshiyan/pull/392) | `2422c7b8` → `ff4411b9` | 2/6 | 缺失，3 条均为 COMMENTED | 5 | 来源 HEAD 不符，安全门禁失败，凭据特征命中待核实 |

¹ 按每个比较中的不同路径计数。本轮 PR 差异与实际合入差异命中相同路径，表内各计一次。凭据特征命中保留为阻断，测试或模板的目录名称不足以确认其中的值可公开。

## 来源与批准

[S1 快照](../../PackJoyU-开发文档/_run/publication-status.json)登记了仓库、PR、head 分支及 SHA、base 分支名。七个 PR 的 base 分支名均为 `main`。清单中的 `base` 是 GitHub 给该 PR 返回的 base SHA，`revision` 是本轮工作树的主干基线。每项均核对主干第一父链上的合并提交、第二父提交与 PR HEAD，并用 `reuseWitness` 链接到基线中仍可归因于该候选提交的具体文件。#390 对应历史翻译归档。

批准按候选 PR 的 base 上生效的安全工作流及 GitHub 分页文件清单的当前路径判定。重命名在 GitHub 计一项，旧路径和新路径都需与本地扫描清单对齐。#391、#392 各触及两条敏感路径，须由指定 App 对该 HEAD 提交有效的 `APPROVED`。每条记录附工作流、PR 检查和分页评审入口。主干后来移除了该 App 的工作流，旧 HEAD 的失败检查和缺失批准仍保留。此次核对的范围止于仓库复用证据，生产部署状态未经核验。[工作流退役记录](https://github.com/dawanglaohu/NBshiyan/commit/82f74bccf586cd31a52f690dbcc1391847e59b6a)

## 发布副本与 Git 差异

- 实际遍历 `public/`，包括隐藏、未跟踪及被忽略的文件，再与基线 Git 树核对。实扫 105 个文件，缺失 0，额外 0，规则命中 0。[网页媒体清单](../visitor-media/runtime-media.json)中的 10 个发布副本均匹配 SHA-256。同一路径若有多条记录，每条单独核对摘要，重复路径本身也记为阻断。
- 每个候选分别扫描 PR 共同祖先到 HEAD、合并第一父提交到合并结果这两个范围。覆盖变更路径两端的完整 Git blob，包括删除内容和二进制文件。扫描凭据字面量及已知令牌格式、含凭据的连接串、私钥、备份路径、数据库转储及压缩容器标记。发现容器、特殊文件或未解析的 LFS 指针时保留阻断。
- 证据仅保存目录类别、路径 SHA-256 与规则名称。通过相应 PR 的 `filesUrl` 加 `#diff-<pathId>` 可定位文件。相同内容可出现在差异两端，命中数不代表新增或有效凭据数。仓库外的受保护备份未用作扫描输入。

## 复跑

在具有完整 Git 历史且已登录 GitHub CLI 的仓库检出中运行。默认核对 `origin/main`；复核本次发布副本时，工作树的 `public/` 应与所选基线一致。GitHub 状态始终实时读取。

```sh
git fetch origin main
python -B docs/acceptance/provenance/audit.py --revision origin/main
python -B -m unittest discover -v -s docs/acceptance/provenance -p "test_*.py"
```

核对入口输出 JSON；`--output <文件>` 保存同一份清单。退出码 `0` 表示本次证据齐全且无命中，`2` 表示清单含未满足项，`1` 表示无法生成清单。
