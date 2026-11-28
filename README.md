# 🀄 魂天道场 `v1.2`

> **🆕 当前版本：v1.2（推荐更新）**
> 统一「一念之间」与「实战练习」的连续 Q 差段位评分体系（`60` 雀杰 ～ `95` 魂天·极）及顶部实时段位卡片 UI，移除实战逐手点评压迫感，并对前后端核心代码进行整体重构与多处热路径加速（推演并行世界构建、数字预筛抽题与 O(1) 查表）。已有本地仓库可直接 `git pull` 一键升级。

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

## ✨ 核心功能

- **⚡ 一念之间**：实时抽取 **初盘 / 中盘 / 残局** 的 **2 选 1 / 4 选 1 / 6 选 2** 高难抉择局；右侧栏一体化答题并在揭晓后原地展开纯本地 **Mortal-S42** 蒙特卡洛残局推演（收支、和率、铳率、打点、预期役种）与 0ms 精确进张，支持一键 **「🀄 亲手打」** 接管牌山打完本局。
- **🀄 经典日麻牌桌体验**：标准四方贴边 6 枚一行牌河、立直宣言牌横置与 1000 点立直棒、摸切灰显 / 手切亮白、鸣牌横置与暗杠盖牌、实时 14 张精确向听，并内置 **红 / 绿 / 黄 / 蓝 / 黑** 5 色素面双菱暗印牌背一键切换。
- **📊 统一段位评定**：两模式共用同一套基于连续 Q 差的段位评分模型（**雀杰 `60` ～ 魂天·极 `95`**），实时追踪 **妙手率 / 恶手率** 与近 10 题/手状态；满 10 题/手解锁段位（答题满 50 题后按近 50 题滑动窗口滚动）。
- **⚔️ 实战练习**：1v3 完整半庄/东风战，三家 AI 难度（魂天 / 雀圣 / 雀豪 / 雀杰）随时独立切换，配备顶部实时段位卡、可折叠的牌效进张预览、立直现物安牌高亮、局末最大失误复盘与满血 Mortal-S42 建议。
- **📥/📂 统一牌局存档 (`konten-dojo-v2`)**：两模式支持一键导出与拖拽导入，跨模块无损复刻考题或真·读档续打。
