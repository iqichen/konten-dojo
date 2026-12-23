# <img src="logo.svg" width="26" alt="" /> 魂天道场 v4.6 · Windows 零基础安装教程

魂天道场由 **本地 AI 道场** 和 **魂天道场·雀魂助手 v4.1** 组成。雀魂助手是核心必装组件，请完成全部 3 步。

[跟着 B 站视频安装（后半段）](https://www.bilibili.com/video/BV1L1Cuz1EJL/) · [返回项目首页](../README.md)

## 第一步　安装前置环境

1. 下载 [Python 3.12](https://www.python.org/downloads/release/python-31210/) 的 **Windows installer (64-bit)**，勾选 `Add python.exe to PATH`，点击 **Install Now**。
2. 安装 [Git for Windows](https://git-scm.com/downloads/win)，保持默认设置。安装后重新打开终端。
3. 在玩雀魂的浏览器安装 [Tampermonkey（篡改猴）](https://www.tampermonkey.net/)。打开扩展管理页 → 篡改猴 → 详细信息 → 开启 **允许用户脚本**。

Chrome 地址栏输入 `chrome://extensions`，Edge 输入 `edge://extensions`。旧版浏览器若没有用户脚本开关，可查看「开发者模式」。

## 第二步　一键部署并启动魂天道场

新建一个普通文件夹（例如 `D:\Mahjong`），双击进入。在资源管理器地址栏输入 `powershell` 并回车。

复制整行命令到窗口，按回车，等待命令执行完毕。下面两条命令只运行一条，遇到错误会自动停止。

**CPU 通用版**（没有 NVIDIA 显卡或不确定时选这条）

```powershell
cmd /d /c 'git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git && cd konten-dojo && py -3.12 -m venv .venv && .\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl && .\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple'
```

**NVIDIA GPU 加速版**（先安装 CUDA 版 PyTorch，再安装其余依赖，避免重复下载）

```powershell
cmd /d /c 'git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git && cd konten-dojo && py -3.12 -m venv .venv && .\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128 && .\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl && .\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple'
```

如果出现红字报错，请先看下方「逐条安装」排查失败的步骤。

安装成功后，打开新建的 `konten-dojo` 文件夹，双击 **`启动魂天道场.bat`**。启动时会检查更新，首次运行自动下载并校验 Satori 2.0 权重。等黑框显示「就绪」，浏览器会打开 [本地道场](http://127.0.0.1:8765)。

**使用期间保持黑框运行。** 以后直接双击同一个启动文件，无需重复部署。

## 第三步　安装「魂天道场·雀魂助手 v4.1」（必装）

1. 首选 [**本地一键直装**](http://127.0.0.1:8765/konten-dojo.user.js)，直接从本机读取安装包，零外网依赖。备用在线入口为 [GitHub Pages 安装](https://iqichen.github.io/konten-dojo/konten-dojo.user.js)。
2. 在篡改猴确认页点击 **安装**，刷新雀魂网页版。看到金色「王」字浮窗，展开后显示 **本地在线**，即完成安装。

## 安装完成，第一次怎么玩？

1. **做一道何切。** 从银之间开始，再试金、玉、王座之间。四选一、二选一、自由切都能练。作答前后悬停手牌，看向听数、进张枚数、退向，以及听牌张、余枚和振听。新题触发牌有脉冲，作答时古玉金印快速落下，选项行常驻有效即铳率。
2. **比较两种打法。** 看 152px 微光五维图和 80 盘推演的 2×2 暗玉微格。四格分别显示局均收支与配对误差结论、和牌率与和均、放铳率与即铳率（悬停看均损）、听牌率与被自摸率。下方是融合役种微标和 100% 五色结局构成条。点「500盘」看同世界胜平负，展开「立直与顺位」抽屉看顺位变化。
3. **开一局全局。** 1v3 对弈时悬停看向听、进张枚数和听牌。局末结算只覆盖牌桌，右侧保留最后一手复盘，可原位继续模拟。留意「古玉金印」的鸣牌印章和和牌演出。
4. **复盘雀魂。** 助手仅限赛后复盘。打开已结束的四麻回放，点玩家查看逐局恶手，再点「在道场打开」。牌谱顶部近期战绩眉汇总均顺、妙手、操作、运气。逐场副行展示妙手率、操作分和运气分，顺位看金红、实力看绿橘、运气看青紫。展开看四家完整战绩。

## 常见问题

<details>
<summary>全局的「古玉金印」有哪些提示？</summary>

自家（0 号位）吃碰杠和立直会落印，杠宝牌 3D 翻面，立直棒落下浮出 `-1000`。最新弃牌高亮，听牌或振听时有轻微呼吸提示。

结算前 800ms 展示荣和或自摸印，高亮放铳牌、抢杠牌或自摸牌。多响同步落印，流局以银灰印宣告。大牌显示鎏金横印，里宝牌逐张翻面，终局点亮首位。

</details>

<details>
<summary>一键部署报错，如何逐条安装？</summary>

重新打开 PowerShell，逐行执行，遇错先停。已有项目请直接进入项目目录，从缺失的步骤继续。若镜像不可用，可去掉下载链接中的 `https://gh-proxy.com/` 前缀。

```powershell
git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git
cd konten-dojo
py -3.12 -m venv .venv
# 仅 NVIDIA GPU 版执行下一行，CPU 版跳过
.\.venv\Scripts\python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

若找不到 `git` 或 `py`，检查前置安装并重新打开终端。用 `py -3.12 -c "import struct; print(struct.calcsize('P') * 8)"` 确认输出为 64。若提示 wheel 不兼容，检查虚拟环境是否由 64 位 Python 3.12 创建。装好后双击 `启动魂天道场.bat`。

</details>

<details>
<summary>模型下载或校验失败，如何手动恢复？</summary>

关闭道场，在项目根目录运行以下命令。仓库已提供 `manifest.json` 和 `config.json`，这里只下载权重。

```powershell
New-Item -ItemType Directory -Force models/satori-2.0 | Out-Null
Invoke-WebRequest -Uri https://github.com/iqichen/konten-dojo/releases/download/satori-2.0/model.pt -OutFile models/satori-2.0/model.pt
Get-FileHash -Algorithm SHA256 models/satori-2.0/model.pt
```

确认 Hash 与 `2FAAA3607A9F55076D4CE5CCD0F3173A9BE59B365FFB06EC4C2853B42F630875` 一致后重新启动。若不一致，请重新下载。

</details>

<details>
<summary>GPU 版仍显示 CPU，如何检查？</summary>

在项目根目录运行 `.\.venv\Scripts\python.exe -c "import torch; print(torch.version.cuda, torch.cuda.is_available())"`。若输出 None，检查是否漏装 CUDA 版 PyTorch。确认驱动和显卡兼容后，可单独重装：

```powershell
.\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128
```

若已有 CUDA 版本号但显示 False，请检查 NVIDIA 驱动和设备可用性。需要其他构建时参考 [PyTorch 安装选择器](https://pytorch.org/get-started/locally/)。

</details>

<details>
<summary>本地页面打不开、脚本安装卡住或看不到「王」怎么办？</summary>

- 确认黑框显示「就绪」，检查是否重复启动、端口 8765 被占用或代理未绕过 `127.0.0.1`。更新后界面异常可按 Ctrl + F5。
- 若链接直接下载文件，检查篡改猴及用户脚本权限，也可在篡改猴管理面板 → 实用工具 → 从文件导入，选择 `integrations/konten-dojo.user.js`。
- 刷新雀魂网页版，确认脚本启用。若提示离线，检查访问本地道场的权限，再点浮窗「↻」。只有打开已结束的四麻回放才会抓谱。
- 助手支持本地直装与 Pages 自动更新。浮窗提示新版时可点「本地一键更新」，在篡改猴中确认。

</details>

<details>
<summary>旧版如何升级、迁移牌谱或修复更新？</summary>

先备份 `replays/` 和 `data/replays/`，再双击启动文件。当前版本会在读取牌谱库时尝试迁移旧目录。短时间内重复启动或有本地代码改动时可能跳过更新。

若程序文件缺失或更新失败，关闭道场，确认已安装 Git 且项目中有可用的 `.venv`。**根目录的 `更新失败修复.bat` 会强制同步程序文件，自改过代码请提前备份。** 双击修复，完成后重新启动。缺少虚拟环境时先按逐条安装恢复依赖。

</details>

<details>
<summary>如何设置设备、线程和 CUDA Graph？</summary>

默认自动选择设备。在项目根目录的同一 PowerShell 窗口中按需设置，再运行启动文件。以下示例指定 CPU。

```powershell
$env:SATORI_DEVICE = "cpu"
$env:SATORI_CPU_THREADS = "4"
.\启动魂天道场.bat
```

设备也可设为 `cuda`。`SATORI_ENCODE_WORKERS` 限制并行编码线程数，`SATORI_NO_CUDAGRAPH=1` 禁用 CUDA Graph。

</details>

<details>
<summary>如何导入天凤、备份牌谱或补算旧记录？</summary>

在「牌谱」页粘贴天凤牌谱链接或 log ID，点「复盘」。缺少妙手率的历史记录若显示「补算」，点击即可重新评分。

选中一行可导出单份，取消选择后点「导出全部牌谱」保存 JSON，换机后可整包导入。也可直接备份 `data/replays/`。

</details>
