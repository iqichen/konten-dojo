"""Identity shared by inference, the API and archived reviews."""
from typing import Final

from backend import ROOT

MODEL_VERSION: Final = "2.0"
MODEL_TAG: Final = f"Satori {MODEL_VERSION}"
MODEL_DIR = ROOT / "models" / f"satori-{MODEL_VERSION}"
WEIGHTS_PATH = MODEL_DIR / "model.pt"
WEIGHTS_SHA256 = "2faaa3607a9f55076d4ce5ccd0f3173a9be59b365ffb06ec4c2853b42f630875"
