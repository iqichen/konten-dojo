# <img src="logo.svg" width="26" align="absmiddle" alt="魂天道场" /> 魂天道场 `v4.4.3` · 零基础萌新保姆级安装教程（Windows）

> 就算你从来没写过代码、没装过 Python，跟着下面 **5 步** 一步步点鼠标、复制粘贴，大概 **5-10 分钟** 就能跑起来！  
> 也可以直接跟着看视频操作：[**UP主的B站安装视频教程（后半段）**](https://www.bilibili.com/video/BV1L1Cuz1EJL/) ｜ [**返回项目首页**](../README.md) ｜ [纯文本步骤](Windows安装.txt)
>
> **UP主推荐**：如已安装本地 AI 工具（如 Codex / Claude Code / DeepSeek Harness / Antigravity 等），直接把本仓库地址交给本地 AI 自动完成部署与排错最省心。

> **当前版本 `v4.4.3`（配套 `魂天道场·雀魂助手 v4.0`）**：升级 **Satori 2.0**（五维归因 `速·形·势·守·番` + 选项行常驻即铳率），何切升级为 **银 / 金 / 玉 / 王座之间** 四房间专属题型、同局去重、五维图上移与双候选后台预热秒出，支持 500 盘流式增量复用；全站评级统一为 **`≤ 0.25 妙手 / 0.25~1.25 本手 / ≥ 1.25 恶手`**，重写 **运气分 v2**，全新暗玉原生界面的牌谱账本与 **魂天道场·雀魂助手 4.0**。

---

## 第一步：安装 Python 3.12（必装）

1. 打开下载页面：[Python 3.12.10 官方下载页](https://www.python.org/downloads/release/python-31210/)
2. 网页一直往下拉到最底部的 **Files** 表格，点击 **`Windows installer (64-bit)`** 下载。
3. 双击打开刚下载的安装包。
4. **【最关键一步！】** 看安装界面**最左下角**，务必把 **`Add python.exe to PATH`** 前面的小方框打上勾！
5. 点击上面的 **`Install Now`**，等进度条走完出现 `Setup was successful`，点 **Close** 关闭。

> **注意**：请安装 **Python 3.12**，不要去首页点最新的 `3.13 / 3.14`（缺少 `riichi` 预编译包会导致报错）。

---

## 第二步：安装 Git（必装）

1. 打开下载页面：[Git Windows 官方下载页](https://git-scm.com/downloads/win)
2. 点击页面顶部的 **`Click here to download`** 下载 64-bit 安装包。
3. 双击运行，全程不用改任何选项，一路点 **`Next`** 直到 **`Install`** 和 **`Finish`** 即可。

---

## 第三步：下载魂天道场并安装环境

1. 在 D 盘（或任意非系统盘）**新建一个纯英文文件夹**（例如 `D:\Mahjong`），然后**双击进入**该文件夹（**不要直接留在 `D:\` 根目录**，否则可能报 `Permission denied` 无权限）。
2. 在文件夹**空白处点鼠标右键**打开命令行窗口：
   - **Windows 11**：直接点 **「在终端中打开」**；
   - **Windows 10**：按住键盘 **`Shift` 键 + 空白处点鼠标右键** → 点 **「在此处打开 PowerShell 窗口」**。
   - *（备用方式：点顶部路径地址栏，输入 `powershell.exe` 后按回车。）*
3. **依次复制下面命令**，每次在窗口里**点一下鼠标右键即可粘贴**，然后按**回车**（每条等它跑完、重新出现闪烁光标后再粘下一条）：

**① 下载魂天道场代码（约 5 秒，默认走国内加速镜像）**
```powershell
git clone https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git; cd konten-dojo
```
*(若已开代理或处于海外，也可直接用原站：`git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo`)*

**② 创建独立运行环境（约 5 秒）**
```powershell
py -3.12 -m venv .venv
```
*(若提示没有 `py` 命令，改运行 `python -m venv .venv` 即可。)*

**③ 安装基础组件（约 1 分钟，默认全程走国内镜像 + 清华源）**
```powershell
.\.venv\Scripts\python.exe -m pip install https://gh-proxy.com/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```
*(海外或已开代理也可直接运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。)*

**④（仅 NVIDIA 独立显卡用户运行，无独显 / AMD 显卡请直接跳过此步！）安装显卡 10× 加速**
> 体积约 2GB，下载需要几分钟，耐心等待进度条走完即可。
> - **RTX 20 / 30 / 40 系及常规 N 卡**运行：
>   ```powershell
>   .\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128
>   ```
> - **RTX 50 系显卡**（如 5060/5070/5080/5090）把末尾换成 `cu130`：
>   ```powershell
>   .\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu130
>   ```

**⑤ 获取 Satori 2.0 模型权重（约 52MB，支持启动自动下载）**
- 直接跳到「第四步」双击 `启动魂天道场.bat`，脚本会自动通过国内镜像下载并校验 `models\satori-2.0\model.pt`；
- 若想提前手动下载，也可运行：
  ```powershell
  New-Item -ItemType Directory -Force models/satori-2.0 | Out-Null; Invoke-WebRequest -Uri https://gh-proxy.com/https://github.com/iqichen/konten-dojo/releases/download/satori-2.0/model.pt -OutFile models/satori-2.0/model.pt
  ```
  *(海外 / 代理原站直链：`https://github.com/iqichen/konten-dojo/releases/download/satori-2.0/model.pt`，SHA-256：`2FAAA3607A9F55076D4CE5CCD0F3173A9BE59B365FFB06EC4C2853B42F630875`)*

---

## 第四步：双击启动！

1. 上面全部跑完没有红字报错后，关掉 PowerShell 窗口。
2. 打开 `konten-dojo` 文件夹，双击里面的 **`启动魂天道场.bat`**。
3. 黑框会自动检查更新、补齐 Satori 2.0 模型并加载，等 **5-10 秒**，浏览器就会**自动弹出魂天道场页面**（`http://127.0.0.1:8765`）！

> **小贴士**：
> - 以后每次玩直接双击 **`启动魂天道场.bat`** 就行，启动时会自动检查更新（断网跳过），使用时保持黑框窗口开着，用完按 `Ctrl + C` 或关掉黑框即可。
> - **老版本 `v4.0.x` 用户**：直接双击原有 `启动魂天道场.bat` 即可自动拉取新版、自动下载 Satori 2.0 权重并自动迁移原有 `replays/` 牌谱至 `data/replays/`，无需重装；若因无 `.git`（压缩包安装）或旧镜像失效导致无法更新，下载 [**`修复更新.bat`**](https://gh-proxy.com/https://raw.githubusercontent.com/iqichen/konten-dojo/main/%E4%BF%AE%E5%A4%8D%E6%9B%B4%E6%96%B0.bat) 放入 `konten-dojo` 根目录双击即可一键修复升级；油猴 `v3.2.2` 老用户也会由 Tampermonkey 自动原地升级至 `v4.0`。
> - 首次上手推荐在「何切」顶部选择 **银之间**，系统会附带思考提示和术语解释。
> - 可选环境变量（在启动前于 PowerShell 设置）：`SATORI_DEVICE`（`cpu`/`cuda`）、`SATORI_CPU_THREADS`、`SATORI_ENCODE_WORKERS`、`SATORI_NO_CUDAGRAPH=1`。

---

## 第五步：安装「魂天道场·雀魂助手 4.0」插件（可选，强烈推荐！）

如果你想在**雀魂游戏里点开历史牌谱直接看四家操作分、运气分 v2 和逐局恶手**：

1. 先给浏览器（Chrome / Edge 均可）安装 **Tampermonkey（篡改猴 / 油猴）** 扩展：
   - 打开 **[Tampermonkey 官网](https://www.tampermonkey.net/)** → 点 **「去商店」** 跳转到对应浏览器扩展商店 → 点击安装。
2. **重要（新版浏览器必做）**：打开浏览器扩展管理页（Chrome 地址栏输入 `chrome://extensions`，Edge 输入 `edge://extensions`）→ 确认篡改猴已开启 → 点 **「详细信息」** → 勾选开启 **「允许用户脚本」**（旧版浏览器为开启右上角「开发者模式」）。
3. 以上两步都完成后，点击一键安装链接（任选其一）：
   - [**国内镜像一键安装（推荐）**](https://gh-proxy.com/https://raw.githubusercontent.com/iqichen/konten-dojo/main/integrations/konten-dojo.user.js)
   - [**本地直装（需先启动魂天道场，零网络依赖）**](http://127.0.0.1:8765/konten-dojo.user.js)
   - [GitHub 原站备用](https://raw.githubusercontent.com/iqichen/konten-dojo/main/integrations/konten-dojo.user.js)
4. 浏览器弹出油猴安装确认页后点击 **「安装」** 即可。
5. 使用时：**先双击 `启动魂天道场.bat` 保持黑框开着** → 刷新雀魂网页 → 右上角会出现金色「王」字牌图标 → 点开任意一局**已结束的历史牌谱回放**，面板会自动展开并算出四家操作分、运气分 v2、妙手率与逐局恶手！
   - 点击玩家查看逐局折叠恶手（彩色牌标），一键送入道场练 **何切 / 转全局 / 错题集**，或点 **在道场打开** 直接查看存档；
   - 右上角 **`↻`** 刷新评分、**`−`** 收起为纯粹 **`王`** 字图标；四边与四角支持 8 向自由拖拽缩放（宽度共享、总览与详情高度独立记忆）；点「在道场打开」左侧 **`▾`** 可调背景不透明度或重置位置与尺寸。

---

## 常见问题与报错排查（遇到问题先看这里）

### 一、安装与启动问题

- **双击启动提示 `The system cannot find the path specified.` 或未找到运行环境**
  说明前面没装 Python 或没勾选 `Add python.exe to PATH`，导致 `.venv` 没创建成功。按「第一步」装好 64 位 Python 3.12（勾选 PATH），重开 PowerShell 进入 `konten-dojo` 文件夹，重新运行「第三步」的 ② ③ ④ ⑤ 即可。
- **提示 `无法将“python”或“git”项识别为 cmdlet...`**
  装完 Python / Git 后，**必须把之前开着的 PowerShell 窗口关掉重新打开**才会生效；若重开仍无效，重新双击 Python 安装包点 `Modify` 勾选 `Add Python to environment variables`。
- **安装 `riichi` 报错缺少 Rust / Cargo，或提示 `is not a supported wheel on this platform`**
  说明电脑装的是 Python 3.13 / 3.14（或 32 位 Python）。请卸载高版本并按「第一步」安装 **64 位 Python 3.12**，然后删除旧的 `.venv` 文件夹重新执行 ② ③ 即可秒过。
- **提示缺少 Satori 2.0 文件，或文件校验失败**
  核对 `models\satori-2.0\` 路径下 `model.pt`、`manifest.json`、`config.json` 是否齐全且来自同一版本，可用第三步 ⑤ 的命令核对 SHA-256。
- **装完 N 卡加速后黑框仍显示 CPU 运行（未启用 CUDA）**
  通常是第三步 ④ 被跳过或下载中断，导致仍在使用 CPU 版 `torch`。在 `konten-dojo` 目录下打开 PowerShell 强制重装 GPU 版即可：
  - RTX 20 / 30 / 40 系：`.\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128`
  - RTX 50 系：`.\.venv\Scripts\python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu130`
- **报错 `Permission denied`**
  不要把项目放在 `C:\Program Files`、`D:\` 根目录或含中文/特殊符号的路径下。将整个 `konten-dojo` 文件夹移到纯英文普通目录（如 `D:\Mahjong\konten-dojo`）即可。
- **浏览器打不开 `http://127.0.0.1:8765` 或提示端口被占用**
  - 先检查任务栏是否已经开着一个旧的魂天道场黑框，关掉旧窗口再重新启动；
  - 若开启了全局网络代理，请把 `127.0.0.1` 和 `localhost` 加入代理的**直连 / 绕过列表**，避免本地回环流量被代理拦截。

### 二、网页更新与雀魂助手插件问题

- **更新后网页界面错位、按钮无反应或仍显示旧版本号**
  浏览器缓存了旧版前端文件，在道场网页按 **`Ctrl + F5`** 强制刷新即可。
- **点击一键安装后卡在 Tampermonkey「脚本安装」页面一直转圈**
  说明油猴在后台拉取 `raw.githubusercontent.com` 时被国内网络拦截/超时。直接用下面任一办法即可秒装：
  1. **最稳（零网络依赖）**：打开篡改猴「管理面板 → 实用工具 → 从文件导入」，直接选中电脑里的 **`konten-dojo\integrations\konten-dojo.user.js`** 点安装；
  2. **本地服务直装**：先双击运行 `启动魂天道场.bat`，然后在浏览器打开 `http://127.0.0.1:8765/konten-dojo.user.js`；
  3. **国内镜像链接**：打开 `https://gh-proxy.com/https://raw.githubusercontent.com/iqichen/konten-dojo/main/integrations/konten-dojo.user.js`。
- **点油猴脚本链接后直接下载了 `.user.js` 或提示「无法从此网站添加应用、扩展或用户脚本」**
  说明当前浏览器还没装好或未启用 Tampermonkey 扩展。请先完成「第五步」的第 1–2 步，再重新点击安装链接（**切勿在文件夹里直接双击 `.user.js`**）。
- **雀魂右上角不显示金色「王」图标，或点开牌谱没反应**
  1. Chrome / Edge 新版必须在扩展管理页进入篡改猴「详细信息」并开启 **「允许用户脚本」**；
  2. 刚装完脚本后需**刷新一次雀魂网页**；
  3. 复盘脚本仅在打开**已结束的历史牌谱回放**时自动抓谱，实时对局中不会触发。
- **雀魂面板提示「道场离线」或本地连接被拦截**
  1. 确认本地黑框已打开并显示模型加载完成，然后点面板右上角 **`↻`** 刷新；
  2. 若浏览器弹出「是否允许访问本地网络 / `127.0.0.1`」或篡改猴弹出跨域请求确认，务必点击 **允许 / 始终允许域名**。

### 三、使用与性能问题

- **「500盘」模拟或四家复盘需要等多久？**
  独立 NVIDIA 显卡（CUDA）一般 **1–3 秒**即可完成；纯 CPU 模式下约需 **10–20 秒**，属于正常推演耗时（模拟中切题、悔棋或切页会自动立即中断，不会后台空转）。
- **怎么导入天凤牌谱复盘？**
  直接复制天凤牌谱链接（如 `tenhou.net/0/?log=...`）或纯 log ID，粘贴到道场右侧「牌谱」页顶部的输入框点 **复盘**，免登录自动拉取四家算分并归档，同样支持一键 **错题集 / 何切 / 转全局**。
- **如何备份存档牌谱？**
  所有牌谱和存局保存在本机 `data\replays\`，更换电脑前直接备份该目录，或在道场「牌谱」页未选中任何条目时点右下角 **导出全部牌谱** 打包成单个 JSON 文件保存。

---

[返回项目主页 README](../README.md)
