"""Product identity. The checksum pin must ship independently of the bundle."""
import re
import sys
from typing import Final

from backend import MODEL_DISPLAY_NAME, MODEL_TAG, MODEL_VERSION, ROOT

DEFAULT_BOT: Final = "C"

WIN_RELEASE_TAG: Final = MODEL_TAG
MACOS_RELEASE_TAG: Final = f"{MODEL_TAG}-macos-arm64"
# Both pins are verified from GitHub Actions run 52870809351.
WIN_BUNDLE_SHA256: Final = "641691fd57eb98f8e242021d3edf1e0c8cb4dffedb1f1a4902aa131bc465b964"
MACOS_BUNDLE_SHA256: Final = "318bed0ed2ef4657809b83d175e725b0171d013b2364c20ec563772f5258686e"


def platform_bundle_spec(system=None, machine=None):
    """Select by OS at import. Pass the Python architecture before updating or loading."""
    if (system or sys.platform).lower() == "darwin":
        if machine is not None and machine != "arm64":
            raise ValueError("需要 Apple Silicon 和原生 arm64 Python 3.12，不支持 Intel 或 Rosetta")
        return MACOS_RELEASE_TAG, MACOS_BUNDLE_SHA256
    return WIN_RELEASE_TAG, WIN_BUNDLE_SHA256


RELEASE_TAG, BUNDLE_SHA256 = platform_bundle_spec()
MODEL_DIR: Final = ROOT / "models" / RELEASE_TAG
WEIGHTS_PATH: Final = MODEL_DIR / "riichi-4p-2613.safetensors"
WEIGHTS_SHA256: Final = "18fcb4e40aab77cb4d652614c27719f87ad446c97b5a6a218fa3cb1c30ef6a69"


def format_model_name(tag: str | None) -> str:
    """Format an internal model tag (e.g. 'satori-3.1') for user-facing display."""
    if not tag or tag in (MODEL_TAG, MODEL_DISPLAY_NAME):
        return MODEL_DISPLAY_NAME
    match = re.fullmatch(r"satori[-\s]?(\d+(?:\.\d+)*)", str(tag).strip(), re.I)
    return f"Satori {match.group(1)}" if match else str(tag)
