# Satori 3.0

Miai Mahjong by nanomena — https://riichi.miai.moe/
Copyright (c) 2026 nanomena

The original riichi-4p-2613.safetensors weights are redistributed unchanged under the
Miai Model License 1.0 in MODEL-LICENSE.txt. Satori did not fine-tune,
distill, quantize or otherwise modify these weights. The Mikiri DLL and
Python binding retain their MIT notice in MIKIRI-LICENSE.txt.

Satori adds a PyTorch BF16 inference implementation, session and batch
management, MJAI action mapping, outcome decoding and statistical calibration.
The calibration changes displayed estimates only. It was fitted for bot
C. Other bot profiles share this scale without independent validation.
The selected default is C. No endorsement is implied.

## Runtime

Windows x64, Python 3.11+ and NumPy. CUDA additionally needs a BF16-capable
GPU and a PyTorch build with grouped-query attention. Both paths use the
bundled DLL for MJAI projection. No repository checkout is needed.

Import satori3_engine.py from this folder and call verify_bundle(), then
load_engine(bundle_dir, device="auto", bot=None). Select "cpu" for DLL only.
The SHA256SUMS digest in the external configuration can be supplied to
verify_bundle as expected_sha256. Keep that configuration separately.
