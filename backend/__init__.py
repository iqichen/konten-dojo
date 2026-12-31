"""Konten Dojo application. Importing this package never loads a model."""
from pathlib import Path
from typing import Final

APP_VERSION = "5.4.4"
MODEL_VERSION: Final = "3.1"
MODEL_TAG: Final = f"satori-{MODEL_VERSION}"
MODEL_DISPLAY_NAME: Final = f"Satori {MODEL_VERSION}"
ROOT = Path(__file__).resolve().parent.parent
