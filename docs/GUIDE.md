# <img src="logo.svg" width="26" alt="" /> 魂天道场 v4.6.1 · Windows 新手安装教程

哪怕之前从来没碰过 Python 和命令行也没关系，跟着下面 3 步复制粘贴就能搞定！装完后，你可以用 **本地 AI 道场** 随时练牌，再用 **魂天道场·雀魂助手 v4.1** 复盘自己的雀魂对局。如果哪一步卡住了，不用慌，直接翻到下面的「常见问题」对号入座就行。

[跟着 B 站视频安装（后半段）](https://www.bilibili.com/video/BV1L1Cuz1EJL/) · [返回项目首页](../README.md)

## 第一步　装好三个小工具

1. **安装 Python 3.12**（用来运行道场）：打开 [Python 3.12 下载页](https://www.python.org/downloads/release/python-31210/)，拉到最下面下载 **Windows installer (64-bit)**。双击打开后，**先勾上最底部的 `Add python.exe to PATH`**，再点 **Install Now**。等它显示「Setup was successful」就可以关掉了。
2. **安装 Git**（用来下载和自动更新道场）：打开 [Git for Windows](https://git-scm.com/downloads/win) 下载安装，一路点 Next 用默认设置就行，最后点 Finish。
3. **安装篡改猴插件**（第三步装雀魂助手要用）：在平时玩雀魂的浏览器里装上 [Tampermonkey（篡改猴）](https://www.tampermonkey.net/)，然后打开扩展管理页 → 点篡改猴的 **详细信息** → 打开 **允许用户脚本**。

> 小提示：Chrome 在地址栏输入 `chrome://extensions` 回车、Edge 输入 `edge://extensions` 回车，就能直接进扩展管理页；旧版浏览器如果找不到「允许用户脚本」，打开右上角的「开发者模式」就行。

## 第二步　一键部署并启动道场

新建一个你喜欢的文件夹（比如 `D:\Mahjong`），双击进去。点一下窗口上方显示路径的地址栏，输入 `powershell` 后按回车，就会弹出一个蓝底或黑底的命令行窗口。

下面两条命令**二选一**，整行复制进去按回车。接下来窗口里会滚过很多英文，说明正在下载依赖，耐心等它跑完就好（中途如果报错会自动停住）：

**CPU 通用版**（大多数电脑、或者不确定自己显卡的，直接选这条）

```powershell
cmd /d /c 'git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git && cd konten-dojo && py -3.12 -m venv .venv && .\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl && .\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple'
```

**NVIDIA 独显加速版**（有 N 卡选这条，模拟推演快很多）

```powershell
cmd /d /c 'git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git && cd konten-dojo && py -3.12 -m venv .venv && .\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128 && .\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl && .\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple'
```

等窗口里重新出现光标、上面也没有红字报错，这一步就搞定了。如果中途卡住了别急着删文件夹，翻到下面「逐条安装」跟着看卡在哪一行就行。

接着回到刚才的文件夹，点进新多出来的 `konten-dojo`，双击 **`启动魂天道场.bat`**。首次启动会自动下载并校验 Satori 2.0 模型权重，稍微等一会儿；黑框里出现「就绪」后，浏览器会自动打开 [魂天道场](http://127.0.0.1:8765)。

> **小提醒：练牌和复盘期间，弹出来的黑框先别关**（可以最小化放一边），本地 AI 就在里面跑着呢。以后想打开道场，直接双击同一个启动文件就行。

## 第三步　装上「魂天道场·雀魂助手 v4.1」

最后一步，把雀魂网页版和本地道场连起来：

1. 在玩雀魂的浏览器里，直接点 [**本地一键直装**](http://127.0.0.1:8765/konten-dojo.user.js)（安装包直接从你电脑里读，不走外网特别稳）。如果打不开，也可以点备用的 [GitHub Pages 安装](https://iqichen.github.io/konten-dojo/konten-dojo.user.js)。
2. 篡改猴会弹出安装确认页，点一下 **安装**，然后刷新雀魂网页版。看到页面上出现金色「王」字浮窗、点开显示 **本地在线**，就大功告成啦！

## 装好了，先怎么玩起来？

1. **先刷一道「何切」找找手感**：可以从「银之间」的四选一开始。拿不准的时候，把鼠标轻轻停在手牌上，底栏就会实时告诉你切掉后几向听、还有几枚进张、会不会退向；听牌时还能直接看听牌张、剩余枚数和振听。新题里闪一下的是触发牌，作答时还会落下轻快的古玉金印。
2. **点开看看「为什么」**：答完后点一下你刚才纠结的候选牌，左边是 152px 微光五维图，右边 2×2 暗玉微格对比局均收支（带误差结论）、和牌率与和均、放铳率与即铳率、听牌率与被自摸率；下面还有役种微标和 100% 五色结局条。想看得更细，点一下 **500盘** 还能看同牌山平行世界里的胜平负。
3. **去「全局」和三家 AI 打一把**：三家段位都能单独调，出牌时照样可以悬停看进张和听牌，吃碰杠、立直、杠宝牌和荣和/自摸都有全套古玉金印动效。一局打完结算弹窗只会盖住牌桌，右侧还贴心留着你最后一手的复盘卡，可以直接原地模拟或悔棋重打。
4. **复盘一局自己的雀魂实战**：在雀魂网页版打开任意一局已经打完的四麻回放（助手只做赛后复盘哦），点自己的名字就能看到哪几巡有恶手，点「在道场打开」就能一键收进「牌谱」页。顶部会汇总近期均顺、妙手、操作和运气，列表里顺位看金红、实力看绿橘、运气看青紫，一眼分清是打得好还是牌运顺。

## 常见问题

<details>
<summary>全局的「古玉金印」都有哪些动效？</summary>

自家（0 号位）和三家 AI 的吃碰杠、立直都会落下古玉金印，杠宝牌会 3D 翻面，立直棒滑入的同时会浮出 `-1000`，最新弃牌轻微高光，首次听牌或振听会有一次轻呼吸提示。

和牌结算前会先给 800ms 前置演出：荣和落朱砂印、自摸落墨玉印，并高亮放铳牌、抢杠牌或自摸牌（双响/三响同步落印不拖节奏）；流局则以银灰印宣告。满贯及以上还会落下鎏金横印，里宝牌逐张翻面，终局点亮首位。

</details>

<details>
<summary>一键部署中途报错了，怎么逐条排查？</summary>

别慌，咱们把上面那条长命令拆开，一次复制一行回车，这样马上就能看清卡在哪一步。如果 `konten-dojo` 文件夹已经下载好了，直接 `cd konten-dojo` 进去，接着跑没完成的那几行就行。国内镜像偶尔连不上时，可以把下载链接里的 `https://gh-proxy.com/` 去掉再试：

```powershell
git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git
cd konten-dojo
py -3.12 -m venv .venv
# 只有 NVIDIA 独显版需要跑下一行，CPU 版直接跳过
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

如果提示找不到 `git` 或 `py`，先回第一步确认安装完成，再关掉 PowerShell 重新打开一次。另外可以跑一句 `py -3.12 -c "import struct; print(struct.calcsize('P') * 8)"`，确认输出是 `64`（确保装的是 64 位 Python 3.12）。全部跑完后双击 `启动魂天道场.bat` 即可。

</details>

<details>
<summary>模型权重下载慢或校验失败，怎么手动补齐？</summary>

先把道场关掉，在 `konten-dojo` 根目录打开 PowerShell，按顺序跑下面三行就行（`manifest.json` 和 `config.json` 已经自带了，这里只补权重文件）：

```powershell
New-Item -ItemType Directory -Force models/satori-2.0 | Out-Null
Invoke-WebRequest -Uri https://github.com/iqichen/konten-dojo/releases/download/satori-2.0/model.pt -OutFile models/satori-2.0/model.pt
Get-FileHash -Algorithm SHA256 models/satori-2.0/model.pt
```

核对最后输出的 SHA256 是不是 `2FAAA3607A9F55076D4CE5CCD0F3173A9BE59B365FFB06EC4C2853B42F630875`。一致的话重新双击 `启动魂天道场.bat` 就好，不一致就重新下一次。

</details>

<details>
<summary>装了 GPU 版却还是显示 CPU，怎么检查？</summary>

在项目根目录跑一句 `.\.venv\Scripts\python.exe -c "import torch; print(torch.version.cuda, torch.cuda.is_available())"`。如果第一个打印出来是 `None`，说明不小心装成 CPU 版 PyTorch 了，跑下面这条单独重装一下就行：

```powershell
.\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128
```

如果前面有 CUDA 版本号但后面是 `False`，检查一下 NVIDIA 显卡驱动是否需要更新；也可以去 [PyTorch 官网选择器](https://pytorch.org/get-started/locally/) 挑一个适配自己显卡的 CUDA 版本。

</details>

<details>
<summary>打不开道场页面、点安装没反应，或者雀魂里看不到「王」字？</summary>

- **页面打不开**：先看黑框里有没有出现「就绪」；如果已经就绪，检查是不是不小心开了两个道场窗口（8765 端口被占），或者代理软件没有把 `127.0.0.1` 加入直连。更新后如果排版怪怪的，按 `Ctrl + F5` 强刷一下。
- **点安装链接变成了下载文件**：回第一步确认篡改猴已启用且打开了「允许用户脚本」。也可以打开篡改猴管理面板 → 实用工具 → 从文件导入，手动选中项目里的 `integrations/konten-dojo.user.js`。
- **雀魂里没看到金色「王」字，或显示离线**：确认篡改猴里已启用脚本并刷新雀魂；离线时检查浏览器有没有拦截访问本地端口，点一下浮窗右上角的「↻」重连。记得打开一局**已结束**的四麻回放，助手才会开始解析哦。
- **以后脚本有更新怎么办**：本地直装的版本同样支持自动更新提示，浮窗顶部弹出「本地一键更新」时点一下确认就行。

</details>

<details>
<summary>老版本怎么升级、迁移旧牌谱，或者更新失败了怎么修？</summary>

升级前建议顺手把 `replays/` 和 `data/replays/` 复制一份备个底，然后直接双击 `启动魂天道场.bat` 即可，打开牌谱页时会自动把旧目录里的牌谱迁过来（短时间内重复启动，或你自己改过代码时，会自动跳过更新）。

如果遇到文件缺失或更新卡死，先关掉道场，确认电脑上有 Git 且项目里有 `.venv`，再双击根目录的 **`更新失败修复.bat`**。**小提醒：修复脚本会强制同步程序文件，如果你自己魔改过代码，记得提前备份。**

</details>

<details>
<summary>怎么手动指定 CPU / GPU、线程数或关闭 CUDA Graph？</summary>

平时让道场自动挑设备就行。如果想手动微调，在项目根目录打开 PowerShell，设好环境变量后再在同一个窗口里启动道场（以切到 CPU 为例）：

```powershell
$env:SATORI_DEVICE = "cpu"
$env:SATORI_CPU_THREADS = "4"
.\启动魂天道场.bat
```

设备也可以填 `cuda`；另外 `SATORI_ENCODE_WORKERS` 可限制并行编码线程数，`SATORI_NO_CUDAGRAPH=1` 可关闭 CUDA Graph。

</details>

<details>
<summary>怎么导入天凤牌谱、备份存档，或给旧牌谱补算妙手率？</summary>

复盘天凤牌谱很简单：直接把链接或 log ID 粘到「牌谱」页顶部输入框，点「复盘」就行。旧牌谱如果还没统计妙手率，旁边会有「补算」按钮，点一下就能补齐。

想备份的话，选中单行可以单独导出，取消选择后点「导出全部牌谱」就能打成一个 JSON 包，换新电脑直接整包导回；也可以直接拷贝 `data/replays/` 文件夹。

</details>
