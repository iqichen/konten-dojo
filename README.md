# 🀄 魂天道场 `v1.8` · 推荐更新

> **🆕 当前版本：v1.8**
> 新增 **雀魂 JSON / 天凤 JSON / 天凤 `.mjlog` 牌谱一键复盘出图**：右上角「导入牌谱」或直接拖入牌谱文件即可自动识别本家视角、调用 Mortal-S42 计算每局**操作分与运气分**并弹出高清暗夜电竞风战报长图（支持一键保存 PNG）；同步新增独立命令行脚本 `review_paipu.py` 与 500 盘同牌山配对蒙特卡洛验算脚本 `sim_turn.py`。已有本地仓库可直接 `git pull` 一键升级。

基于开源日麻 AI **[Mortal-S42](https://huggingface.co/haor/Mortal-S42) (v4)** 与 Rust 引擎 **`riichienv` / `riichi (libriichi v4)`** 构建的本地日麻训练台，提供 **「⚡ 一念之间」高难决策训练** 与 **「⚔️ 实战练习」1v3 完整对局**。同一套代码自动兼容 **CPU** 与 **NVIDIA GPU（纯 BF16 CUDA Graph + 多线程 Rust v4 并行编码）**。

## ⚡ 一键部署命令

以下为 Windows PowerShell 一键整合命令（Python 3.10–3.12 通用，**无需安装 Rust 编译器**，也可直接发给 AI 编程助手代为部署）：

- **CPU 版（无独显通用）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; .\.venv\Scripts\pip.exe install -r requirements.txt; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://huggingface.co/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```

- **GPU 版（NVIDIA 独显 10×+ 加速；RTX 50 系显卡可将 `cu128` 换为 `cu130`）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; .\.venv\Scripts\pip.exe install -r requirements.txt; .\.venv\Scripts\pip.exe install torch --index-url https://download.pytorch.org/whl/cu128; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://huggingface.co/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```

> **启动**：双击 [`start_mortal.bat`](start_mortal.bat)（或执行 `.\.venv\Scripts\python.exe server.py --open`），浏览器自动打开 `http://127.0.0.1:8765`。
>
> *说明：默认使用 Apache-2.0 开源社区版权重 [`haor/Mortal-S42`](https://huggingface.co/haor/Mortal-S42)（高段位雀魂 + 天凤凤桌混合训练，`weights/s42-inference.pth`）；可通过 `MORTAL_DEVICE=cpu` 强制走 CPU 模式。*

## 📸 界面预览

### ⚡ 一念之间（天凤风宽屏牌桌 · 王座战力 · Mortal-S42 残局推演）
![一念之间](docs/puzzle.png)

### ⚔️ 实战练习（1v3 对局 · 实时段位 · 立直现物安牌）
![实战练习](docs/play.png)

### 📊 雀魂 / 天凤牌谱一键复盘战报（操作分 + 运气分 · 逐局恶手一图看完）
![牌谱复盘战报](docs/review.png)

## ✨ 核心功能

- **⚡ 一念之间**：实时抽取 **初盘 / 中盘 / 残局** 的 **2 选 1 / 4 选 1 / 6 选 2** 高难抉择局；右侧栏一体化答题并在揭晓后原地展开纯本地 **Mortal-S42** 蒙特卡洛残局推演（收支、和率、铳率、打点、预期役种）与 0ms 精确进张，支持一键 **「🀄 亲手打」** 接管牌山打完本局。
- **🀄 经典日麻牌桌体验**：标准四方贴边 6 枚一行牌河、立直宣言牌横置与 1000 点立直棒、摸切灰显 / 手切亮白、鸣牌横置与暗杠盖牌、实时 14 张精确向听，并内置 **红 / 绿 / 黄 / 蓝 / 黑** 5 色素面双菱暗印牌背一键切换。
- **📊 统一段位评定**：两模式共用同一套实时段位评定体系（**雀杰 - 魂天·极**），实时追踪 **妙手率 / 恶手率** 与近 10 题/手状态；满 10 题/手解锁段位（答题满 50 题后按近 50 题滑动窗口滚动）。
- **⚔️ 实战练习**：1v3 完整半庄/东风战，三家 AI 难度（魂天 / 雀圣 / 雀豪 / 雀杰）随时独立切换，配备顶部实时段位卡、可折叠的牌效进张预览、立直现物安牌高亮、局末最大失误复盘与满血 Mortal-S42 建议。
- **📥/📂 统一牌局存档 & 外部牌谱复盘**：右上角「导入牌谱」或拖拽自动识别三类文件——本网页难题/存档 JSON（复刻或读档续打）、**雀魂 JSON**、**天凤 JSON / `.mjlog`**（自动以本家视角跑 Mortal-S42 并直接弹窗展示高清 PNG 复盘战报）。
- **🧪 命令行复盘 & 500 盘蒙特卡洛验算**：提供 `review_paipu.py`（雀魂/天凤牌谱直接出图）与 `sim_turn.py`（对任意局/巡争议切牌跑 500 组同牌山配对模拟与 `t` 检验，支持 `expert / master / saint / konten` AI 档位）。

## 📋 版本更新记录

- **v1.8**
  - 📊 **支持导入雀魂 & 天凤牌谱一键出图**：右上角「导入牌谱」与全局拖拽自动识别雀魂 JSON、天凤 JSON、天凤 `.mjlog/.xml`，无需选视角自动定位本家，复用全站「操作分 + 运气分」公式生成 1500px 暗夜电竞风战报 PNG 并在页面直接展示与下载。
  - 🧪 **新增双独立复盘脚本**：`review_paipu.py`（一键出图）与 `sim_turn.py`（单步 500 盘同牌山配对蒙特卡洛验算）。
- **v1.7**
  - 🐛 **副露横置位修正**：吃牌恒将鸣来的牌置于上家侧横置，碰/大明杠/加杠严格按真实来源（上家/对家/下家）定位横置牌，四家视角镜像对齐，修复吃牌误显示成“吃了下家”的问题。
  - 🐛 **结算宝牌与无役提示修正**：和了结算弹窗改为严格按本局表宝牌 + 里宝牌发光，修复串用下一局宝牌的问题；无役和牌形不再误显示绿色「可和牌」，改为灰色「无役 (和牌形)」。
  - 🎨 **交互与视觉统一**：「一念之间」选项标签（A-F）改为按手牌从左到右自然顺序编号，手牌上方新增立直/吃碰杠/跳过快捷动作栏；全站动作按钮与非切牌选项卡统一升级为和风「朱印木札」方印风格（和/立/吃/碰/杠/过），微调中央立直棒位置避免压住局数边框。
- **v1.6**
  - 🎯 **拟真半庄多场况抽题**：「一念之间」不再局限于东 1 局平点，按 40% 东场 + 45% 南 1-南 3 + 15% 南 4 All-Last 决胜局分布随机生成真实四家点差、本场与供托棒，且「🀄 亲手打」与牌局存档 100% 无损还原。
  - ✨ **手牌悬停全局同牌高亮**：两模式悬停手牌时，四家牌河、副露区与宝牌指示牌中的同种牌（赤 5 与普通 5 互通）同步亮蓝框高亮；摸切与被鸣虚影在保持区分度的同时高亮框依然锐利清晰。
- **v1.5**
  - 🀄 **牌桌 UI 布局全面重构**：宝牌指示牌升级为标准 **5 枚槽位**并留出边距；牌背选择器移至牌桌左下角，彻底解决顶栏溢出问题。
  - 📐 **四向对称副露排版**：对家名牌移至手牌正下方、对手名牌去掉冗余 `Mortal·` 前缀、左右两家内收 1.5 张牌宽；三家副露统一边距并在右上角留出干净正方形，副露与手牌保持 1 张牌最小间距且遇挤自动避让，通过 720p-1080p 及满河 3 副露压测（0 碰撞）。
- **v1.4**
  - ⚡ **一念之间**新增 `⬅️ 上一题` 按钮：支持 0ms 瞬切回看最近 20 题的作答、解析与推演数据，不重复计分。
  - ⚔️ **实战练习**新增 `↩️ 上一步` 按钮（含局末结算弹窗内回退）：支持在本局同牌山下无损回退到上次出牌前，并同步回滚该手评分统计。
  - 🎨 修复牌河摸切牌双重压暗导致白板等牌面发灰像虚影的显示问题。
- **v1.3**
  - 全面统一「一念之间」与「实战练习」的妙手 / 本手 / 恶手判定与段位评定体系，精简界面冗余提示。
  - 升级基于 Q 差结构的选题机制（2 选 1 / 4 选 1 / 6 选 2），并合并跨模块共用逻辑。
- **v1.2**
  - 统一两模式顶部实时段位卡片 UI，移除实战逐手点评压迫感，并将实时段位卡置顶。
  - 对前后端核心代码进行整体重构与多处热路径提速（推演并行世界构建、数字预筛抽题、O(1) 查表加速），并更新界面预览图。
