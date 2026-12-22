# <img src="logo.svg" width="26" alt="魂天道场" /> 魂天道场 4.3.3 · Windows 萌新安装指南

[返回项目说明](../README.md) · [纯文本步骤](Windows安装.txt)

**已配置好环境和 Satori 2.0 的电脑**可以直接双击项目中的 `启动魂天道场.bat`。浏览器打开 [本地道场](http://127.0.0.1:8765) 后，保持终端窗口运行。启动脚本不会拉取远端代码，也不会下载权重。

如果在新电脑上首次配置，请按下面 5 步操作。

## 1. 确认开发版文件齐全

打开项目目录，确认能看到以下内容：

- `backend\` 和 `frontend\` 两个目录
- `requirements.txt` 和 `启动魂天道场.bat`
- `models\satori-2.0\` 下的 `model.pt`、`manifest.json` 和 `config.json`

Git 仓库不含模型权重。请从配套开发包恢复完整的 Satori 2.0 模型目录。何切、全局、牌谱复盘与公开信息模拟共用这套文件，无需安装训练项目。权重缺失时，启动程序会停止并提示路径。

## 2. 创建 Python 环境

安装 Windows 64 位 [Python 3.12](https://www.python.org/downloads/release/python-31210/)，安装时勾选 Python 启动器（`py`）。在包含 `启动魂天道场.bat` 的文件夹中，点击资源管理器地址栏，输入 `powershell` 并回车。

逐行运行命令。第一行应显示 Python 3.12，第二行创建项目专用的虚拟环境：

```powershell
py -3.12 --version
py -3.12 -m venv .venv
```

若电脑上没有 `py` 命令，运行 `python --version`。确认是 Python 3.12 后，也可以用 `python -m venv .venv`。

## 3. 安装依赖

如需 NVIDIA 显卡加速，在安装其余依赖前先为新环境安装支持 CUDA 的 PyTorch。本机开发环境使用 CUDA 13.0 版 PyTorch，对应命令如下；其他设备请按驱动支持情况选择对应 CUDA 版本；使用纯 CPU 运行时可直接跳过此条：

```powershell
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu130
```

接着安装项目依赖（首次安装需要网络连接）：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

如果使用显卡，可在启动前检查 PyTorch 能否识别 CUDA（输出第二项应为 `True`）：

```powershell
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

## 4. 启动与快速上手

双击 `启动魂天道场.bat`，或在上面的 PowerShell 窗口运行：

```powershell
.\.venv\Scripts\python.exe -m backend --open
```

若浏览器未自动打开，等终端提示服务就绪后手动访问 [本地道场](http://127.0.0.1:8765)。用完后在终端窗口按 `Ctrl + C` 退出。

### 快速体验何切

- 在顶部选择房间（**银之间 / 金之间 / 玉之间 / 王座之间**，收起显示 `银 / 金 / 玉 / 王座`）和对应的专属题型，支持四选一、二选一与自由切。萌新可以先从 **银之间** 开始，系统会附带思考提示和术语解释。
- 作答后查看每行的向听数与进张；当候选切牌间的即时放铳风险极差达到 2 个百分点时，会逐行显示「即铳」概率。
- 全站使用统一[评级标准](STYLE_GUIDE.md#33-ai-与评定术语)：**`ΔQ ≤ 0.25` 妙手、`0.25 < ΔQ < 1.25` 本手、`ΔQ ≥ 1.25` 恶手**，「防守合理」单独标注。
- 左侧五维图以 **`速 · 形 · 势 · 守 · 番`** 对比首选（翠绿实线）与对照手（琥珀虚线），点击任意候选即可切换对照；右侧显示公开信息模拟（默认预跑 80 盘，答后可点「500盘」深入对比或取消）。

### 可选运行设置

在启动前于同一个 PowerShell 窗口设置环境变量，再运行 `.\启动魂天道场.bat`：

| 环境变量 | 用途 |
| --- | --- |
| `SATORI_DEVICE` | 选择 `cpu` 或 `cuda` |
| `SATORI_CPU_THREADS` | 设置 CPU 推理线程数 |
| `SATORI_ENCODE_WORKERS` | 设置并行处理牌局输入的线程数 |
| `SATORI_NO_CUDAGRAPH` | 设为 `1` 可关闭 CUDA Graph 加速，用于排查启动或推理故障 |

例如，临时用 4 个 CPU 推理线程启动本地道场：

```powershell
$env:SATORI_DEVICE = "cpu"
$env:SATORI_CPU_THREADS = "4"
.\启动魂天道场.bat
```

## 5. 安装「魂天道场·雀魂助手 4.0」复盘雀魂与天凤牌谱

本地何切和全局练习无需安装任何浏览器扩展。想在雀魂网页直接复盘已结束的历史对局时，按以下 4 步配置：

1. 安装浏览器扩展 [Tampermonkey](https://www.tampermonkey.net/)（Edge / Chrome 需在扩展管理中开启「允许运行用户脚本」或开发者模式）。
2. 保持本地魂天道场运行，在浏览器打开 [本地脚本安装页](http://127.0.0.1:8765/konten-dojo.user.js) 点击安装或更新（也可手动导入 [integrations/konten-dojo.user.js](../integrations/konten-dojo.user.js)）。
3. 登录雀魂并刷新网页，打开任意已结束的四人东风或半庄回放，右上角会自动弹出 **魂天道场·雀魂助手 4.0** 浮窗并由本地 Satori 2.0 算出四家 **操作分 / 运气分 v2 / 妙手率 / 恶手数**。
4. 点击任意玩家进入逐局恶手详情（按局折叠、彩色牌标），可一键把某巡送进道场练 **何切** 或 **转全局**，把全部恶手送入 **错题集**，或点右下角 **在道场打开** 直接查看存档牌谱。
   - 右上角 **`↻`** 可在重新启动道场后刷新评分，**`−`** 收起为纯粹的 **`王`** 字图标；
   - 浮窗四边与四角支持 8 向自由拖拽调大小（宽度共享，总览与详情高度独立记忆）；
   - 点击「在道场打开」左侧的 **`▾`** 可切换背景不透明度（95% / 85% / 70%）或重置位置与尺寸。
5. 复盘天凤牌谱无需装脚本：直接切到道场「牌谱」页，在顶栏粘贴天凤链接点「复盘」即可。

> 复盘助手仅用于已结束的历史牌谱。所有牌谱和存局均保存在本机 `data\replays\`，更换电脑前请备份该目录，也可在道场「牌谱」页底部点「导出全部牌谱」打包成单个 JSON 文件备份。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 提示未找到运行环境 | 在项目根目录运行 `Test-Path .\.venv\Scripts\python.exe`。若结果为 `False`，按第 2、3 步安装。 |
| 提示缺少 Satori 2.0 文件，或文件校验失败 | 核对第 1 步中的模型包路径和下方校验值，确认三个文件来自同一版本。 |
| 安装 `riichi` 失败 | 确认虚拟环境使用 64 位 Python 3.12，并检查网络能否正常访问 PyPI。 |
| CUDA 检查显示 `False` | 检查显卡驱动及虚拟环境中的 PyTorch 版本；也可按上方环境变量切换 CPU 运行。 |
| 浏览器连接失败 | 检查终端是否报告端口占用；若配置了系统代理，确认 `127.0.0.1` 直连不走代理。 |
| 页面或油猴脚本仍显示旧版 | 道场页面按 `Ctrl + F5` 强制刷新；油猴脚本重新访问 `http://127.0.0.1:8765/konten-dojo.user.js` 覆盖更新至 `4.0`。 |

### 核对 Satori 2.0 权重

`models\satori-2.0\model.pt` 的 SHA-256 为 `2FAAA3607A9F55076D4CE5CCD0F3173A9BE59B365FFB06EC4C2853B42F630875`。在项目目录运行下列命令可核对文件完整性：

```powershell
(Get-FileHash -LiteralPath .\models\satori-2.0\model.pt -Algorithm SHA256).Hash
```

模型训练来源与许可见[项目说明](../README.md#模型来源与许可)。
