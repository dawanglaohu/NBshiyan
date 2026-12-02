# M7-T1 访客媒体与 3D 终验

## 验收口径

选定母版取 [selected-media-release.json](../../brand-media/static/selected-media-release.json)。网页城市场景的发布副本取已落地的 SEO-6 和 CITY-STILL-WEBP，POST-LAUNCH-P3 已撤下两个公开 GIF URL。当前网页保留 MP4 播过后的画面和播放位置，响应式 WebP 用于首次播放前、减少动态默认态和播放失败。选定 GIF、同尺寸 PNG 和 M1 时序证据保存在归档路径。

| 证据 | 覆盖范围 |
| --- | --- |
| [访客浏览器回归](../../../e2e/visitor-media-integration.spec.ts) | 三种视口、双语入口、真实 GLB、拖动与复位、询盘预选和媒体网络响应 |
| [发布副本哈希](runtime-media.json) | 两档城市场景 MP4、两档静帧 WebP、六档公司图稿 WebP 和原提交 |
| [来源与帧校验](verify-sources.py) | 选定母版、桌面原件、GIF 对序、JPG 海报、实际制作和公司图稿 |
| [实测数据](evidence.json) | 每个视口的响应 SHA、页面几何、相机读数、标签页可见性、录屏文件哈希与 CI 收集差异 |

## 浏览器实测

| 入口 | Hero | 城市场景 | 结果 |
| --- | --- | --- | --- |
| 英文首页，1920×1080 | v3 1080p | 2000 MP4 和 WebP | 导航进入目录，鼠标拖转及缩放后复位，询盘预选瓦楞盒 |
| 俄文首页，1440×900 | v3 1080p | 1384 MP4 和 WebP | 导航进入目录，鼠标拖转及缩放后复位，询盘预选瓦楞盒 |
| 俄文首页，390×844 | v3 720p | 1384 MP4 和 WebP | 展开移动菜单进入目录，触屏拖转及缩放后复位，询盘预选瓦楞盒 |

