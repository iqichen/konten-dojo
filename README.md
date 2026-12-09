# <img src="docs/logo.svg" width="26" align="absmiddle" alt="魂天道场" /> 魂天道场 (Konten Dojo) `v3.8.3`

本地日麻决策训练、1v3 人机对弈与雀魂/天凤赛后复盘工作台（基于 Mortal-S42）。

> 零基础安装指引：[**UP主的B站安装视频教程（后半段）**](https://www.bilibili.com/video/BV1L1Cuz1EJL/) ｜ [**保姆级图文教程（从安装 Python 开始）**](docs/GUIDE.md) ｜ [**官网主页**](https://iqichen.github.io/konten-dojo/)
>
> **UP主推荐**：如已安装本地 AI 工具（如 Codex / Claude Code / DeepSeek Harness / Antigravity 等），直接把本仓库地址交给本地 AI 自动完成部署与排错最省心。

> **v3.8.3 更新摘要**：**段位评定梯度重构**——将段位线由拥挤的 `60/68/74/80/95` 调整为均匀拉开的 **`48 雀杰 / 60 雀豪 / 70 雀圣 / 82 魂天 / 94 魂天·极`**（每段间隔 `10–12` 分，与 Q 值杠杆加权操作分精准匹配）。

---

## 安装与启动

### 0. 前置环境（已安装 Python 3.10–3.12 与 Git 可跳过）
- **Python 3.12**：前往 [python.org/downloads](https://www.python.org/downloads/release/python-31210/) 下载 Windows 64-bit 安装包，安装时勾选 **`Add python.exe to PATH`**；或在 PowerShell 运行 `winget install Python.Python.3.12`（*注：Python 3.13+ 缺少 `riichi` 预编译包，请优先使用 3.12*）。
- **Git**：前往 [git-scm.com](https://git-scm.com/downloads/win) 默认安装，或运行 `winget install Git.Git`。
- *安装完成后关闭并重新打开 PowerShell，再执行下方一键部署命令。*

### 1. 一键部署（Windows PowerShell，全程国内镜像，无需梯子与 Rust 编译器）

- **CPU 版（无独显 / AMD 显卡通用）**
  ```powershell
  git clone https://ghfast.top/https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/python.exe -m pip install https://ghfast.top/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl; ./.venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```

- **GPU 版（NVIDIA 独显 10× 加速；RTX 50 系可将 `cu128` 换为 `cu130`）**
  ```powershell
  git clone https://ghfast.top/https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/python.exe -m pip install https://ghfast.top/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl; ./.venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple; ./.venv/Scripts/python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```
  *(默认全程走国内镜像：`ghfast.top` + 清华源 + `hf-mirror.com`；若使用 Python 3.11 请把命令中的 `cp312` 改为 `cp311`。如一键命令中途报错，建议改按 [**保姆级图文教程**](docs/GUIDE.md) 逐条运行，更容易定位具体卡在哪一步。)*

### 2. 启动与自动更新
- 双击 [`启动魂天道场.bat`](启动魂天道场.bat) 自动检查更新（断网 5 秒跳过，不阻塞启动）并打开 `http://127.0.0.1:8765`。
- 仓库自带桌面快捷方式图标 [`static/icon.ico`](static/icon.ico)；默认加载 `weights/s42-inference.pth`，可设环境变量 `MORTAL_DEVICE=cpu` 强制走 CPU。

### 3. 雀魂复盘油猴脚本（当前 `v2.9.1`，支持自动更新）
1. 浏览器安装 [Tampermonkey（篡改猴）](https://www.tampermonkey.net/)，进入扩展程序管理页 → 点开篡改猴 **「详细信息」** → 勾选开启 **「允许用户脚本」**（旧版 Chrome/Edge 为开启右上角「开发者模式」）。
2. 点击 [**一键安装 / 更新至 v2.9.1（国内镜像）**](https://ghfast.top/https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js) ｜ [**本地直装（需已启动道场）**](http://127.0.0.1:8765/konten-dojo.user.js) ｜ [GitHub 原站](https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)（或手动导入 [`scripts/konten-dojo.user.js`](scripts/konten-dojo.user.js)）。
3. 复盘时需保持本地 `启动魂天道场.bat` 运行。

---

## 核心板块

全屏 `100vh` 双栏布局：左侧为 `1180×880` 等比缩放牌桌，右侧竖栏顶部通过 **「何切 ｜ 全局 ｜ 牌谱」** 三档滑动开关一键切换。

### 1. 何切（高难决策训练）
![何切](docs/puzzle.png)

- **场景与题型**：支持 **综合随机 / 牌效何切 / 鸣牌判断 / 立直抉择 / 无现避铳 / 南四决胜** 6 大场景，以及 **4 选 1 / 2 选 1 / 自由切** 3 种题型（自由切完全无选项提示）。
- **推演与接管**：作答后展示 Mortal 排序、精确进张及蒙特卡洛残局推演（GPU 自动 80/100 盘、CPU 40/50 盘，前 20 盘渐进秒出），并支持一键发起 **500 盘精算**（CPU 为 200 盘）收窄误差带。右下角悬浮胶囊支持 **←（上一题） / 存局 / 接管 / 500盘精算 / 看暗牌 / 下一题 →**。
- **段位评定**：收拢至顶部近 10 题凹槽色条胶囊（点击下拉展开五维细分），与全局共用 **雀杰以下 → 魂天·极** 实时段位体系（满 10 题解锁，近 50 题滑动窗口）。

### 2. 全局（1v3 人机对弈）
![全局](docs/play.png)

- **对局配置**：支持南风场 / 东风场，三家 AI 难度（魂天 / 雀圣 / 雀豪 / 雀杰）独立可调；顶部同步收拢近 10 手色条胶囊，点击查看实时段位与本场数据。
- **对局辅助**：5 色牌背切换、悬停手牌全局同牌高亮、立直现物安牌标注、进张预览、可折叠 Mortal Top-5 建议、局末操作分/运气分与最大差异手复盘。
- **悬浮操作**：右下角悬浮胶囊支持 **悔棋**（同牌山无损撤回）、**存局**、**看暗牌**（实时上帝视角与点炮红叉）、一键 **转何切**（将当前争议巡直接送入何切推演）与 **开新局**。

### 3. 牌谱 & 雀魂实时复盘（油猴脚本 `v2.9.1`）
![雀魂实时复盘](docs/review.png)

- **统一牌谱管理**：右侧切至 **牌谱** 即可统一管理本地 `replays/{majsoul,puzzles,plays}/` 全部记录（按 **全部 / 雀魂 / 天凤 / 何切 / 全局** 独立筛选，高密度单行展示；右下角悬浮胶囊支持 **导出 / 导入 / 清理模式**，亦支持全屏拖拽 JSON）。
- **雀魂赛后复盘**：在雀魂打开任意已结束的历史牌谱，脚本自动计算四家操作分（含大局观微调）与 6 档过程运气分，并自动按 `uuid` 去重归档到本地 `replays/majsoul/`。
- **错题集与平行世界接管**：在油猴「详细复盘」或道场「牌谱」中，可一键点 **错题(N)** 将本场全部恶手（`Q ≥ 1.0`）导入何切连刷，也可对任意单巡点 **何切** 或 **接管**（支持 **原牌山** 与 **新牌山** 一键切换重打）。
- *合规声明：油猴脚本纯被动监听历史牌谱回放，仅供赛后复盘学习，绝不介入任何实时对局。*
- *命令行工具*：仓库另附 `review_paipu.py`（终端逐局复盘）与 `sim_turn.py`（单巡 500 盘同牌山蒙特卡洛验算）。

---

## 版本更新记录

- **v3.8.3**：重构段位评定梯度——将 `scoreToRankMeta()` 从拥挤的 `60 / 68 / 74 / 80 / 95` 调整为均匀的 **`48 (雀杰) / 60 (雀豪) / 70 (雀圣) / 82 (魂天) / 94 (魂天·极)`**，拉开雀杰与魂天区间至 34 分，与杠杆加权操作分分布精确对齐。
- **v3.8.2**：修复复盘导入何切时“实战打法不在前 4 选就无法复盘对比”的问题——`build_puzzle_from_replay` / `_finalize_puzzle_obj` 自动匹配并保底追加实战一手（覆盖雀魂、天凤、本地牌谱与实战导题），同步运行 Q 值评估与 500 盘蒙特卡洛精算并在解析区标出 **`实战`** 徽标；油猴脚本同步升级至 **`v3.2`**（透传 `actual_idx`，搭配 `v3.1` 全新无加减分「运势 × 结局」四字评价标签矩阵）。
- **v3.8.1**：优化操作分体系——统一前端 [table.js](static/js/table.js) 与后端 `Q_BAD_MIN = 1.00` 恶手阈值，前后端共用 `decision_leverage_weight()` 对决策杠杆加权防止明显跳过稀释操作分，并移除 `compute_macro_play_bonus` 结果加减分让操作分 100% 锚定 Mortal 决策质量；油猴脚本同步升级至 **`v3.0`**（WS 帧零拷贝直通、Protobuf Wrapper/RPC 类型缓存、全局事件委托消除重绘监听器开销，拆分模块化面板逻辑）。
- **v3.8**：重构局运气分引擎 `compute_kyoku_luck` 为 **2 维度通用模型**（资源运气 35% + 预期兑现偏差 65%，全局均值校准至 `66 平常`），以无特例通用规则统一量化起手向听/宝牌/有效进张、听牌真实剩枚与成和预期差、王牌山损耗偏差、放铳/被自摸的赢家余枚稀缺度加权惩罚，以及无现硬顶生还奖励。
- **v3.7.3**：修复全局模式在自家切牌后与「继续下一局」时后台同步提前执行下家/亲家首打、导致前端跳过出牌间隔延迟的问题，确保全部 AI 动作严格按顶部设定节奏步进；油猴脚本已同步升级至 **`v2.9.1`**（单列合并防遮挡、固定吸底主次按钮条、顶栏 `164×12px` 玻璃胶囊透明度条、默认 `90%` 透明度与 `100vh` 详情自适应展开）。
- **v3.7.2**：全局顶部工具栏新增 **AI 出牌间隔** 步进调节器（默认 `1.0s`，支持点击上下箭头或滚轮按 `0.2s` 在 `0.2s–3.0s` 间微调并自动记忆）；本地服务新增 `/konten-dojo.user.js` 直装路由并升级文档为「国内镜像 / 本地直装 / GitHub 原站」三通道，彻底解决国内安装油猴卡转圈问题；油猴脚本同步升级至 **`v2.7.1`**，详细复盘中的吃/碰/杠恶手直接标明具体牌面（如 **`吃 4筒`**、**`碰 8万`**，悬停查看完整面子组合）。
- **v3.7.1**：全局实战终局全面接入与油猴/天凤同源的 **四家深度复盘流水线**——新增 `dojo_mjai` 统一格式与 `POST /api/review_current_play` 接口，终局弹窗即时弹出并异步生成四家操作分/运气分/恶手数、自动归档至牌谱库「全局」分类，支持一键 **`错题本 (N)`** 导入何切连刷以及在牌谱库展开四家恶手逐手 **何切 / 接管**。
- **v3.7**：何切原「立直攻防」升级为 **无现避铳** 专项训练（精准筛选对手立直或 ≥2 副露听牌、自家未听牌、0 共同现物且手牌含真实非振听炮牌的攻防局）；何切与全局全面上线 **看暗牌** 上帝视角透视，点击原位翻开三家真实手牌并用半透明对角红叉高亮自家点炮牌（切题/走步自动关闭防剧透）；后端将 `compute_ron_tiles` 沉降至 `board_utils.py` 并加装无听牌零克隆快路径，前端抽取 `deakaPai` / `syncRevealHandsBtn` 共享组件；油猴脚本同步升级至 `v2.7`（单活跃牌谱下拉切换 + 底部满宽四键栏）。
- **v3.6**：何切新增显式 **500 盘精算**（纯 CPU 自动 200 盘）按钮，支持常规题与牌谱存档题的全选项分批推演、实时进度刷新、误差带自适应收窄（`±500 → ±350 → ±200`）以及一键取消/切题即时中止；全面重构「何切 / 全局 / 牌谱」三页签右侧栏布局——取消冗余底部通栏与常驻段位大卡片，统一为「顶部紧凑配置 + 等明度同心凹槽近 10 题/手下拉段位胶囊 + 右下角 34px 零跳动吸底悬浮动作胶囊」，大幅释放解析区高度；牌谱栏拆出独立 **雀魂 / 天凤** 分类，升级极简高密度单行列表与悬浮 **清理模式**；同步抽取前端共享组件并清理约 155 行废弃 CSS。
- **v3.5**：右侧「牌谱」栏新增 **粘贴天凤 / 雀魂牌谱链接一键复盘**（天凤 `.mjlog` 免登录直拉算分，支持无明文牌山合成以完整打通 **错题 / 何切 / 接管**；雀魂链接一键打开回放由油猴 `v2.5` 自动抓谱归档）；何切与全局「Mortal 建议」将立直展开为具体的 **`立直·切 X`** 独立选项，4 选 1 切牌巡外挂未入围的立直/暗杠/加杠/自摸动作（不占 4 切牌坑位，支持 `5/6`、`E/F` 快捷键），全站操作标签统一标明具体类型与牌面（`吃/碰/暗杠/加杠/大明杠/自摸/荣和`）；牌桌对手铭牌升级为自家视角 **实时顺位与点差**；统一何切推演误差带为 `±500`（GPU/CPU 一致），修复加杠叠牌渲染、一炮双响放铳率超 100% 及牌谱库读档报错；服务端新增 JS/CSS `no-cache` 与版本号自动注入，安装命令默认切至国内镜像 `ghfast.top` + `python -m pip`，并补充 UP 主 B 站安装视频教程。
- **v3.4**：集中修复核心稳定性与跨浏览器兼容性——修复何切抽题前 3 巡提前读取 `at_turn` 导致的牌河异常、修复牌谱复盘一炮双响 / 三响后位和牌者误判「跳过」及被荣和/碰杠截断的吃碰误判；油猴脚本 `v2.3` 修复 Edge 跨 realm `ArrayBuffer/Blob` 捕获失效并显式声明 `@connect 127.0.0.1 / localhost`，配合后端 CORS 与 `Access-Control-Allow-Private-Network` 实现 `GM_xmlhttpRequest` 失败自动回退页面 `fetch` 直连；纯 CPU 复盘时自动暂停后台何切预热并将算分超时放宽至 300 秒；将自动更新拆出为独立 `auto_update.py`（10 分钟冷却 + 3 秒超时）并将 GPU CUDA Graph 预编译移至后台线程显著加快启动，修复 `启动魂天道场.bat` 字符解析与乱码，并补全 `docs/GUIDE.md` 终端打开与篡改猴安装防坑步骤。
- **v3.3**：全面代码梳理与专业竞技风统一（新增 `docs/STYLE_GUIDE.md`；Web 端与油猴脚本 `v2.1` 全去彩色 Emoji，统一「何切 / 全局 / 牌谱」词表；拆出 `static/js/app.js` 并清理 155 行旧顶栏死样式）。
- **v3.2**：取消顶部横栏，重构为左右双栏通顶 `100vh` 布局；左侧牌桌自适应撑满绿绒四边（牌河 `44×59.5px`、中心框 `284×240px`、手牌 `70px`）；右侧栏顶部改为「何切 / 全局 / 牌谱」3 档滑动开关与外置标签下拉，底部固定高频操作条并新增全局一键「转何切」；GPU 推演盘数自动翻倍至 `100 / 80 / 80` 盘（±350 误差带），CPU 保持 `50 / 40 / 40` 盘。
- **v3.1**：上线右侧竖框统一牌谱管理与纯英文目录 `replays/{majsoul,puzzles,plays}/` + `index.json` 轻量索引（雀魂复盘自动去重归档）；Mortal 残局推演升级两段式渐进秒出、明显恶手轻算与错题集下一题后台预热。
- **v3.0**：打通雀魂复盘一键导入道场全链路（油猴 `v2.0` 新增错题集与单巡导入，底层通过 136 张明文 `wall` 统一引擎，支持原牌山 / 新牌山切换接管）；牌桌重构为固定逻辑画布 + `ResizeObserver` 等比缩放，前端零构建模块化拆分；校准 5 场景巡数区间并升级南四决胜 6 套点差模板。
- **v2.5**：何切升级 6 大实战场景分类并新增「自由切」；启动脚本更名为 `启动魂天道场.bat`，新增 `static/icon.ico` 与零基础教程 `docs/GUIDE.md`。
- **v2.5**：启动脚本支持 5 秒超时安全自动更新；油猴脚本接入原生 `@updateURL` 自动更新；修复副露与岭上摸牌巡数偏差。
- **v2.3**：修复雀魂杠宝牌、赤 5 加杠、抢杠与流局点数细节（684 视角 0 误差）；油猴脚本纯 WebSocket 精准锁定本人视角并支持 4 人切换与 8 方向缩放。
- **v2.2**：油猴上线 0 延迟左侧手风琴复盘抽屉，恶手阈值统一为 `Q ≥ 1.00`，全项目徽标统一为鎏金「王」字牌 SVG，清理旧 PIL 依赖。
- **v2.1**：重构雀魂复盘油猴脚本为紧凑 5 列战报表、右上角原位折叠与 `Alt+M` 快捷键、本地离线检测与刷新重连条，清理 300+ 行冗余代码。
- **v2.0**：打通雀魂油猴复盘脚本全链路与后端四家评分接口，统一本地牌谱归档命名规范。
- **v1.9**：重构 5 维度「过程运气分 v2」与整场 `√N` 波动还原，升级 6 档 15 分制评级（天选 - 天谴），并为操作分引入 `±6` 分大局观微调徽章。
- **v1.8**：支持雀魂 JSON、天凤 JSON 与 `.mjlog/.xml` 外部牌谱自动识别本家视角复盘，新增 `review_paipu.py` 与 `sim_turn.py`（500 盘同牌山蒙特卡洛验算）。
- **v1.7**：修正副露鸣牌横置来源位、结算表里宝牌发光与无役和牌提示；选项按手牌自然顺序排列，全站动作按钮统一为和风朱印方印风格。
- **v1.6**：何切升级拟真半庄多场况抽题（40% 东场 / 45% 南 1–3 / 15% 南 4 决胜），新增手牌悬停全局同牌高亮（赤 5 互通）。
- **v1.5**：重构牌桌 5 枚宝牌槽位与四向对称副露排版，牌背选择器移至左下角，通过 720p–1080p 满河 3 副露 0 碰撞压测。
- **v1.4**：何切新增上一题回看近 20 题，全局新增同牌山无损悔棋，修复摸切白板双重压暗问题。
- **v1.3**：统一两模式妙手 / 本手 / 恶手判定与段位评定体系，升级基于 Q 差结构的抽题机制。
- **v1.2**：统一两模式顶部实时段位卡片并置顶，重构前后端热路径（推演并行世界、数字预筛抽题、O(1) 查表加速）。

---

> 全站术语与界面规范：[**STYLE_GUIDE.md**](docs/STYLE_GUIDE.md)
