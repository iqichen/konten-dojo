# Satori 3.0 ｜ 魂天道场 v5.2.3 模型说明

**[Miai Mahjong by nanomena](https://riichi.miai.moe/)**

Copyright (c) 2026 nanomena

## 模型来源与授权

原始四人麻将权重 `riichi-4p-2613.safetensors` 保持不变，未微调、蒸馏或量化。权重依 [Miai Model License 1.0](models/satori-3.0/MODEL-LICENSE.txt) 分发。再分发时请保留原许可证、版权声明与上述署名链接，衍生模型须沿用同一许可并说明修改及蒸馏情况。Mikiri 官方 DLL 与 Python 绑定保留 [MIT 声明](models/satori-3.0/MIKIRI-LICENSE.txt)。项目与原作者无背书关系。

## 推理与评分

- Miai / Mikiri FTT 使用行动席可见的 MJAI 事件流，默认策略 C 偏向避四。支持 PyTorch BF16 CUDA 与官方 CPU DLL。两条路径均需完整模型包。
- 原生动作空间为 684，界面使用可执行编号 0–681。立直和宣言牌构成一个动作。首选 Q 为 0，其余为负的校准相对损失。采用 C 策略专属校准，按原生损失分档。≤0.014 pt 为妙手，≥0.070 pt 为恶手，中间为本手。
- 速、形基于向听、有效进张及听口，和、番、守、控来自和牌概率、打点、安全与损失控制。六轴各自固定 0–100 分，不能相加还原 Q。
- 别家危险度结合公开牌况与非线性校准后的 Satori 即铳率，表示听牌压力，不能直接解读为听牌概率。放铳均损由模型估计。进攻路线为立直、默听、副露各自的和牌概率。没有即时切牌风险依据时留空。
- 点击 500 盘后，推演仅按公开信息采样，同一世界配对比较。有限样本有误差。无历史的旧存档只能查看原评分和规则解释。

## 完整性

运行 `python auto_update.py --weights-only`。更新器先验证 `SHA256SUMS` 的 SHA-256 固定值 `8638c2fcec37f0ec411faebbac2068e2b9981a89cab4362454b94e25f2b92db0`，再逐项校验模型、配置、代码、DLL 与授权文件。
