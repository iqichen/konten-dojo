<div align="center">
  <img src="docs/logo.svg" width="54" alt="魂天道场" />
  <h1>魂天道场 4.3.3 (Konten Dojo)</h1>
  <p>用 Satori 2.0 练习日麻何切、进行四人对局、复盘雀魂与天凤牌谱</p>
  <p>
    <strong>简体中文</strong> · <a href="README_JA.md">日本語</a> ·
    <a href="docs/GUIDE.md">Windows 安装指南</a> ·
    <a href="docs/index.html">项目介绍</a>
  </p>
</div>

## 本地启动

已配置好环境和模型包的电脑可以直接双击 [启动魂天道场.bat](启动魂天道场.bat)。浏览器会自动打开[魂天道场](http://127.0.0.1:8765)。使用时保持终端窗口打开。

**Git 仓库不含模型权重。** 请从配套开发包将 Satori 2.0 放到项目根目录下的 `models/satori-2.0/`，其中应包含 `model.pt`、`manifest.json` 和 `config.json`。何切、全局、牌谱复盘与公开信息模拟共用这个模型包。启动脚本不会自动下载文件。

### 在新环境中配置

使用 Windows 64 位 Python 3.12，在包含 `backend/` 和 `requirements.txt` 的项目目录打开 PowerShell。若要使用 NVIDIA 显卡，创建虚拟环境后，先按[安装指南](docs/GUIDE.md)安装适配本机的 CUDA 版 PyTorch，再安装其余依赖。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\启动魂天道场.bat
```

已有环境可以直接运行 `.\.venv\Scripts\python.exe -m backend --open`。设备选择、CPU 线程数与启动排错见[安装指南](docs/GUIDE.md)。

## 使用方法

### 何切

先按自己的判断选一手，再看 Satori 对每个选项的评分。两手接近时，可以比较保留的搭子、听口、做役路线和面对立直的风险。评分反映模型在当前局面的相对偏好，不能当成和牌率。有公开局面记录的题目会预跑 80 盘，答题后可点「500盘」重新比较，也可取消。

何切按场景和难度实时生成，支持四选一、二选一和自由切。「入门」提供思考提示与术语解释，「常规」按场景练习，「进阶」侧重评分接近的取舍。

作答后，在前四项和额外选牌中，切牌风险的最大值与最小值相差至少 2 个百分点时，才逐行显示「即铳」，即打出这张牌立刻放铳的估计概率。正五边形用翠绿实线和琥珀虚线对比首选与另一手的速度、牌形、打点、安全和综合余项。点击候选可切换图形。讲解与公开信息模拟仍跟随原答案。模拟用细条比较和牌率与整局放铳率，底部显示局均收支。妙手只显示首选，其余评级依次显示首选和你选。任一侧为立直、鸣牌或和牌等动作时，公开信息模拟铺满整行。

何切、全局和牌谱按未舍入的首选与所选 Q 值之差统一评级。差值不超过 0.10 为妙手，达到 1.00 为恶手，其余为本手。「防守合理」单独标注。

可选综合随机、牌效何切、鸣牌判断、立直抉择、无现避铳或南四决胜。支持四选一、二选一与自由切。

### 全局

与三家 AI 进行东风战或半庄战，每家可独立设置魂天、雀圣、雀豪或雀杰难度。每次操作后可在侧栏复盘上一手的评价和 AI 解析。遇到拿不准的一巡可转为何切，或者悔棋后用同一牌山重打。

上手复盘沿用何切答案卡。妙手只显示你选的一手，本手和恶手会与首选对照。全局默认不模拟，点卡内「500盘」才会比较两手。继续操作、悔棋、开新局或切换模式都会取消任务。

### 牌谱

导入已结束的雀魂或天凤牌谱，查看四家的操作分、运气分和需要复盘的选择。可以把某一巡转为何切，也可以接管牌局继续打。牌谱和存局保存在本机 `data/replays/` 目录。旧牌谱可用「Satori 重评」重新分析，原始牌谱保持不变。

在浏览器中复盘雀魂历史对局时，可选装 [Tampermonkey](https://www.tampermonkey.net/)。启动道场后打开[本地脚本安装页](http://127.0.0.1:8765/konten-dojo.user.js)，或导入 [integrations/konten-dojo.user.js](integrations/konten-dojo.user.js)。雀魂联动脚本独立发布，当前版本为 **3.3**，配合魂天道场 **4.3.3** 与 **Satori 2.0** 使用。打开已结束的四麻回放后，浮动复盘面板会显示四家的操作分和运气分。点击玩家查看逐局恶手，可从某一巡进入「何切」或「接管」，也可把该玩家的恶手导入「错题集」。面板支持导出牌谱 JSON。离线时启动道场后点「刷新」。打开外部牌谱链接需要网络连接。

也可从项目根目录运行[逐局复盘](backend/replay/review_paipu.py)与[单巡比较](backend/analysis/sim_turn.py)工具。用 `--help` 查看可用参数。

```powershell
.\.venv\Scripts\python.exe -m backend.replay.review_paipu --help
.\.venv\Scripts\python.exe -m backend.analysis.sim_turn --help
```

## 模型来源与许可

Satori 2.0 用独立策略头给合法动作评分。切牌归因包括速度、牌形、打点、安全和综合余项（残差），需结合手牌与公开牌面解读。详见[模型说明](MODEL_CARD.md)。

项目代码采用 [MIT License](LICENSE)。模型权重和第三方组件的使用与分发请遵循各自的许可。开发入口见[产品开发文档](DEVELOPMENT.md)，界面约定见[样式指南](docs/STYLE_GUIDE.md)。
