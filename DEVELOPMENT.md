# 魂天道场 4.3.2 · 产品开发

**当前模型为 Satori 2.0。** 本文是产品的开发主文档。日常更新架构、产品决策、待办和本地交付状态。面向用户的说明见 [README](README.md)，模型来源、成绩与解释边界见[模型说明](MODEL_CARD.md)。

## 产品目标

让玩家在打牌和做题时及时复盘。新手能理解这一局准备做什么役，高手能比较不同选择牺牲的速度、打点和安全性。默认交互只需要完成麻将决策。

- 首屏展示各选项的相对权重。何切、全局与复盘统一按未舍入的 ΔQ 评级，阈值见 [决策评级](docs/STYLE_GUIDE.md)。「防守合理」独立展示，不改级。妙手给出明确肯定，本手点出值得比较的取舍，恶手说清损失。分数接近时避免夸大差别。
- 答题后按局面提供讲解，适合图示时配牌图。先讲手牌路线、听口或做役，再讲局面压力。速度数据只在能解释分歧时出现。
- 全局和牌谱使用同一套评价。全局只在本手或恶手时提供手动 500 盘模拟，沿用 `puzzle_id`（`live:` 前缀）与 `job_id`。何切具备公开局面记录时预跑 80 盘，答后可手动重跑 500 盘或取消，默认无需配置情景、输入点差或手动设定对手行为。
- 区分已知事实、读牌判断和模拟结果。主动见逃要交代立即和牌后的名次、振听代价和继续争顺位的机会。

## 4.3.2 目录与边界

| 目录 | 职责 |
| --- | --- |
| [backend/api](backend/api/) | FastAPI 路由、请求模型、牌局和导入任务管理 |
| [backend/engine](backend/engine/) | 游戏会话、合法行动、座位历史、局面及点数计算 |
| [backend/ai](backend/ai/) | Satori 模型包校验、可见观察编码、批量推理 |
| [backend/analysis](backend/analysis/) | 手牌路线、场况、风险、公开信息模拟和固定条件对照 |
| [backend/teaching](backend/teaching/) | 切牌与鸣牌讲解、牌图、即时反馈和回合总结 |
| [backend/puzzle](backend/puzzle/) | 题库、筛题、预热、示例的可见牌局过程 |
| [backend/replay](backend/replay/) | 牌谱解析、四家复盘、雀魂联动与本地存储 |
| [frontend](frontend/) | 前端界面和静态资源，服务地址仍为 `/static/` |
| [integrations](integrations/) | 可选雀魂赛后脚本，安装地址为 `/konten-dojo.user.js` |
| [models/satori-2.0](models/satori-2.0/) | 模型配置和发布清单，实际权重单独配套 |
| `data/replays/` | 用户原始牌谱、对局和本地索引，排除在 Git 外 |
| [docs](docs/)、[scripts](scripts/)、[tests](tests/) | 用户资料与示例、维护工具、自动化测试 |

产品只使用自己的 Python 环境和本地模型包。无需训练目录、教师、实验脚本或外部模型服务。发布时保持 Git 仓库与私有数据分离。禁止把用户牌谱、模型权重、虚拟环境和训练资料带入公开仓库。

## 启动与开发

