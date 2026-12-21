"""Read the approved local bundle. Never search for an alternate model."""
import hashlib
import json
from pathlib import Path

import torch

from .satori_identity import MODEL_TAG, MODEL_VERSION, WEIGHTS_SHA256
from .satori_network import ACTION_SPACE, COMPONENTS, OUTCOME_COMPONENTS, OBS_CHANNELS, OBS_WIDTH


def validate_metadata(folder: Path, size: int) -> None:
    manifest = json.loads((folder / "manifest.json").read_bytes())
    raw_config = (folder / "config.json").read_bytes()
    files = manifest.get("files")
    if (manifest.get("format") != "pytorch-state-dict" or manifest.get("version") != MODEL_VERSION
            or manifest.get("size") != size or manifest.get("sha256") != WEIGHTS_SHA256
            or not isinstance(files, dict) or files.get("model.pt") != WEIGHTS_SHA256
            or files.get("config.json") != hashlib.sha256(raw_config).hexdigest()):
        raise ValueError(f"{MODEL_TAG} 发布清单与权重不匹配")
    config = json.loads(raw_config)
    expected = dict(schema_version=f"satori-{MODEL_VERSION}", architecture="Satori2Network",
                    observation_version=4, observation_shape=[OBS_CHANNELS, OBS_WIDTH],
                    action_space=ACTION_SPACE, phi=1024, vis_ctx=27,
                    components=["Encoder", "SatoriV21Head", "OpponentBeliefHead", "MahjongGRP"],
                    attribution=list(COMPONENTS), outcomes=list(OUTCOME_COMPONENTS))
    if any(config.get(k) != v for k, v in expected.items()):
        raise ValueError(f"{MODEL_TAG} 模型配置与推理引擎不兼容")


def load_parameters(weights_path: str | Path) -> dict:
    path = Path(weights_path)
    if not path.is_file():
        raise FileNotFoundError(f"未找到 {MODEL_TAG} 权重文件 {path}")
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        if digest.hexdigest() != WEIGHTS_SHA256 or path.name != "model.pt":
            raise ValueError(f"{MODEL_TAG} 权重校验失败，请恢复完整模型包")
        validate_metadata(path.parent, stream.tell())
        stream.seek(0)
        return torch.load(stream, map_location="cpu", weights_only=True)["state_dict"]
