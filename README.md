# 🀄 魂天道场

基于开源日麻 AI **Mortal v3** 与 Rust 引擎 **`riichienv` / `mjai.mlibriichi`** 构建的本地日麻训练台，提供 **「⚡ 一念之间」高难决策训练** 与 **「⚔️ 实战练习」1v3 完整对局**。同一套代码自动兼容 **CPU** 与 **NVIDIA GPU（CUDA Graph + BF16 加速）**。

## ⚡ 一键部署命令

以下为 Windows PowerShell 一键整合命令（也可直接发给 AI 编程助手代为部署）：

- **CPU 版（无独显通用）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; git clone https://github.com/Equim-chan/Mortal.git upstream; python -m venv .venv; .\.venv\Scripts\pip.exe install -r requirements.txt
  ```

- **GPU 版（NVIDIA 独显 10×+ 加速；RTX 50 系显卡可将 `cu128` 换为 `cu130`）**
  ```powershell
  git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo; git clone https://github.com/Equim-chan/Mortal.git upstream; python -m venv .venv; .\.venv\Scripts\pip.exe install -r requirements.txt; .\.venv\Scripts\pip.exe install torch --index-url https://download.pytorch.org/whl/cu128
  ```

> **启动**：将 Mortal v3 模型权重放入 `weights/mortal_v3.pth`，双击 [`start_mortal.bat`](start_mortal.bat)（或执行 `.\.venv\Scripts\python.exe server.py --open`），浏览器自动打开 `http://127.0.0.1:8765`。
>
> *说明：可通过环境变量 `MORTAL_DEVICE=cpu` 强制走 CPU 模式；纯 CPU 初始存档见 tag `v1.0-cpu`。*

## 📸 界面预览

### ⚡ 一念之间（决策训练 · 王座战力 · 40 盘本地残局推演）
![一念之间](docs/puzzle.png)

### ⚔️ 实战练习（1v3 对局 · 牌效进张 · 实时评分复盘）
![实战练习](docs/play.png)

## ✨ 核心功能

- **⚡ 一念之间**：实时抽取 **初盘 / 中盘 / 残局** 的 **2 选 1 / 4 选 1 / 6 选 2** 高难抉择局；揭晓后自动展示纯本地 Mortal 蒙特卡洛残局推演（收支、和率、铳率、打点、预期役种）与 0ms 精确进张，并支持一键 **「🀄 亲手打」** 接管当前牌山打完本局。
- **📊 王座战力**：本地持久化记录 **AI 吻合率 / 实战最佳率**，答满 10 道 `4选1 / 6选2` 后解锁 **雀杰 ～ 魂天·极** 实时段位评定（满 50 题后按近 50 题滑动窗口滚动）。
- **⚔️ 实战练习**：1v3 完整半庄/东风战，三家 AI 难度（魂天 / 雀圣 / 雀豪 / 雀杰）随时独立切换，配备可折叠的牌效进张预览、立直安牌高亮、每手操作分复盘与满血 Mortal 建议。
- **📥/📂 统一 JSON (`konten-dojo-v2`)**：两模式支持一键导出与拖拽导入，跨模块无损复刻考题或真·读档续打。
