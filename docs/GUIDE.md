# <img src="logo.svg" width="26" align="absmiddle" alt="魂天道场" /> 魂天道场 `v3.9` · 零基础萌新保姆级安装教程（Windows）

> 就算你从来没写过代码、没装过 Python，跟着下面 **5 步** 一步步点鼠标、复制粘贴，大概 **5-10 分钟** 就能跑起来！  
> 也可以直接跟着看视频操作：[**UP主的B站安装视频教程（后半段）**](https://www.bilibili.com/video/BV1L1Cuz1EJL/) ｜ [**返回项目首页**](../README.md)
>
> **UP主推荐**：如已安装本地 AI 工具（如 Codex / Claude Code / DeepSeek Harness / Antigravity 等），直接把本仓库地址交给本地 AI 自动完成部署与排错最省心。

> **当前版本 `v3.9`（配套油猴脚本 `v3.2.2`）**：**GPU 秒级启动优化 + 生态完善**——移除主线程同步 CUDA 预热阻塞显著加快启动；修复 GPU 安装顺序确保独显加速生效，全局实战初始为东 / 南 / 西 / 北四家随机落座。

---

## 第一步：安装 Python 3.12（必装）

1. 打开下载页面：[Python 3.12.10 官方下载页](https://www.python.org/downloads/release/python-31210/)
2. 网页一直往下拉到最底部的 **Files** 表格，点击 **`Windows installer (64-bit)`** 下载。
3. 双击打开刚下载的安装包。
4. **【最关键一步！】** 看安装界面**最左下角**，务必把 **`Add python.exe to PATH`** 前面的小方框打上勾！
5. 点击上面的 **`Install Now`**，等进度条走完出现 `Setup was successful`，点 **Close** 关闭。

> ⚠️ **注意**：请安装 **Python 3.12**，不要去首页点最新的 `3.13 / 3.14`（缺少 `riichi` 预编译包会导致报错）。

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
3. **依次复制下面 4 条命令**，每次在窗口里**点一下鼠标右键即可粘贴**，然后按**回车**（每条等它跑完、重新出现闪烁光标后再粘下一条）：

**① 下载魂天道场代码（约 5 秒，默认走国内加速镜像）**
```powershell
git clone https://ghfast.top/https://github.com/iqichen/konten-dojo.git; cd konten-dojo
```
*(若已开代理或处于海外，也可直接用原站：`git clone https://github.com/iqichen/konten-dojo.git; cd konten-dojo`)*

**② 创建独立运行环境（约 5 秒）**
```powershell
python -m venv .venv
```

**③ 安装基础组件（约 1 分钟，默认全程走国内镜像 + 清华源）**
```powershell
./.venv/Scripts/python.exe -m pip install https://ghfast.top/https://github.com/shinkuan/Akagi/releases/download/v0.1.1-libriichi/riichi-0.1.1-cp312-none-win_amd64.whl
./.venv/Scripts/python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```
*(若你安装的是 Python 3.11，把第一条里的 `cp312` 改为 `cp311` 即可；海外或已开代理也可直接运行 `./.venv/Scripts/python.exe -m pip install -r requirements.txt`。)*

**④（仅 NVIDIA 独立显卡用户运行，无独显 / AMD 显卡请直接跳过此步！）安装显卡 10× 加速**
> 体积约 2GB，下载需要几分钟，耐心等待进度条走完即可。
> - **RTX 20 / 30 / 40 系及常规 N 卡**运行：
>   ```powershell
>   ./.venv/Scripts/python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128
>   ```
> - **RTX 50 系显卡**（如 5060/5070/5080/5090）把末尾换成 `cu130`：
>   ```powershell
>   ./.venv/Scripts/python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu130
>   ```

**⑤ 下载 Mortal-S42 AI 模型权重（约 80MB）**
- **国内直连镜像（推荐，无需魔法）**：
  ```powershell
  New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```
- **海外 / 代理原站备用**：
  ```powershell
  New-Item -ItemType Directory -Force weights | Out-Null; Invoke-WebRequest -Uri https://huggingface.co/haor/Mortal-S42/resolve/main/weights/s42-inference.pth -OutFile weights/s42-inference.pth
  ```
  *(也可直接在浏览器点击 [镜像直链下载 s42-inference.pth](https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth)，手动放进 `konten-dojo/weights/` 文件夹。)*

---

## 第四步：双击启动！

1. 上面全部跑完没有红字报错后，关掉 PowerShell 窗口。
2. 打开 `konten-dojo` 文件夹，双击里面的 **`启动魂天道场.bat`**。
3. 黑框会显示「正在检查更新 → 正在加载模型」，等 **5-10 秒**，浏览器就会**自动弹出魂天道场页面**！

> 💡 **小贴士**：
> - 以后每次玩直接双击 **`启动魂天道场.bat`** 就行，启动时还会**自动更新到最新版**。
> - 想放到桌面：右键 `启动魂天道场.bat` → 发送到桌面快捷方式；还可以右键桌面快捷方式 → 属性 → 更改图标，选中文件夹里的 `static/icon.ico`，桌面就会变成酷炫的金色「王」字牌图标！

---

## 第五步：安装雀魂实时 AI 复盘插件（可选，强烈推荐！）

如果你想在**雀魂游戏里点开历史牌谱直接看四家操作分、运气分和逐局恶手**：

1. 先给浏览器（Chrome / Edge 均可）安装 **Tampermonkey（篡改猴 / 油猴）** 扩展：
   - 点击打开 **[Tampermonkey 官网](https://www.tampermonkey.net/)** → 点页面上的 **「去商店」** 按钮跳转到对应浏览器扩展商店 → 点 **「获取 / 添加至浏览器」** 完成安装（也可直接在浏览器扩展商店搜索 `Tampermonkey` 安装）。
2. **重要（新版浏览器必做）**：打开浏览器扩展管理页（Chrome 地址栏输入 `chrome://extensions`，Edge 输入 `edge://extensions`）→ 确认篡改猴已开启 → 点 **「详细信息」** → 勾选开启 **「允许用户脚本」**。
3. 以上两步都完成后，点击一键安装链接（任选其一）：
   - [**国内镜像一键安装（推荐）**](https://ghfast.top/https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)
   - [**本地直装（需先启动魂天道场，零网络依赖）**](http://127.0.0.1:8765/konten-dojo.user.js)
   - [GitHub 原站备用](https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)
4. 浏览器会弹出油猴安装确认页，点击 **「安装」** 即可（以后脚本有新版本会自动更新，不用再手动装）。
5. 使用时：**先双击 `启动魂天道场.bat` 保持黑框开着** → 刷新雀魂网页 → 右上角会出现金色「王」字牌小图标 → 点开任意一局**已结束的历史牌谱回放**，面板会自动展开并秒出四家操作分与运气分！

---

## 常见问题与报错排查（遇到问题先看这里）

### 一、安装与启动问题

- **双击启动提示 `The system cannot find the path specified.`**
  说明前面没装 Python 或没勾选 `Add python.exe to PATH`，导致 `.venv` 没创建成功。按「第一步」装好 64 位 Python 3.12（勾选 PATH），重开 PowerShell 进入 `konten-dojo` 文件夹，重新运行「第三步」的 ② ③ ④ ⑤ 即可。
- **提示 `无法将“python”或“git”项识别为 cmdlet...`**
  装完 Python / Git 后，**必须把之前开着的 PowerShell 窗口关掉重新打开**才会生效；若重开仍无效，重新双击 Python 安装包点 `Modify` 勾选 `Add Python to environment variables`。
- **安装 `riichi` 报错缺少 Rust / Cargo，或提示 `is not a supported wheel on this platform`**
  说明电脑装的是 Python 3.13 / 3.14（或 32 位 Python）。请卸载高版本并按「第一步」安装 **64 位 Python 3.12**，然后删除旧的 `.venv` 文件夹重新执行 ② ③ 即可秒过。
- **装完 N 卡加速后黑框仍显示 CPU 运行（未启用 CUDA）**
  通常是第三步 ④ 被跳过或下载中断，导致仍在使用 CPU 版 `torch`。在 `konten-dojo` 目录下打开 PowerShell 强制重装 GPU 版即可：
  - RTX 20 / 30 / 40 系：`./.venv/Scripts/python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu128`
  - RTX 50 系：`./.venv/Scripts/python.exe -m pip install --force-reinstall torch --index-url https://download.pytorch.org/whl/cu130`
- **下载非常慢、连接超时（Timeout）或报 `ProxyError / SSL`**
  受国内网络或代理软件影响。① 代码和依赖可切换 `ghfast.top` 镜像与 GitHub 原站重试；② 模型权重 `s42-inference.pth` 可直接用浏览器点击[镜像直链](https://hf-mirror.com/haor/Mortal-S42/resolve/main/weights/s42-inference.pth)下载后手动放进 `konten-dojo/weights/` 文件夹。
- **报错 `Permission denied` 或启动自动更新失败**
  不要把项目放在 `C:\Program Files`、`D:\` 根目录或含中文/特殊符号的路径下。将整个 `konten-dojo` 文件夹移到纯英文普通目录（如 `D:\Mahjong\konten-dojo`）即可。
- **浏览器打不开 `http://127.0.0.1:8765` 或提示端口被占用**
  - 先检查任务栏是否已经开着一个旧的魂天道场黑框，关掉旧窗口再重新启动；
  - 若开启了全局网络代理，请把 `127.0.0.1` 和 `localhost` 加入代理的**直连 / 绕过列表**，避免本地回环流量被代理拦截。

### 二、网页更新与雀魂油猴插件问题

- **自动更新后网页界面错位、按钮无反应或仍显示旧版本号**
  浏览器缓存了旧版前端文件，在道场网页按 **`Ctrl + F5`** 强制刷新即可。
- **点击一键安装后卡在 Tampermonkey「脚本安装」页面一直转圈**
  说明油猴在后台拉取 `raw.githubusercontent.com` 时被国内网络拦截/超时。直接用下面任一办法即可秒装：
  1. **最稳（零网络依赖）**：打开篡改猴「管理面板 → 实用工具 → 从文件导入」，直接选中电脑里的 **`konten-dojo\scripts\konten-dojo.user.js`** 点安装；
  2. **本地服务直装**：先双击运行 `启动魂天道场.bat`，然后在浏览器打开 `http://127.0.0.1:8765/konten-dojo.user.js`；
  3. **国内镜像链接**：打开 `https://ghfast.top/https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js`。
- **点油猴脚本链接后直接下载了 `.user.js` 或提示「无法从此网站添加应用、扩展或用户脚本」**
  说明当前浏览器还没装好或未启用 Tampermonkey 扩展。请先完成「第五步」的第 1–2 步，再重新点击安装链接；也可在篡改猴「管理面板 → 实用工具 → 导入文件」中手动导入下载好的 `.user.js`（**切勿在文件夹里直接双击 `.user.js`**）。
- **雀魂右上角不显示金色「王」图标，或点开牌谱没反应**
  1. Chrome / Edge 新版必须在扩展管理页进入篡改猴「详细信息」并开启 **「允许用户脚本」**（若找不到此项，请先打开扩展管理页右上角的 **「开发者模式」**）；
  2. 刚装完脚本后需**刷新一次雀魂网页**；
  3. 复盘脚本仅在打开**已结束的历史牌谱回放**时自动抓谱，实时对局中不会触发。
- **雀魂面板提示「请先双击本地 启动魂天道场.bat」或本地连接被拦截**
  1. 确认本地黑框已打开并显示模型加载完成，然后点面板上的 **刷新**；
  2. 若浏览器弹出「是否允许访问本地网络 / `127.0.0.1`」或篡改猴弹出跨域请求确认，务必点击 **允许 / 始终允许域名**。

### 三、使用与性能问题

- **「500 盘精算」或「全局」终局四家复盘需要等多久？**
  独立 NVIDIA 显卡（CUDA）一般 **1–3 秒**即可完成；纯 CPU 模式下，500 盘精算会自动调整为 200 盘，终局四家深度复盘约需 **10–20 秒**，属于正常推演耗时（精算中切题或切页会自动立即中止，不会后台空转）。
- **怎么导入天凤牌谱复盘？**
  直接复制天凤牌谱链接（如 `tenhou.net/0/?log=...`）或纯 log ID，粘贴到道场右侧「牌谱」页顶部的输入框点 **复盘**，免登录自动拉取四家算分并归档，同样支持一键 **错题本 / 何切 / 接管**。

---

[返回项目主页 README](../README.md)
