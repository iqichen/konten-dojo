# <img src="docs/logo.svg" width="26" align="absmiddle" alt="魂天道场" /> 魂天道场 `v2.6` · 建议更新

> 📖 **零基础萌新？** 👉 [**点这里看保姆级图文安装教程（手把手从安装 Python 开始）**](docs/GUIDE.md)

> **v2.6 重点更新**：牌桌 UI 架构级重构（固定 `1180×840` 逻辑画布 + 等比整体缩放，彻底根治各分辨率与系统 DPI 缩放下的立直棒压字与错位；前端 3,390 行单文件零构建拆分为 `static/css/` + `static/js/` 模块）；「一念之间」前 2 巡零开销纯快进，基于 48 局 Mortal 实测校准 5 大场景黄金巡数区间并按实战阶段重排；「南四决胜」升级为 6 套高张力点差模板（一局定胜负）；顶栏/终端新增 `v2.6` 版本标识，文档全面适配 `hf-mirror.com` 国内镜像。

---

## ⚡ 安装与启动

### 0. 零基础前置（已装 Python 3.10-3.12 和 Git 可跳过）
- **安装 Python 3.12**：前往 [python.org/downloads](https://www.python.org/downloads/release/python-31210/) 下载 Windows 安装包（推荐 64-bit），安装界面底部**务必勾选 `Add python.exe to PATH`**；或直接在 PowerShell 运行：`winget install Python.Python.3.12`（*注意：`3.13+` 缺少 `riichi` 预编译包会报错，小白请选 `3.12`，进阶用户可让本地 AI 协助魔改编译*）。
- **安装 Git**（若未安装）：前往 [git-scm.com](https://git-scm.com/downloads/win) 默认下一步安装，或运行：`winget install Git.Git`
- *装完后**关闭并重新打开 PowerShell**，再执行下方一键命令即可。*

### 1. 一键部署（Windows PowerShell，**无需安装 Rust 编译器**）

- **CPU 版（无独显 / AMD 显卡通用）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/pip.exe install -r requirements.txt; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```

- **GPU 版（NVIDIA 独显 10×+ 加速；RTX 50 系显卡可将 `cu128` 换为 `cu130`）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/pip.exe install -r requirements.txt; ./.venv/Scripts/pip.exe install torch --index-url https://download.pytorch.org/whl/cu128; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```
  *(模型权重默认走国内镜像 `hf-mirror.com`，若需走原站可将链接域名换为 `huggingface.co`。)*

- **启动与自动更新**：双击 [`启动魂天道场.bat`](启动魂天道场.bat) 启动时自动检查并拉取最新代码（断网 5 秒自动跳过，不阻塞启动），随后自动打开 `http://127.0.0.1:8765`（如需桌面快捷方式，可在右键属性中换用仓库自带的金色「王」字牌图标 [`static/icon.ico`](static/icon.ico)）。默认使用 Apache-2.0 权重 `weights/s42-inference.pth`，可通过 `MORTAL_DEVICE=cpu` 强制走 CPU。

- **安装 / 更新雀魂复盘脚本（当前 `v1.6`，后续支持自动更新）**：
  1. 浏览器安装 [Tampermonkey（油猴）](https://www.tampermonkey.net/) 扩展，并打开浏览器「扩展程序管理页」→ 点开油猴的 **「详细信息」** → 务必勾选开启 **「允许用户脚本」**（旧版 Chrome/Edge 需开启右上角「开发者模式」），否则脚本不会生效。
  2. 点击 [**一键安装 / 更新至 v1.6**](https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)（或手动复制 [`scripts/konten-dojo.user.js`](scripts/konten-dojo.user.js) 保存；装好后油猴将自动检查更新）。
  3. 使用实时复盘时需保持本地 `启动魂天道场.bat` 运行。

---

## 🧩 核心板块与使用教程

### 1. ⚡ 一念之间（高难决策训练）
![一念之间](docs/puzzle.png)

- **怎么玩**：在顶栏选择实战场景（**综合随机 / 牌效何切 / 鸣牌判断 / 立直抉择 / 立直攻防 / 南四决胜**）与难度模式（**2 选 1 / 4 选 1 / 自由切**），直接点击手牌或和风方印动作按钮作答（`自由切` 模式下完全无选项剧透，100% 还原真实牌桌）。
- **解析与接管**：揭晓后右侧栏原地展开 **Mortal-S42 残局蒙特卡洛推演**（收支、和率、铳率、打点、预期役种）与 0ms 精确进张；支持 **`⬅️ 上一题`** 回看最近 20 题，或点 **`🀄 亲手打`** 直接带着当前牌山进入实战打完。
- **段位追踪**：与实战练习共用 **雀杰 - 魂天·极** 实时段位体系，满 10 题解锁、满 50 题按近 50 题滑动窗口滚动。

### 2. ⚔️ 实战练习（1v3 完整对局）
![实战练习](docs/play.png)

- **怎么玩**：选择半庄或东风场，三家 AI 难度（魂天 / 雀圣 / 雀豪 / 雀杰）随时独立调节，点击「开新局」开打。
- **辅助工具**：支持 5 色素面牌背切换、悬停手牌全局同牌高亮、立直现物安牌标注、可折叠进张预览、局末操作分/运气分与最大失误复盘，以及 **`↩️ 上一步`** 同牌山无损悔棋。
- **存档与复刻**：右上角「导出 / 导入牌谱」或直接拖入本网页 JSON，可在实战续打与难题复刻间自由互通。

### 3. 📊 雀魂实时 AI 复盘（油猴脚本 `v1.6`）
![雀魂实时 AI 复盘](docs/review.png)

- **使用方法**（先按上方完成油猴脚本安装并保持 `启动魂天道场.bat` 运行）：
  1. 在雀魂内打开任意**已结束的历史牌谱回放**，脚本自动捕获并直连本地 `127.0.0.1:8765` 算出**四家操作分（含大局观微调）与 6 档过程运气分**。
  2. 右上角支持原位展开/收起（快捷键 **`Alt+M`**），可自由拖拽与拉伸。
  3. 点击 **`📊 详细复盘`** 向左 0 延迟展开逐局手风琴窗口：自动锁定本人视角（支持点击顶部 4 人标签或右侧任意玩家行切换视角），每小局一行展示得失点、操作分、运气分与恶手数（统一阈值 `Q ≥ 1.0`），红条自动高亮本场 Top 3 重点局，点击任意局按巡目展开分色恶手对比；点击 **`📥 导出牌谱`** 可保存完整雀魂 JSON。
- *合规声明：脚本纯被动监听历史牌谱回放，仅供赛后复盘学习，绝不介入任何实时对局。*
- *进阶命令行工具*：仓库内另附 `review_paipu.py`（终端逐局复盘）与 `sim_turn.py`（争议切牌 500 盘同牌山蒙特卡洛验算）。

---

## 📋 版本更新记录

- **v2.6**：牌桌 UI 架构级重构为 `1180×840` 固定逻辑画布 + `ResizeObserver` 等比缩放（彻底根治不同分辨率与 Windows DPI 缩放下的中央压字与元素错位），原 3,390 行单文件零构建拆分为 `static/css/` + `static/js/` 模块并复用牌桌 DOM；「一念之间」前 2 巡零开销纯快进，按 48 局 Mortal-S42 真实分布校准 5 场景巡数区间（牌效 `3–8` / 鸣牌 `4–10` / 立直 `4–13` / 攻防 `8–15` / 南四 `5–13`）并按实战进程重排；「南四决胜」升级为 6 套高张力残局点差模板（一局定胜负）；顶栏与终端新增 `v2.6` 版本标识，文档全面适配国内 `hf-mirror.com` 镜像。
- **v2.5**：重构「⚡ 一念之间」为 6 大实战场景下拉分类（综合 / 牌效 / 攻防 / 立直 / 鸣牌 / 南四）并新增无剧透「自由切」模式（取代 6 选 2）；启动脚本更名为 `启动魂天道场.bat` 并提供金色「王」字牌图标 `static/icon.ico`，新增零基础萌新安装教程 `docs/GUIDE.md`。
- **v2.4**：新增双击启动自动安全快进更新（5 秒超时保护 + 依赖变动自动补装）；油猴脚本接入 `@updateURL` / `@downloadURL` 原生自动更新并支持打开牌谱即自动展开；修复吃/碰与暗杠/加杠岭上摸牌的巡数偏差及恶手顺序。
- **v2.3**：修复雀魂大明杠 / 加杠新翻宝牌未同步给 AI、赤 5 加杠保留、抢杠和放铳归属与流局多段点数累加（684 视角 0 误差校验）；油猴脚本改用纯 WebSocket 精准锁定本人视角，新增左侧 4 人快捷切换、右侧行联动高亮、`38×38px` 金色「王」字牌迷你收起图标与 8 方向全边界缩放。
- **v2.2**：上线「实时 AI 复盘」左侧原生手风琴窗口（0 延迟秒开、每小局一行、Top 3 重点局红条高亮、点击按巡目展开分色恶手、自适应高度与暗色细滚动条）；统一恶手阈值提升至 `Q ≥ 1.00` 并取消两档区分；全项目徽标与 Favicon 统一为金色「王」字牌 SVG；彻底清理旧版 PIL 复盘长图与 `Pillow` 依赖。
- **v2.1**：全面重构「魂天道场 · 雀魂复盘」油猴脚本，升级为紧凑 5 列战报表、右上角原位折叠 + `Alt+M` 快捷键、本地离线检测与刷新重连条，并清理 300+ 行冗余导出代码。
- **v2.0**：打通雀魂油猴复盘脚本全链路与后端 `POST /api/review_all_seats` 四家评分接口，统一 `道场_` / `雀魂_` / `天凤_` 本地牌谱归档命名规范。
- **v1.9**：重构 5 维度「过程运气分 v2」与整场 `√N` 波动还原，升级日麻风 6 档 15 分制评级（天选 - 天谴），并为操作分引入 `±6` 分大局观微调徽章。
- **v1.8**：支持雀魂 JSON、天凤 JSON 与 `.mjlog/.xml` 外部牌谱自动识别本家视角复盘，并新增 `review_paipu.py` 与 `sim_turn.py`（500 盘同牌山蒙特卡洛验算）。
- **v1.7**：修正副露鸣牌横置来源位、结算表里宝牌发光与无役和牌提示；选项 A-F 改为手牌自然顺序，全站动作按钮统一为和风「朱印木札」方印风格。
- **v1.6**：「一念之间」升级拟真半庄多场况抽题（40% 东场 / 45% 南 1-3 / 15% 南 4 决胜局），并新增手牌悬停全局同牌高亮（赤 5 互通）。
- **v1.5**：重构牌桌 5 枚宝牌槽位与四向对称副露排版，牌背选择器移至左下角，通过 720p-1080p 与满河 3 副露 0 碰撞压测。
- **v1.4**：「一念之间」新增 `⬅️ 上一题` 回看近 20 题，「实战练习」新增同牌山无损 `↩️ 上一步` 悔棋，修复摸切白板双重压暗问题。
- **v1.3**：统一两模式妙手 / 本手 / 恶手判定与段位评定体系，升级基于 Q 差结构的 2 选 1 / 4 选 1 / 6 选 2 抽题机制。
- **v1.2**：统一两模式顶部实时段位卡片并置顶，重构前后端热路径（推演并行世界、数字预筛抽题、O(1) 查表加速）。