- **E-21**　Hero 的两档 MP4 与选定清单 SHA-256 一致，实际静音行内播放。Hero 海报通过 Next 图片优化器请求，优化响应的画面与 JPG 母版匹配并各有 SHA。减少动态时首屏保留海报，两个视频均在显式播放前维持零 MP4 请求。浏览器未请求旧参考附件或 GIF。
- **E-24**　滑出视区使场景暂停，返回时保留手动暂停选择。独立 Windows Chrome 真切换标签页，Hero 与城市场景均从 `visible` 进入 `hidden` 并暂停，恢复后各保留手动暂停的原播放位置。Playwright 的默认焦点模拟已在这组 Chrome 运行关闭。
- **E-104**　实际取得瓦楞盒 GLB 文件并完成渲染。三种视口均有实际相机距离、方位角及极角变化，复位后全部回到初始值。确认模型完整、控件位于模型下方，三个规格和询盘入口可滚动正常到达。URL 与表单摘要对应 `corrugated-boxes`。三种视口的首页、目录和询盘页横向溢出均为 0。
- 三份浏览 GIF 各 12 秒。[英文 1920](https://github.com/dawanglaohu/NBshiyan/blob/e846da6477490a8862c67c2b87efc0f5a0de3309/visitor-en-1920.gif?raw=true)、[俄文 1440](https://github.com/dawanglaohu/NBshiyan/blob/e846da6477490a8862c67c2b87efc0f5a0de3309/visitor-ru-1440.gif?raw=true)、[俄文 390](https://github.com/dawanglaohu/NBshiyan/blob/e846da6477490a8862c67c2b87efc0f5a0de3309/visitor-ru-390.gif?raw=true)。截图来自独立浏览器上下文访问本任务 standalone，展示海报、场景、模型初始态、拖转和缩放、复位及询盘预选。文件大小和 SHA-256 见实测数据，三个远端文件均已按该记录复核。

## 选定文件与逐帧复核

- 两个归档 GIF 各解码 361 帧。按顺序拼接的 RGB SHA-256 与 M1-T6 证据逐值一致。逐帧起点、持续时间与桌面历史 GIF 一致，总长 30.080 秒，循环值 0。主版是 1384×720，预览版是 960×500。主版暂停 PNG 与选择清单、封存文件逐字节相同，解码为 1384×720。1737×905 工业静图有独立角色和哈希。
- 主 GIF 的工厂字标区域在 361 帧 RGB 解码中保持一致。飞艇字标随完整飞艇平移，横向相邻帧最大变化 1 像素，首尾偏移同为 0。对照 12 个包含首尾与运动极值的画面，飞艇和工厂均保留 PackJoyU，未见残留旧标、重现漏标或循环跳变。工业 PNG 的飞艇和工厂位置也核对了选定裁图。
- 两个网页 MP4 实际各解码 361 帧和 30.080 秒，不含音轨。全帧缩至 346×180 与主 GIF 同序对照，最大平均 RGB 差分别为 4.5532 和 4.4457（8 位通道）。帧起点最大相差 6.648 毫秒。两档 WebP 和 MP4 首帧均核对了画面。逐字节校验引用已落地提交中的具体文件。
- 两档选定 Hero v3 均为 735 帧、60fps，容器时长 12.288 秒。1080p 第 734 帧位于 12.233 秒，按制作记录重编码所得 JPG 与发布海报逐字节一致。
- 桌面 JPG、GIF、原视频及参考 PDF 均以原有文件重算 SHA-256，与登记吻合。旧附件只用于出处及时间线核对。

## 实际制作与公司图稿

| 边界 | 核验 |
| --- | --- |
| E-29 工业静图 | 选定输入、字标参考图、prompt、输出 SHA 和 image_gen 的实际返回文件名相符。用户确认记录指向选定 PNG 和主 GIF。 |
| E-29 工业动画与视频 | 工业 GIF 制作记录指向选定 PNG 和原时间线，工具为 OpenCV/Pillow。Hero v3 用现场原视频和现用 master 做 OpenCV/Pillow 平面合成，经 WSL FFmpeg 输出两档。操作和输出均有记录，媒体制作没有 Dot 调用。 |
| E-111 可编辑源和事实 | M1-T9 的 Dot 父会话、Inkscape 1.4 操作记录及八张截图的 SHA 已核对。SVG 含导入的八条正式字标路径和独立可编辑标题。5000×5800 PNG 为导出母版。五项公司文案与己方确认记录逐项匹配。工业场景和包装插画是概念示意。 |
| E-111 网页消费 | M1-T5 的六个 WebP 文件按母版复导核对。英俄首页根据视口加载裁切 WebP，保留语言对应 alt。英文 about 宽屏使用整幅版本，390px 使用裁切版本，俄文 about 使用裁切版本。 |

## 复跑

```powershell
python -B docs/acceptance/visitor-media/verify-sources.py --originals-dir <本地原件目录>
```

Next 15 standalone 产物与专用 PostgreSQL 17 按测试策略启动。浏览器回归使用仓库 Playwright 入口。

```bash
node scripts/export-company-plate.mjs --check
pnpm test:e2e e2e/visitor-media-integration.spec.ts
```

## 测试结果

- standalone 构建、类型检查、站点 lint、目标 spec ESLint、36 条媒体/公司/模型单测和 14 条公司制作测试通过。
- 新增 Playwright 4/4，上游 `home-media`、`model-accessibility`、`company-content` 28/28，均零跳过。真实标签页和本地原件核验通过。公司六档 WebP 按发布脚本复导字节相同。
- 历史 `docs/brand-media/static` 测试集运行 42 条，unittest 报告 32 个失败、4 个错误。素材、业务代码和该测试集与主干一致。主要失败是历史 SiteHeader 哈希和已撤下的公开 GIF。另有一项依赖已不存在的 M1-T3 planning 目录。
- 在实测的六份 Playwright 收集报告上执行当前 A3 的原始断言，退出 1。断言期望 289/258，实测 293/262。

## 契约与待修门禁

- 04、17、19 节按 SEO-6、CITY-STILL-WEBP、POST-LAUNCH-P3 核现行 MP4/WebP，独立保留 M1 原件、归档母版和逐帧核验要求。
- M1 的旧入口依赖当时的发布目录。当前 `verify-media-integrity.py` 和 `verify_company_visuals.py --verify-originals` 因公开 GIF URL 已撤下而退出。旧 `verify-static-media.py --originals-root` 先在历史 SiteHeader 源哈希停止。新版终验引用上述原记录并直接读封存件和真实响应。旧命令和对应断言已列入 M7-T1 的修复范围。
- A3 固定验证 `all=289`、`main=258`。四条新增常规用例使实际收集变为 `293/262`，五段并集完整且互斥。工作流已列入有效路径。PR #596 的 required E2E 在收集断言退出，仍需同步计数、执行记录与四条具名结果。


## 自行裁决

| 冲突 | 候选 | 采纳 |
| --- | --- | --- |
| 现行工业媒体与任务文字 | A 核已发布的网页副本及归档母版，登记文档补丁。B 维持网页 GIF 条款未完成，等待审查选择恢复 GIF 或修订。 | Jev 1.14.0 选 A，低置信，`spec_change=yes`。网页及归档的核验口径已同步到 04、17、19 节。 |
| A3 固定收集计数 | A 保留常规注册用例并指出必过门禁缺口。B 独立手动入口。C 仅交上游回归和未跟踪探针。 | Jev 1.14.0 选 A，低置信。四条用例均由默认配置收集。工作流属于有效路径，当前计数门禁待修。 |

完整裁决行及模型版本见 [实测数据](evidence.json) 的 `decisions`。
