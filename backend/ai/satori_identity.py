"""Product identity. The checksum pin must ship independently of the bundle."""
import re
from typing import Final

from backend import ROOT

MODEL_VERSION: Final = "3.0"
MODEL_TAG: Final = f"satori-{MODEL_VERSION}"
MODEL_DISPLAY_NAME: Final = f"Satori {MODEL_VERSION}"
MODEL_DIR: Final = ROOT / "models" / MODEL_TAG
DEFAULT_BOT: Final = "C"
BUNDLE_SHA256: Final = "8638c2fcec37f0ec411faebbac2068e2b9981a89cab4362454b94e25f2b92db0"
WEIGHTS_PATH: Final = MODEL_DIR / "riichi-4p-2613.safetensors"
WEIGHTS_SHA256: Final = "18fcb4e40aab77cb4d652614c27719f87ad446c97b5a6a218fa3cb1c30ef6a69"


def format_model_name(tag: str | None) -> str:
    """Format an internal model tag (e.g. 'satori-3.0') for user-facing display."""
    if not tag or tag in (MODEL_TAG, MODEL_DISPLAY_NAME):
        return MODEL_DISPLAY_NAME
    match = re.fullmatch(r"satori[-\s]?(\d+(?:\.\d+)*)", str(tag).strip(), re.I)
    return f"Satori {match.group(1)}" if match else str(tag)
