"""Product identity. The checksum pin must ship independently of the bundle."""
from typing import Final

from backend import ROOT

MODEL_VERSION: Final = "3.0"
MODEL_TAG: Final = "satori-3.0"
MODEL_DIR: Final = ROOT / "models" / MODEL_TAG
DEFAULT_BOT: Final = "C"
BUNDLE_SHA256: Final = "8638c2fcec37f0ec411faebbac2068e2b9981a89cab4362454b94e25f2b92db0"
WEIGHTS_PATH: Final = MODEL_DIR / "riichi-4p-2613.safetensors"
WEIGHTS_SHA256: Final = "18fcb4e40aab77cb4d652614c27719f87ad446c97b5a6a218fa3cb1c30ef6a69"

LEGACY_MODEL_VERSION: Final = "2.0"
LEGACY_MODEL_TAG: Final = "Satori 2.0"
LEGACY_MODEL_TAGS: Final = frozenset((LEGACY_MODEL_TAG, "satori-2.0"))
