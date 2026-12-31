# Satori 3.1 ｜ 魂天道场 v5.4.4 模型说明

**[Miai Mahjong by nanomena](https://riichi.miai.moe/)**

Copyright (c) 2026 nanomena

## 模型来源与授权

原始四人麻将权重 `riichi-4p-2613.safetensors` 保持不变，未微调、蒸馏或量化。权重依 [Miai Model License 1.0](models/satori-3.0/MODEL-LICENSE.txt) 分发。再分发时请保留原许可证、版权声明与上述署名链接，衍生模型须沿用同一许可并说明修改及蒸馏情况。Mikiri 原生库与 Python 绑定保留 [MIT 声明](models/satori-3.0/MIKIRI-LICENSE.txt)。项目与原作者无背书关系。

## 推理与评分

两平台使用 Mikiri `c1d6fb4fe4d76a2f1bffefab60ea44ac331a0d9a`。Windows 以 MSVC 静态链接 CRT，支持 AVX2 和 FMA 时使用上游向量内核，其余设备使用 x64 基础实现。仅选择动作时可传 `outcome=False`。复盘、提示、出题评分与解析保留完整输出。

- Miai / Mikiri FTT 使用行动席可见的 MJAI 事件流，默认策略 C 偏向避四。Windows 支持 PyTorch BF16 CUDA 与原生 CPU DLL。Apple Silicon 使用 CPU Accelerate，无需 Xcode、CMake、PyTorch 或本地编译，暂不支持 Intel、Rosetta 和 MPS。
- 原生动作空间为 684，界面使用可执行编号 0–681。立直和宣言牌构成一个动作。首选 Q 为 0，其余为负的校准相对损失。采用 C 策略专属校准，按原生损失分档。≤0.014 pt 为妙手，≥0.070 pt 为恶手，中间为本手。
- 速、形基于向听、有效进张及听口，和、番、守、控来自和牌概率、打点、安全与损失控制。六轴各自固定 0–100 分，不能相加还原 Q。
- 别家危险度结合公开牌况与非线性校准后的 Satori 即铳率，表示听牌压力，不能直接解读为听牌概率。放铳均损由模型估计。进攻路线为立直、默听、副露各自的和牌概率。没有即时切牌风险依据时留空。
- 点击 500 盘后，推演仅按公开信息采样，同一世界配对比较。有限样本有误差。无历史的旧存档只能查看原评分和规则解释。

## 完整性

运行 `python auto_update.py --weights-only`。更新器先验证 `SHA256SUMS` 的 SHA-256，再逐项校验模型、配置、代码、原生库与授权文件。两平台的牌谱和 API 均使用 `satori-3.1`。旧牌谱可在牌谱库点「重评」。

- Windows x64 使用 `satori-3.1`（`libmikiri_c.dll`，`BUNDLE_SHA256`: `641691fd57eb98f8e242021d3edf1e0c8cb4dffedb1f1a4902aa131bc465b964`）；Apple Silicon 使用 `satori-3.1-macos-arm64`（`libmikiri_c.dylib`，`BUNDLE_SHA256`: `318bed0ed2ef4657809b83d175e725b0171d013b2364c20ec563772f5258686e`）。
- 原始权重的 SHA-256 为 `18fcb4e40aab77cb4d652614c27719f87ad446c97b5a6a218fa3cb1c30ef6a69`。Windows 可从 `models/satori-3.0/` 自动复制匹配的文件，节省 49.1 MiB 下载。
- 离线包解压到 `models/<发布标签>/`，`BUNDLE_SHA256.txt` 留在目录外。若 Gatekeeper 拦截，确认来源与校验结果后可运行 `xattr -dr com.apple.quarantine models/satori-3.1-macos-arm64`。

## 发布核对

在对应平台运行 `python -B scripts/build_native_bundle.py --platform win-x64` 或 `--platform macos-arm64`。CI 仅生成候选包。两平台通过原生测试后，分别核对 `SHA256SUMS` 的 SHA-256 与 CI 输出，将确认值写入 `backend/ai/satori_identity.py` 的 `WIN_BUNDLE_SHA256` 和 `MACOS_BUNDLE_SHA256`。任一平台缺少自身摘要时，该平台拒绝下载和加载。按各自标签同步发布包内各文件，保留 3.0 目录与授权文件。
