<div align="center">
  <img src="docs/logo.svg" width="54" alt="魂天道场" />
  <h1>魂天道场 (Konten Dojo) <code>v4.0.2</code></h1>
  <p>本地日麻决策训练、1v3 人机对弈与雀魂 / 天凤赛后复盘工作台（基于 Mortal-S42）</p>
  <p>
    <strong>简体中文</strong> ·
    <a href="README_JA.md">日本語</a>
    &nbsp;|&nbsp;
    <a href="https://iqichen.github.io/konten-dojo/">官网主页</a> ·
    <a href="docs/GUIDE.md">零基础图文教程</a> ·
    <a href="https://www.bilibili.com/video/BV1L1Cuz1EJL/">B 站视频教程</a>
  </p>
</div>

> **UP主推荐**：如已安装本地 AI 工具（如 Codex / Claude Code / DeepSeek Harness / Antigravity 等），直接把本仓库地址交给本地 AI 自动完成部署与排错最省心。

> **v4.0.2 更新摘要**：**全链路性能提速 + 秒开何切预热 + 紧凑牌效对照 + 稳定性加固**——四家全盘复盘升级批量并行推理提速 4–5×、运气分计算提速 3×、何切改为「题面优先」两阶段预热实现连续切题秒开；何切解析新增可折叠的 **牌效对照**（默认单行不占版面，展开双栏对比独有进张与一向听听牌差异），统一固定收支误差带并精简弃和标签，集中修复 20+ 项回放、归档及前后端并发 Bug。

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
  git clone https://ghfast.top/https://github.com/iqichen/konten-dojo.git; cd konten-dojo; python -m venv .venv; ./.venv/Scripts/python.exe -m pip install https://ghfast.top/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl; ./.venv/Scripts/python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128; ./.venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple; New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```
  *(默认全程走国内镜像：`ghfast.top` + 清华源 + `hf-mirror.com`；若使用 Python 3.11 请把命令中的 `cp312` 改为 `cp311`。如一键命令中途报错，建议改按 [**保姆级图文教程**](docs/GUIDE.md) 逐条运行，更容易定位具体卡在哪一步。)*

### 2. 启动与自动更新
- 双击 [`启动魂天道场.bat`](启动魂天道场.bat) 自动检查更新（断网 5 秒跳过，不阻塞启动）并打开 `http://127.0.0.1:8765`。
- **macOS**：双击 [`启动魂天道场.command`](启动魂天道场.command)。首次遇到 Gatekeeper 安全提示时，右键文件选择“打开”；脚本会自动检测 Apple Silicon MPS 并在不可用时回退 CPU。
- 仓库自带桌面快捷方式图标 [`static/icon.ico`](static/icon.ico)；默认加载 `weights/s42-inference.pth`，可设环境变量 `MORTAL_DEVICE=cpu` 强制走 CPU。
- 也可显式设置 `MORTAL_DEVICE=mps`、`MORTAL_DEVICE=cpu` 或 `MORTAL_DEVICE=cuda`；自动选择顺序为 CUDA → MPS → CPU。

