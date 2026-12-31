# <img src="logo.svg" width="26" alt="" /> 魂天道场 v5.4.4 · 零基础新手安装教程

哪怕之前从没碰过 Python 和命令行也没关系！先选一下你的电脑系统，跟着 **3 步复制粘贴**就能跑起来——装完后既有 **本地 AI 道场（Satori 3.1）**，也有 **魂天道场·雀魂助手 v5.2.1** 复盘插件。

> **直达入口**：[我是 Windows 电脑](#windows-三步安装) · [我是 Mac 电脑（Apple Silicon）](#macos-apple-silicon三步安装) · [装好了怎么玩](#装好了先怎么玩起来) · [常见问题排查](#常见问题)
>
> [B 站视频教程（Windows）](https://www.bilibili.com/video/BV1L1Cuz1EJL/) · [返回项目首页](../README.md)

---

## Windows 三步安装

### 第一步　装好 3 个小工具

1. **安装 Python 3.12**（用来运行道场）
   打开 [Python 3.12 下载页](https://www.python.org/downloads/release/python-31210/)，滑到最下面下载 **Windows installer (64-bit)**。双击打开后，**先勾上最底部的 `Add python.exe to PATH`**，再点 **Install Now**。出现「Setup was successful」就可以关掉了。
2. **安装 Git**（用来下载和自动更新道场）
   打开 [Git for Windows](https://git-scm.com/downloads/win) 下载安装，一路点 **Next** 用默认设置就行。
3. **安装篡改猴插件**（第三步装雀魂助手要用）
   在平时玩雀魂的浏览器里装上 [Tampermonkey（篡改猴）](https://www.tampermonkey.net/)，打开扩展管理页 → 点篡改猴的 **详细信息** → 开启 **允许用户脚本**。

> 小提示：Chrome 地址栏输入 `chrome://extensions`、Edge 输入 `edge://extensions` 回车就能打开扩展管理页。旧版浏览器找不到「允许用户脚本」时，打开右上角的「开发者模式」即可。

### 第二步　复制几条命令并启动道场

新建一个你喜欢的文件夹（比如 `D:\Mahjong`），双击进去。点一下窗口顶部显示路径的地址栏，输入 `powershell` 后按回车，就会打开命令行窗口。

下面几条命令**一次复制一条、跑完再贴下一条**（哪一步卡住一眼就能看出来，不用从头再来）：

**1. 下载道场代码**（如果国内镜像连不上，把链接里的 `https://gh-proxy.com/` 去掉再试）

```powershell
git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git
```

**2. 进入刚下载的文件夹**

```powershell
cd konten-dojo
```

**3. 创建独立的 Python 3.12 环境**

```powershell
py -3.12 -m venv .venv
```

**4. 安装 GPU 加速版 PyTorch（仅 NVIDIA 独显执行；CPU 电脑或不确定显卡类型直接跳过！）**

```powershell
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128
```

**5. 安装项目依赖**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

全部跑完没有红字报错，部署就完成啦！

现在回到刚才的文件夹，点进 `konten-dojo`，双击 **`启动魂天道场.bat`**。首次启动会自动下载并校验 **Satori 3.1** 模型包（如果你电脑里已有旧版 `models/satori-3.0/`，会自动复用那 49.1 MiB 权重免重下！）。黑框里出现「就绪」后，浏览器会自动打开 [魂天道场](http://127.0.0.1:8765)。

> **小提醒：练牌和复盘期间，弹出来的黑框先别关**（可以最小化放一边）。以后想玩，直接双击同一个 `启动魂天道场.bat` 就行。

### 第三步　装上「魂天道场·雀魂助手 v5.2.1」

1. 道场启动后，在玩雀魂的浏览器里点击 [**本地一键直装**](http://127.0.0.1:8765/konten-dojo.user.js)（直接从本机读取，不用科学上网；备用入口：[GitHub Pages 安装](https://iqichen.github.io/konten-dojo/konten-dojo.user.js)）。
2. 在篡改猴确认页点 **安装**，然后刷新雀魂网页版。看到金色「王」字浮窗、点开显示 **本地在线**，就全部搞定了！

---

## macOS (Apple Silicon) 三步安装

> **省心提示**：适用于 M1 / M2 / M3 / M4 等 Apple Silicon Mac。原生 CPU Accelerate 推理，**不用装 Xcode、不用装 CMake、不用装 PyTorch，也不用自己编译**。（暂不支持 Intel Mac、Rosetta 转译模式和 MPS。）

### 第一步　装好 2 个小工具

1. **安装 Python 3.12**
   打开 [Python 3.12 下载页](https://www.python.org/downloads/release/python-31210/)，下载 **macOS 64-bit universal2 installer** 并双击安装。
2. **安装篡改猴插件**
   在玩雀魂的浏览器里装上 [Tampermonkey（篡改猴）](https://www.tampermonkey.net/)，打开扩展管理页 → 篡改猴 **详细信息** → 开启 **允许用户脚本**。

### 第二步　复制 3 条命令并启动道场

按 `Command + 空格`，输入「**终端**」并回车打开窗口。先用 `cd ~/Desktop`（或任意你有写入权限的目录）选好存放位置，然后**一次复制一条**执行：

**1. 下载道场代码**（如提示缺少命令行工具 / Git，按系统弹窗点安装完成后再重跑这一条；镜像慢时去掉 `https://gh-proxy.com/`）

```bash
git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git
```

**2. 进入文件夹**

```bash
cd konten-dojo
```

**3. 创建独立的 Python 3.12 环境**

```bash
python3.12 -m venv .venv
```

完成后在访达（Finder）里打开 `konten-dojo` 文件夹，双击 **`启动魂天道场.command`**。首次启动会自动安装精简依赖并下载校验 **Satori 3.1** Mac 专用模型包。浏览器自动打开 [魂天道场](http://127.0.0.1:8765) 后就大功告成了！

> **小提醒**：使用期间请保持终端窗口开着（最小化即可）。以后直接双击同一个 `.command` 文件启动。如果第一次双击被系统提示「无法打开/未验证开发者」，右键文件选择 **打开** 即可。

### 第三步　装上「魂天道场·雀魂助手 v5.2.1」

同 Windows 第三步：道场启动后点击 [**本地一键直装**](http://127.0.0.1:8765/konten-dojo.user.js)（备用：[GitHub Pages 安装](https://iqichen.github.io/konten-dojo/konten-dojo.user.js)）→ 点 **安装** → 刷新雀魂网页版，看到金色「王」字并显示 **本地在线** 即可。

---

## 装好了，先怎么玩起来？

1. **刷一道「何切」找手感**：从「银之间」四选一开始。鼠标停在手牌上就能实时看切掉后几向听、几枚进张、会不会退向；听牌时还能直接看听口、余枚与振听。
2. **看懂「为什么」**：答完点一下纠结的选项，左侧是六维微光图（速·和·番·防·避·形），右侧对比攻防净差、和牌率、即铳率与向听数；想看得更透，点 **模拟500盘** 跑同牌山配对精算（Satori 3.1 已接入快路径，比旧版快不少！）。
3. **去「全局」跟三家 AI 实战**：可单独调 **魂天·极 / 魂天 / 雀圣 / 雀豪 / 雀杰** 5 档强度，牌桌常驻三家警戒条和手牌底部 3 档即铳危条，随时可悔棋重打或原地复盘。
4. **复盘自己的雀魂牌谱**：在雀魂网页版打开任意**已结束**的四麻回放（助手仅限赛后复盘），点玩家名字就能看恶手汇总，一键「在道场打开」收录进「牌谱」页。

---

## 常见问题

<details>
<summary>从旧版（Satori 3.0）升级到 3.1 会不会重下权重？旧牌谱怎么办？</summary>

- **Windows 免重下权重**：升级时请保留原来的 `models/satori-3.0/` 文件夹。启动器会按校验值把里面 49.1 MiB 的权重自动复制到 `models/satori-3.1/`，只需拉取少量新代码与引擎文件。
- **旧牌谱重评**：之前的牌谱不会丢，打开「牌谱」页点 **重评** 即可用 Satori 3.1 重新算分；没有完整回放历史的旧何切存档仍可只读查看。
- **升级前小习惯**：建议顺手备份一下 `data/replays/` 文件夹。

</details>

<details>
<summary>部署中途报错了，或者提示找不到 git / py / python3.12？</summary>

不用删整个文件夹！重新打开终端，`cd konten-dojo` 进到项目目录，从报错的那一条继续跑就行。

- **Windows**：确认 Python 安装时勾了 `Add python.exe to PATH`，装完关掉 PowerShell 重开一次；也可执行下面命令确认输出是 `64`（64 位 Python）：

```powershell
py -3.12 -c "import struct; print(struct.calcsize('P') * 8)"
```

- **macOS**：如果你是 Apple Silicon Mac 却提示不支持的架构，先在终端运行 `uname -m`，确保输出是 `arm64`（不是 `x86_64` / Rosetta 终端）；如果是 `x86_64`，请取消终端「使用 Rosetta 打开」并使用原生 arm64 Python 3.12。

</details>

<details>
<summary>模型下载慢、失败，或者想用离线模型包？</summary>

先关掉道场，在项目根目录运行下面命令即可单独补齐/修复模型文件（已下载完的好文件会自动跳过）：

```powershell
# Windows
.\.venv\Scripts\python.exe auto_update.py --weights-only
```

```bash
# macOS
.venv/bin/python auto_update.py --weights-only
```

**使用离线包时**：请把对应平台的模型文件解压到下面目录，让 `SHA256SUMS` 直接放在该目录里（`BUNDLE_SHA256.txt` 留在目录外）：
- Windows：`models/satori-3.1/`
- macOS：`models/satori-3.1-macos-arm64/`

若 macOS 提示拦截离线模型文件，确认来源可信后，在项目根目录执行：

```bash
xattr -dr com.apple.quarantine models/satori-3.1-macos-arm64
```

</details>

<details>
<summary>Windows 装了 GPU 版，为什么界面还是显示 CPU？</summary>

在项目根目录的 PowerShell 里运行：

```powershell
.\.venv\Scripts\python.exe -c "import torch; print(torch.version.cuda, torch.cuda.is_available())"
```

- 如果第一个结果是 `None`，说明装成了 CPU 版 PyTorch，重装 GPU 版即可：

```powershell
.\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128
```

- 如果第一个有版本号但第二个是 `False`，请更新 NVIDIA 显卡驱动，或去 [PyTorch 官网](https://pytorch.org/get-started/locally/) 选匹配你显卡的版本。

</details>

<details>
<summary>打不开道场页面、点安装变成下载文件，或雀魂里看不到「王」字？</summary>

- **页面打不开**：确认黑框/终端里已显示「就绪」。如果道场已经在后台运行，再次双击启动脚本会直接复用打开同版本页面；若提示 8765 端口被旧版道场或其他程序占用，请先保存对局、关闭旧窗口或占用程序后再启动。也请检查代理软件是否已把 `127.0.0.1` 设为直连。更新后排版错位请按 `Ctrl + F5`（Mac 为 `Cmd + Shift + R`）强刷。
- **点安装链接变成了下载文件**：回第一步确认篡改猴已启用并开启了「允许用户脚本」；也可在篡改猴管理面板 → 实用工具 → 从文件导入 `integrations/konten-dojo.user.js`。
- **雀魂里看不到「王」字 / 显示离线**：刷新雀魂网页版，或点浮窗右上角「↻」重连。记得打开一局**已结束**的四麻回放才会开始复盘。

</details>

<details>
<summary>自动更新卡住了怎么修复？（Windows）</summary>

先关掉道场，确认已安装 Git 且项目里有 `.venv`，然后双击根目录的 **`更新失败修复.bat`**。

脚本会把本地 `main` 同步到远端最新代码（已跟踪文件的本地修改会先存入 Git stash，可用 `git stash list` 查看）。如果是解压安装、缺少 `.git` 目录，遇到同名文件内容冲突时会安全停下并提示你先移出备份。

</details>

<details>
<summary>进阶：手动指定 CPU / GPU、线程数或关闭 CUDA Graph</summary>

日常使用保持默认自动即可。想手动微调可在项目根目录的 PowerShell 中设置环境变量再启动（以切到 CPU 为例）：

```powershell
$env:SATORI_DEVICE = "cpu"
$env:SATORI_ENCODE_WORKERS = "4"
.\启动魂天道场.bat
```

- `SATORI_DEVICE`：默认 `auto`（N 卡优先 CUDA，否则原生 CPU）；填 `cpu` / `dll` 强制走 CPU。
- `SATORI_ENCODE_WORKERS`：`1`–`16`，控制评分和推演的编码线程数。
- `SATORI_NO_CUDAGRAPH`：遇到 CUDA Graph 报错时设为 `"1"`，关闭图捕获但继续使用 GPU。

</details>

<details>
<summary>怎么导入天凤牌谱、备份存档，或给旧牌谱补算妙手率？</summary>

- **天凤复盘**：把链接或 log ID 直接粘进「牌谱」页顶部输入框，点「复盘」。
- **补算 / 重评**：旧牌谱缺评分或想升级到 Satori 3.1 口径，直接点「补算」/「重评」。
- **备份存档**：选中单行可导出单份；取消选中点「导出全部牌谱」可打包成一个 JSON，也可以直接复制 `data/replays/` 文件夹。

</details>

<details>
<summary>全局的「古玉金印」都有哪些动效？</summary>

四家的吃碰杠、立直都会落下古玉金印，杠宝牌 3D 翻面，立直棒滑入并浮出 `-1000`，最新弃牌高亮，首次听牌或振听会有轻呼吸提示。和牌结算前先展示 800ms 荣和朱砂印 / 自摸墨玉印（双响、三响同步落印），流局以银灰印宣告；满贯及以上落下鎏金横印，里宝牌逐张翻面，终局点亮首位。

</details>
