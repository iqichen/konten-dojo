# 🀄 王牌道场（Wanpai Dojo）

**王牌道场**是一款基于开源日麻 AI **Mortal v3 (`mortal3-b40c192`)** 与 Rust 四麻引擎 **`riichienv` / `mjai.mlibriichi`** 构建的本地 Web 日麻决策与实战训练平台，支持 **「⚡ 一念之间」高难决策训练** 与 **「🀄 实战练习」1v3 完整半庄/东风战**。

## ✨ 核心功能

- **⚡ 一念之间（高难决策训练 + 纯本地 Mortal 思路推演）**
  - 由满血 Mortal v3 真实自博弈实时抽取 **初盘 (1~5巡) / 中盘 (6~10巡) / 终盘 (11巡+/押引)** 实战局面；
  - 支持 **2 选 1 / 4 选 1 / 6 选 2**（`6 选 2` 需同时选出优手 `#1/#2 均可` 与恶手 `#5/#6 均可`），三档各有专属难度筛选标准；
  - 揭晓答案后展示 **纯本地 Mortal 残局推演思路面板**（无需 LLM）：采用 **30% 原暗牌 + 70% 极简同向听扰动**（最多换 50% 且至少留 4 张、不塞河牌、立直不振听），按选项数自适应 `50 / 40 / 30` 盘批处理推演，剔除随机里宝/一发并采用满贯软截尾，统计各选项的 **收支、和率、铳率、打点、预期役种 Top-4、副露倾向**，并附带 Rust 引擎 **0ms 精确向听/有效进张数**；
  - 揭晓答案后可一键点击 **「🀄 亲手打」**，直接带着当前牌山与四家手牌接管进入「实战练习」打完本局；
  - 后台仅在做当前题时悄然预生成并推演 **下一题（1 题）**，切题秒出不浪费算力；支持键盘快捷键（`1~4` / `A~D` 答题，空格/回车下一题）。
- **🀄 实战练习（1v3 完整对局）**
  - 支持南风场（半庄）与东风场，三家 AI 默认全 **雀圣**，可随时单独切换为 **魂天（满血）/ 雀圣 / 雀豪 / 雀杰**；
  - 右侧三大辅助面板均支持点击标题展开/收拢控制开关：**🎯 牌效进张 & 听牌（悬停预览切牌进张 + 立直安牌高亮）**、**📊 实时评分 & 上一手复盘**、**💡 满血 Mortal 建议**；
  - 每局结算展示 **操作分（Mortal 吻合度 & Q 损失）**、**运气分** 与 **本局最大差异手复盘**。
- **📥/📂 统一 JSON (`wanpai-dojo-v2`) & 跨模块无损互导**
  - 「一念之间」与「实战练习」导出的 JSON 格式完全统一，均包含完整牌桌状态、三家真实暗手 `hidden_hands` 以及确定性牌山读档种子 `replay`；
  - **导入目标跟随当前所在页签**：在「实战练习」导入任意 JSON 可毫秒级真·读档继续打牌；在「一念之间」导入任意 JSON 可直接复刻考题，或自动将实战局面转为「一念之间」考题并启动 50 盘推演；
  - 支持点击「📂 导入JSON」按钮或直接将 `.json` 文件拖进网页窗口。

## 🚀 快速启动

直接双击运行 [`start_mortal.bat`](start_mortal.bat)，或在终端中执行：

```powershell
.\.venv\Scripts\python.exe server.py
```

随后浏览器打开 `http://127.0.0.1:8765`。

## 🛠️ 环境重建说明（首次部署，自动兼容 CPU / NVIDIA GPU）

代码会自动检测环境：有 CUDA 显卡时自动启用 **GPU 半精度（BF16/FP16）+ 大批量推理**；无显卡时自动降级为 **CPU 优化线程模式**（也可通过设置环境变量 `MORTAL_DEVICE=cpu` 强制使用 CPU）。纯粹的初始 CPU 存档点已打标签 `v1.0-cpu`。

1. 创建 Python 3.11 虚拟环境并安装基础依赖（默认即为轻量 CPU 版，适合分享给无独显用户）：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip.exe install -r requirements.txt
   ```
   > **NVIDIA 显卡加速（可选，推荐）**：如果本机有 NVIDIA 独立显卡（如 RTX 30/40/50 系），可替换安装 CUDA 版 PyTorch，出题与 50 盘推演可提速 10×～30×：
   > ```powershell
   > .\.venv\Scripts\pip.exe install torch --index-url https://download.pytorch.org/whl/cu128
   > # 50 系显卡 + 新驱动也可使用 cu130: https://download.pytorch.org/whl/cu130
   > ```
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