### 3. 雀魂复盘油猴脚本（当前 `v3.2.2`，支持自动更新）
1. 浏览器安装 [Tampermonkey（篡改猴）](https://www.tampermonkey.net/)，进入扩展程序管理页 → 点开篡改猴 **「详细信息」** → 勾选开启 **「允许用户脚本」**（旧版 Chrome/Edge 为开启右上角「开发者模式」）。
2. 点击 [**一键安装 / 更新至 v3.2.2（国内镜像）**](https://ghfast.top/https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js) ｜ [**本地直装（需已启动道场）**](http://127.0.0.1:8765/konten-dojo.user.js) ｜ [GitHub 原站](https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)（或手动导入 [`scripts/konten-dojo.user.js`](scripts/konten-dojo.user.js)）。
3. 复盘时需保持本地 `启动魂天道场.bat` 运行。

---

## 核心板块

> [!IMPORTANT]
> **生态共建与衍生版本招募（MIT License）**  
> 本仓专注 **纯 Python 四人麻将 + 浏览器端** 轻量体验；欢迎社区开发者基于 MIT 协议独立开发以下衍生版本（完成后欢迎提 Issue 互链至首页推荐）：
> - **三麻衍生版**：独立适配三人麻将规则与三麻推理模型
> - **客户端支持版**：独立适配雀魂 PC 桌面端（Steam / 官服客户端）抓谱或整合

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

### 3. 牌谱 & 雀魂实时复盘（油猴脚本 `v3.2.2`）
![雀魂实时复盘](docs/review.png)

- **统一牌谱管理**：右侧切至 **牌谱** 即可统一管理本地 `replays/{majsoul,puzzles,plays}/` 全部记录（按 **全部 / 雀魂 / 天凤 / 何切 / 全局** 独立筛选，高密度单行展示；右下角悬浮胶囊支持 **导出 / 导入 / 清理模式**，亦支持全屏拖拽 JSON）。
- **雀魂赛后复盘**：在雀魂打开任意已结束的历史牌谱，或在道场粘贴天凤 / 雀魂链接（雀魂需在浏览器登录一次，关闭无痕模式），脚本自动计算四家操作分与 6 档过程运气分，并自动按 `uuid` 去重归档到本地 `replays/majsoul/`。
- **错题集与平行世界接管**：在油猴「详细复盘」或道场「牌谱」中，可一键点 **错题(N)** 将本场全部恶手（`Q ≥ 1.0`）导入何切连刷，也可对任意单巡点 **何切** 或 **接管**（支持 **原牌山** 与 **新牌山** 一键切换重打）。
- *合规声明：油猴脚本纯被动监听历史牌谱回放，仅供赛后复盘学习，绝不介入任何实时对局。*
- *命令行工具*：仓库另附 `review_paipu.py`（终端逐局复盘）与 `sim_turn.py`（单巡 500 盘同牌山蒙特卡洛验算）。

---

## 版本更新记录

- **v4.0**（含 4.0.0–4.0.2）：四席牌谱复盘升级批量并行推理提速 4–5×、运气分提速 3×、推理引擎支持锁外编码与分块提交并恢复弱项早停；何切后台升级「题面优先」两阶段预热实现连续切题秒开；何切解析新增极简单行可折叠 **牌效对照**（展开双栏展示独有进张与一向听共同摸入听牌差异），统一固定收支误差带（悬停查看同世界 95% 置信区间）并标注弱项早停盘数，恢复防误判版「弃和 / 兜牌」标签且弃和时隐藏向听数；全面修复天凤/道场南场与东风场回放、副露/抢杠解析、存档防覆盖及前后端并发与轮询竞态。

- **v3.9**（含 3.9.0–3.9.1）：移除主线程同步 CUDA 预热阻塞，N 卡启动显著提速至秒级；修复全局/天凤牌谱点「何切/接管」参数错误及结算弹窗背后牌桌提前跳局导致的宝牌错位；新增日语版 [README_JA.md](README_JA.md)、居中 Hero 导航、GitHub Pages 官网与 `MIT LICENSE` 生态共建说明，并修复 GPU 版安装顺序。
- **v3.8**（含 3.8.0–3.8.4）：重构局运气分为「资源运气 + 预期兑现偏差」2 维度通用模型（均值校准至 `66 平常`）；优化操作分（统一恶手阈值 `Q 损 ≥ 1.00`、引入杠杆权重防稀释、改为纯评价四字标签）并拉开段位梯度（`48/60/70/82/94`）；复盘导题保底追加实战一手跑 500 盘精算；全局实战初始改为四家随机落座；油猴升级至 **`v3.2.2`**（WS 零拷贝、事件委托、标签矩阵与铜/银/金场次 ID 修正）。
- **v3.7**（含 3.7.0–3.7.3）：何切原立直攻防升级为 **无现避铳** 专项训练，全局与何切上线 **看暗牌** 上帝视角；全局实战终局接入四家深度复盘并自动归档至「全局」牌谱库，顶栏新增 **AI 出牌间隔** 调节；新增本地直装油猴路由，脚本升级至 **`v2.9.1`**（单列防遮挡、吸底按钮条与顶栏透明度调节）。
- **v3.6**（含 3.6.0–3.6.1）：何切新增显式 **500 盘精算**（纯 CPU 自动 200 盘）与误差带自适应收窄（`±500 → ±200`）；全面重构「何切 / 全局 / 牌谱」右侧栏布局，取消底部冗余通栏，牌谱拆出独立雀魂/天凤分类与悬浮清理模式，并修复底栏遮挡。
- **v3.5**：牌谱栏新增 **粘贴天凤 / 雀魂链接一键复盘**（天凤 `.mjlog` 免登录直拉算分并合成牌山打通接管）；何切与全局展开 **`立直·切 X`** 独立选项并支持快捷键 `5/6`、`E/F`；牌桌铭牌升级为自家视角实时顺位与点差，默认切换国内镜像安装。
- **v3.4**（含 3.4.0–3.4.6）：修复前 3 巡牌河异常、一炮双响/三响跳过误判、加杠叠牌与 Edge 抓谱兼容（油猴 **`v2.3`** 支持 `fetch` 回退直连）；全站操作标签统一标明具体牌面与吃碰杠类型，纯 CPU 复盘自动暂停后台预热，GPU CUDA Graph 移至后台加速启动。
- **v3.3**（含 3.3.0–3.3.3）：全面统一专业竞技风（制定 `STYLE_GUIDE.md`，Web 端与油猴 **`v2.1`** 去除彩色 Emoji，统一「何切 / 全局 / 牌谱」词表）；修复跨浏览器兼容性并精简前端模块结构。
- **v3.2**：取消顶部横栏，重构为通顶 `100vh` 左右双栏布局与自适应大牌桌；右侧栏顶部改为「何切 / 全局 / 牌谱」三档滑动开关，全局新增一键「转何切」；GPU 推演盘数自动翻倍至 `100 / 80 / 80` 盘（±350 误差带）。
- **v3.1**：上线右侧竖框统一牌谱库与 `replays/` 轻量索引，雀魂复盘自动去重归档；Mortal 残局推演升级两段式渐进秒出、明显恶手轻算与错题集下一题后台预热。
- **v3.0**：打通雀魂复盘一键导入道场全链路（油猴 **`v2.0`** 支持错题集与单巡导入，底层通过 136 张明文牌山支持原/新牌山切换接管）；牌桌重构为等比缩放画布并升级南四决胜点差模板。
- **v2.6**：基于 48 局 Mortal 统计校准 5 大场景巡数区间，前几巡快进生成显著提升出题速度；升级南四 All-Last 6 套高张力点差模板，并优化牌桌中心框缩放防止立直棒重叠。
- **v2.5**：何切升级 6 大实战场景分类并新增「自由切」无提示模式；启动脚本更名为 `启动魂天道场.bat`，补充零基础图文教程 [GUIDE.md](docs/GUIDE.md) 与鎏金「王」字牌图标。
- **v2.4**：启动脚本新增 5 秒超时安全自动更新；油猴脚本接入原生 `@updateURL` 自动更新与启动即自动展开面板；修复副露与岭上摸牌巡数偏差及暗杠/加杠重复加巡问题。
- **v2.3**：修复雀魂杠宝牌、赤 5 加杠、抢杠与流局点数细节；油猴脚本纯 WebSocket 精准锁定本人视角、支持 4 人切换、迷你悬浮图标折叠、`Alt+M` 显隐与 8 方向缩放。
- **v2.2**：油猴上线左侧手风琴逐局复盘抽屉，恶手阈值统一为 `Q ≥ 1.00`，全项目徽标统一为鎏金「王」字牌 SVG，并移除旧 PNG 渲染依赖与冗余样式。
- **v2.1**：重构雀魂油猴脚本为紧凑 5 列战报表、原位折叠与 `Alt+M` 快捷键，新增本地服务离线检测与重连提示条，更名为 `konten-dojo.user.js`。
- **v2.0**：正式打通雀魂油猴复盘脚本与后端四家 Mortal-S42 评分全链路，统一本地牌谱归档命名规范，实现打开回放即自动算分与导出 JSON。
- **v1.9**：重构 5 维度「过程运气分 v2」与整场 `√N` 波动还原，升级 6 档 15 分制评级（天选 - 天谴），并为操作分引入大局观徽章。
- **v1.8**：新增 `review_paipu.py` 与 `sim_turn.py`（500 盘同牌山蒙特卡洛验算），支持雀魂 JSON、天凤 JSON 与 `.mjlog/.xml` 外部牌谱自动识别本家视角复盘。
- **v1.7**：修正副露鸣牌横置来源位、结算表里宝牌发光与无役和牌提示；何切选项按手牌自然顺序排列，全站动作按钮统一为和风朱印方印风格。
- **v1.6**：何切升级拟真半庄多场况抽题（40% 东场 / 45% 南 1–3 / 15% 南 4 决胜），新增手牌悬停全局同牌高亮（赤 5 互通）。
- **v1.5**：重构牌桌 5 枚宝牌槽位与四向对称副露排版，牌背选择器移至左下角，微调对家手牌居中对齐并通过 720p–1080p 满河 3 副露零碰撞压测。
- **v1.4**：何切新增「上一题」回看近 20 题，全局实战新增同牌山无损悔棋，修复摸切白板双重压暗问题。
- **v1.3**：统一何切与全局的妙手 / 本手 / 恶手判定及段位评定体系，升级基于 Q 差结构的抽题机制。
- **v1.2**：统一两模式顶部实时段位卡片并置顶，重构前后端热路径（推演并行世界、数字预筛抽题与查表加速）。
---

> 全站术语与界面规范：[**STYLE_GUIDE.md**](docs/STYLE_GUIDE.md)
