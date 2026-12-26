# PackJoyU（保乐优）外贸品牌展示站

PackJoyU 通过 3D 产品展示和在线人工客服接待海外客户。需求见 `docs/PRD.md`。

## 协作约定
- `main` 受保护，各角色在 `feat/<模块>` 分支开发，通过 PR 合并
- 提交信息：`feat|fix|docs|chore(模块): 说明`

## 在线咨询

英文和俄文联系页分别位于 /en/contact 和 /ru/contact。访客可直接发送消息，邮箱选填。需要填写规格和数量时可展开邮件报价表单。

ADMIN 和 SALES 登录后打开「在线客服」（/admin/inquiries），选择客户并回复。Enter 发送，Shift+Enter 换行。从「历史询盘」查看邮件和原始记录。服务停用聊天时，联系页自动展开报价表单。

## 开发文档与交接台

新检出在仓库根目录用 PowerShell 执行以下命令。需要 Node.js、Python 3 和具备仓库读取权限的 GitHub CLI。使用项目内的 3.11.3 工具，保留 Next.js 动态目录、历史事项和技能目录的适配。

```powershell
$docs = 'docs/PackJoyU-开发文档'
$run = "$docs/_run/run.js"
node $run install_project.py $docs --root .
if ($LASTEXITCODE) { throw '安装交接工具失败' }
node $run maintain_docs.py $docs refresh-runtime --transaction ("refresh-" + [guid]::NewGuid().ToString('N'))
if ($LASTEXITCODE) { throw '核验 GitHub 状态失败' }
node $run maintain_docs.py $docs build --mode formal --transaction ("build-" + [guid]::NewGuid().ToString('N'))
```

打开 [离线阅读器](docs/PackJoyU-开发文档/index.html) 搜索章节，或进入「任务交接台」和「遗留事项」。[知识库总索引](docs/PackJoyU-开发文档/_MOC.md) 汇总了模块、任务和边界。运行快照及阅读器数据由每个检出单独生成。仓库内的 [交接手册](docs/PackJoyU-开发文档/_run/handoff-manual.md) 说明分支、复核、批次收口和冲突处理。