双击 [启动魂天道场.bat](启动魂天道场.bat) 或在仓库根目录运行以下命令。服务默认仅监听 [127.0.0.1:8765](http://127.0.0.1:8765/)。

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m backend --open
```

入口见 [backend/__main__.py](backend/__main__.py)。使用包导入，不依赖根目录散落的 Python 脚本。命令行复盘与单巡对照分别运行 `python -m backend.replay.review_paipu --help`、`python -m backend.analysis.sim_turn --help`。

优先使用 CUDA FP32。当前笔记本建议 `SATORI_ENCODE_WORKERS=3`、`SATORI_CPU_THREADS=1`。可用 `SATORI_DEVICE=cpu` 切换计算设备，或用 `SATORI_NO_CUDAGRAPH=1` 关闭图加速。设备变化不改变模型。

## 模型与数据约定

应用版本定义在 [backend/__init__.py](backend/__init__.py)，模型版本和已接受的摘要定义在 [satori_identity.py](backend/ai/satori_identity.py)。两者分别维护。升级时放入完整模型包，检查版本、摘要、观察规格、合法动作空间和分项定义。加载失败停止启动。无权重下载、旧模型查找或回退。

何切导出使用 `konten-dojo-v3`。雀魂脚本独立使用版本 3.3，雀魂和天凤的评分响应都须通过 `model_tag`（Satori 2.0）校验。旧牌谱保留原始内容，选择「Satori 重评」后更新评价。旧题有完整过程时按当前模型重建。缺少可重放信息时不沿用旧分数。浏览器成绩按模型分开保存。

公开信息模拟只用玩家可见信息。固定牌山对照是独立的条件分析。不要用对手暗手解释当时的推荐。未立直对手的中后巡默听风险可能被低估，避免把读牌倾向写成事实。

## 实时出题和赛后联动

`POST /api/puzzle` 按场景、选项数和难度实时生成何切。公开信息模拟使用服务端保存的 `puzzle_id` 获取公开记录与合法动作。回归测试的局面与评分快照分别存放在 `tests/fixtures/events/` 和 `tests/fixtures/scores/`，产品不读取这些文件。

入门和进阶在合法候选中分别偏向清晰差异与接近的取舍。正五边形从顶端顺时针展示速度、牌形、打点、安全、综合余项。前四项和额外所选的切牌行分别显示 `p_deal_in_now`，推荐度条高 4px。点击候选只在本地更新图形与图例，讲解和公开信息模拟仍跟随作答。选中妙手时只模拟首选，其他评级用双条比较首选与所选的和牌率、放铳率，底部汇总局均收支。

何切、即时反馈和结算共用 `explain_discard`。按首选和作答对照手的顺序传入已有预测。面对立直或即时风险相差至少 3 个百分点时补充风险估计。同向听且进张相差不超过 2 枚时，若牌形优势至少 0.2 且超过余项差的绝对值，才提示牌形优势。余项优势至少 0.2 且超过其他四项绝对差之和时，说明综合因素。以上阈值只用于教学措辞，不影响评级。

雀魂 3.3 完整浮动复盘面板通过 `/api/review_all_seats` 获取四家评分和逐局恶手，天凤链接通过 `/api/paipu/import_url` 获取 `review`。何切、接管和错题集向 `/api/majsoul_import_job` 提交座位、巡目和 `paipu_id`，雀魂缓存过期时用完整 `content_b64` 重试。前端 `app.js` 读取 `?import_job=<id>`，取回任务后调用 `/api/majsoul_load_turn`。

## 本地验收与发布

```powershell
$env:DOJO_MODEL_TEST = "1"
& $python -m unittest discover
node --test tests/mahjong_terms.cjs tests/puzzle_grade.cjs tests/test_puzzle_export.cjs tests/userscript.cjs
node --check integrations/konten-dojo.user.js
```

只在临时牌谱库运行会写入的集成测试。浏览器流程使用独立测试端口，避免干扰玩家会话。改版时同步检查前端标题、缓存版本、联动脚本、启动器、官网和安装指南。Git 不含 `model.pt`，新安装需要单独配套模型包。

人工验收覆盖实时出题、难度和场景筛选、80 盘和 500 盘切换及取消、统一评级、五维对照切换与即铳概率的 2 个百分点显示阈值、非切牌时公开信息模拟铺满。用已结束的东风与半庄验证座位、离线后刷新、逐局复盘和错题集。再检查本地天凤导入、旧档重评、单巡何切与接管。

## 下一步

1. 优先优化分数接近的选择。聚焦听口与打点、中盘押退、鸣牌后能否成役，每题先解释最有价值的一处分歧。
2. 检查中后巡默听风险的表达。对照可见场况和实际结果，明确哪些判断只有弱证据。
3. 记录首次出题、提交后显示评分、展开模拟的耗时，减少重复编码与无效排队。继续维持玩家只需做麻将决策的操作量。
