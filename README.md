# 🀄 Mortal v3 本地 1v3 日麻对战 & 一念之间训练台

基于开源强力日麻 AI **Mortal v3 (`mortal3-b40c192`)** 与 Rust 四麻引擎 **`riichienv` / `mjai.mlibriichi`** 构建的本地 Web 日麻训练平台，支持 **「⚡ 一念之间」高难决策训练** 与 **「🀄 实战练习」1v3 完整半庄/东风战**。

## ✨ 核心功能

- **⚡ 一念之间（高难决策训练 + 纯本地 Mortal 思路推演）**
  - 由满血 Mortal v3 真实自博弈实时抽取 **前期 (1~5巡) / 中期 (6~10巡) / 后期 (11巡+/押引)** 实战局面；
  - 支持 **2 选 1 / 3 选 1 / 4 选 1**，严格筛选所有展示选项原始概率 **≥ 10%**，且 Top-1 与 Top-2 概率差落在 **`10% ~ 25%`** 黄金难度区间；
  - 揭晓答案后展示 **纯本地 Mortal 残局推演思路面板**（无需 LLM）：基于批处理 Mortal v3 蒙特卡洛推演统计每个选项的 **预期和牌役种 Top-4、和了率、放铳率、平均和点、副露倾向**，并附带 Rust 引擎 **0ms 精确向听/剩余有效进张数**；
  - 后台仅在做当前题时悄然预生成并推演 **下一题（1 题）**，切题秒出不浪费算力；支持键盘快捷键（`1~4` / `A~D` 答题，空格/回车下一题）。
- **🀄 实战练习（1v3 完整对局）**
  - 支持南风场（半庄）与东风场，三家 AI 默认全 **雀圣**，可随时单独切换为 **魂天（满血）/ 雀圣 / 雀豪 / 雀杰**；
  - 随时点击 **「💡 问满血 Mortal」** 查看本巡 Top-5 推荐与 Q 值；
  - 每局结算展示 **操作分（Mortal 吻合度 & Q 损失）**、**运气分** 与 **本局最大差异手复盘**。
- **📥/📂 局面 JSON 导出 & 一键/拖拽导入复刻**
  - **一念之间 JSON**：无损复刻经典难题重新作答，不污染实时战绩；
  - **实战练习 JSON**：内含确定性牌山种子 `seed` 与动作历史 `replay`，导入后 **毫秒级真·读档恢复到导出那一巡**，可继续换打法对弈或问 Mortal；
  - 支持点击「📂 导入JSON」按钮或直接将 `.json` 文件拖进网页窗口。

## 🚀 快速启动

直接双击运行 [`start_mortal.bat`](start_mortal.bat)，或在终端中执行：

```powershell
.\.venv\Scripts\python.exe server.py
```

随后浏览器打开 `http://127.0.0.1:8765`。

## 🛠️ 环境重建说明（首次部署）

1. 创建 Python 3.11 虚拟环境并安装依赖：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
2. 克隆上游 Mortal 模型定义到 `upstream/`：
   ```powershell
   git clone https://github.com/Equim-chan/Mortal.git upstream
   ```
3. 将 Mortal v3 权重放到 `weights/mortal_v3.pth`。

## 📁 项目结构

- `server.py` — FastAPI 后端、对局会话管理、确定性读档回放 (`/api/import_game`) 与评分系统
- `mortal_engine.py` — Mortal v3 模型加载、4 档难度采样与 `riichienv` 动作映射
- `puzzle_gen.py` — 「一念之间」题库生成器、难度区间过滤与单题预热后台线程
- `intent_analyzer.py` — 纯本地 Mortal v3 批处理蒙特卡洛残局推演（预期役种/和率/放铳率/均点）与 0ms 精确进张计算
- `board_utils.py` — 共享 MJAI 牌局状态重建、宝牌换算与视角旋转工具
- `static/index.html` — 单页全屏日麻桌面 UI、JSON 导入/导出与拖拽交互
- `static/tiles/` — 40 张 SVG 麻将牌面素材（源自 `FluffyStuff/riichi-mahjong-tiles`）
- `start_mortal.bat` — Windows 一键启动脚本
