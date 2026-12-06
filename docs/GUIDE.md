# <img src="logo.svg" width="26" align="absmiddle" alt="魂天道场" /> 魂天道场 · 零基础萌新保姆级安装教程（Windows）

> 就算你从来没写过代码、没装过 Python，跟着下面 **5 步** 一步步点鼠标、复制粘贴，大概 **5-10 分钟** 就能跑起来！  
> 也可以直接跟着看视频操作：[**UP主的B站安装视频教程（后半段）**](https://www.bilibili.com/video/BV1L1Cuz1EJL/)
>
> **UP主推荐**：如已安装本地 AI 工具（如 Codex / Claude Code / DeepSeek Harness / Antigravity 等），直接把本仓库地址交给本地 AI 自动完成部署与排错最省心。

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
>   ./.venv/Scripts/python.exe -m pip install torch --index-url https://download.pytorch.org/whl/cu128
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
2. **重要（新版浏览器必做）**：打开浏览器扩展管理页（Chrome 地址栏输入 `chrome://extensions`，Edge 输入 `edge://extensions`）→ 确认篡改猴已开启 → 点 **「详细信息」** → **勾选开启「允许用户脚本」**（若无此项，请打开页面右上角的「开发者模式」）。不勾选的话脚本不会生效！
3. 以上两步都完成后，再点击一键安装链接：[**👉 点我一键安装魂天道场复盘脚本**](https://raw.githubusercontent.com/iqichen/konten-dojo/main/scripts/konten-dojo.user.js)
4. 浏览器会弹出油猴安装确认页，点击 **「安装」** 即可（以后脚本有新版本会自动更新，不用再手动装）。
   - *注：如果点链接后浏览器提示「无法从此网站添加应用、扩展或用户脚本」或把 `.user.js` 直接下载到了电脑，说明当前浏览器还没装好/启用篡改猴扩展；请先按第 1–2 步装好并启用篡改猴，再重新点链接（或打开篡改猴「管理面板 → 实用工具 → 导入文件」选中下载好的 `.user.js`，**不要在文件夹里直接双击 `.user.js`**）。*
5. 使用时：**先双击 `启动魂天道场.bat` 保持黑框开着** → 刷新雀魂网页 → 右上角会出现金色「王」字牌小图标 → 点开任意一局**已结束的历史牌谱回放**，面板会自动展开并秒出四家操作分与运气分！

---

## ❓ 常见报错排查（遇到问题先看这里）

- **双击启动提示 `The system cannot find the path specified.`**
  说明前面没装 Python 或没勾选 `Add python.exe to PATH`，导致 `.venv` 没创建成功。按「第一步」装好 Python 3.12（勾选 PATH），然后进入 `konten-dojo` 文件夹打开 PowerShell，重新跑「第三步」的 ② ③ ④ ⑤ 即可。
- **提示 `无法将“python”或“git”项识别为 cmdlet...`**
  装完 Python / Git 后，**必须把之前开着的 PowerShell 窗口关掉重新打开**才会生效；如果重开还不行，重新双击 Python 安装包点 `Modify` 勾选 `Add Python to environment variables`。
- **下载非常慢或报连接超时（Timeout / ConnectionError）**
  下载 GitHub 代码和 HuggingFace 模型权重受国内网络波动影响，开启游戏加速器（加速 GitHub/学术）或网络代理后重试即可。
- **安装 `riichi` 时报错提示缺少 Rust / Cargo**
  说明电脑装的是 Python 3.13 或 3.14。卸载高版本并按「第一步」安装 **Python 3.12** 即可秒过。
- **雀魂右上角提示「⚠ 请先双击本地 启动魂天道场.bat」**
  本地黑框窗口没开或被关掉了。双击打开 `启动魂天道场.bat` 等模型加载完成后，点面板上的 **`🔄 刷新`** 按钮即可立即出分。

---

[⬅️ 返回项目主页 README](../README.md)
