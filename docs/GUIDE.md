# <img src="logo.svg" width="26" alt="魂天道场" /> 魂天道场 4.3.1 · Windows 安装指南

[返回项目说明](../README.md) · [纯文本步骤](Windows安装.txt)

**已配置好环境和 Satori 2.0 的电脑**可以直接双击项目中的 `启动魂天道场.bat`。浏览器打开 [本地道场](http://127.0.0.1:8765) 后，保持终端窗口运行。启动脚本不会拉取远端代码，也不会下载权重。

如果在新电脑上配置，请从下面第一步开始。

## 1. 确认开发版文件齐全

打开项目目录，确认能看到以下内容。

- `backend\` 和 `frontend\` 两个目录
- `requirements.txt` 和 `启动魂天道场.bat`
- `models\satori-2.0\` 下的 `model.pt`、`manifest.json` 和 `config.json`

Git 仓库不含模型权重。请从配套开发包恢复完整的 Satori 2.0 模型目录。何切、全局、牌谱复盘与公开信息模拟共用这套文件，无需安装训练项目。权重缺失时，启动程序会停止并显示路径。

## 2. 创建 Python 环境

安装 Windows 64 位 [Python 3.12](https://www.python.org/downloads/release/python-31210/)，启用 Python 启动器。在包含 `启动魂天道场.bat` 的文件夹中，点击资源管理器地址栏，输入 `powershell` 并回车。

逐行运行命令。第一行应显示 Python 3.12，第二行创建项目专用的虚拟环境。

```powershell
py -3.12 --version
py -3.12 -m venv .venv
```

若电脑上没有 `py` 命令，运行 `python --version`。确认是 Python 3.12 后，也可以用 `python -m venv .venv`。

## 3. 安装依赖

如需 NVIDIA 显卡加速，在安装其余依赖前先为新环境安装支持 CUDA 的 PyTorch。本机开发环境使用 CUDA 13.0 版 PyTorch，对应的安装命令如下。其他设备请按驱动支持情况选择合适的版本。使用 CPU 时跳过此条。

```powershell
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu130
```

所有环境都需安装项目依赖。首次安装需要网络连接。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

如果使用显卡，可以在启动前检查 PyTorch 能否识别 CUDA。输出的第二项应为 `True`。

```powershell
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

## 4. 启动与验证

双击 `启动魂天道场.bat`，或在上面的 PowerShell 窗口运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m backend --open
```

首次使用可以进「何切」做一题，查看 Satori 的推荐和选项评分。若浏览器未自动打开，等终端提示服务就绪后手动访问 [本地道场](http://127.0.0.1:8765)。用完后可在服务窗口按 `Ctrl + C` 退出。

### 验证何切

选择「入门」，设定场景和作答方式，系统会实时生成题目。先读提示，再选牌。作答后查看每行的向听数和进张。切牌候选的风险极差达到 2 个百分点时才显示「即铳」。例如「即铳 0.5%」表示打出这张牌立刻放铳的估计概率。自由切选到前四名之外时，自己的选择也会单列。正五边形的实线代表首选，虚线代表对照手。点击候选切换对照，安全轴表示相对评分。各难度使用同一套[评级标准](STYLE_GUIDE.md#33-ai-与评定术语)。

支持公开信息模拟的题目默认预跑 80 盘。答后点「500盘」可重新模拟，运行时可取消。绿色细条表示首选，琥珀色细条表示你的选择。和牌率和放铳率统计整局结果，底部的局均收支以点为单位。评级为妙手时只显示首选。只有评分、缺少可重建局面的导入题不能启动模拟。

### 可选运行设置

在启动前于同一个 PowerShell 窗口设置环境变量。只需设置要调整的项，再运行 `.\启动魂天道场.bat`。

| 环境变量 | 用途 |
| --- | --- |
| `SATORI_DEVICE` | 选择 `cpu` 或 `cuda` |
| `SATORI_CPU_THREADS` | 设置 CPU 推理线程数 |
| `SATORI_ENCODE_WORKERS` | 设置并行处理牌局输入的线程数 |
| `SATORI_NO_CUDAGRAPH` | 设为 `1` 可关闭 CUDA Graph 加速，用于排查启动或推理故障 |

例如，临时用 4 个 CPU 推理线程启动本地道场。

```powershell
$env:SATORI_DEVICE = "cpu"
$env:SATORI_CPU_THREADS = "4"
.\启动魂天道场.bat
```

## 5. 复盘雀魂或天凤牌谱

本地练习无需安装浏览器扩展。需要从雀魂历史回放导入牌谱时，可以安装 [Tampermonkey](https://www.tampermonkey.net/)，并按浏览器提示允许用户脚本运行。

1. 保持道场服务运行，打开[本地脚本安装页](http://127.0.0.1:8765/konten-dojo.user.js)安装或更新脚本。也可以在扩展的管理面板中导入 [integrations/konten-dojo.user.js](../integrations/konten-dojo.user.js)。
2. 登录雀魂并刷新网页，打开已结束的四人东风或半庄回放。浮条识别场次和局数后自动连接道场。拖动「魂天」可移动浮条，点「收起」可折叠。
3. 如果道场离线，启动服务后点「导入道场」重试。若提示版本不匹配，更新脚本并重启服务。
4. 显示「已入库」后，点「打开复盘」在本地展开这场牌谱。核对座位，按需切换视角、转何切或接管。「错题集」将该视角的恶手送入道场，无恶手时会提示。
5. 也可在道场「牌谱」页粘贴链接。雀魂链接会打开回放页，需已登录并启用脚本。天凤链接由本地服务直接读取。

复盘脚本只用于已结束的牌局。访问外部牌谱链接、安装扩展和获取脚本依赖可能需要网络连接。存局和牌谱保存在本机 `data\replays\`，更换电脑前请备份整个目录。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 提示未找到运行环境 | 在项目根目录运行 `Test-Path .\.venv\Scripts\python.exe`。若结果为 `False`，按第 2、3 步安装。 |
| 提示缺少 Satori 2.0 文件，或文件校验失败 | 核对第 1 步中的模型包路径和下方校验值。确认三个文件来自同一版本。 |
| 安装 `riichi` 失败 | 确认虚拟环境使用 64 位 Python 3.12，并检查能否访问 `requirements.txt` 中列出的软件包来源。 |
| CUDA 检查显示 `False` | 检查显卡驱动及虚拟环境中的 PyTorch 版本。也可以用上面的 CPU 设置运行。 |
| 浏览器连接失败 | 检查终端是否报告端口占用。如果已开过道场，先保存当前对局，再退出原服务并重启。若已配置代理，确认本机回环地址可直连。 |
| 页面仍显示之前的内容 | 确认打开的是本地地址，按 `Ctrl + F5` 强制刷新。 |

### 核对 Satori 2.0 权重

`models\satori-2.0\model.pt` 的 SHA-256 为 `2FAAA3607A9F55076D4CE5CCD0F3173A9BE59B365FFB06EC4C2853B42F630875`。在项目目录运行下列命令可以检查文件是否一致。

```powershell
(Get-FileHash -LiteralPath .\models\satori-2.0\model.pt -Algorithm SHA256).Hash
```

模型训练来源与许可见[项目说明](../README.md#模型来源与许可)。
