"""Standalone Satori 3.0 loader. No repository imports or sys.path mutation."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys
from threading import RLock

_LOCK = RLock()
_REQUIRED = {"satori3_engine.py", "engine.py", "_assets.py", "ftt.py", "protocol.py",
             "mikiri_runtime.py", "libmikiri_c.dll", "mikiri.json",
             "riichi-4p-2613.safetensors", "MODEL-LICENSE.txt", "MIKIRI-LICENSE.txt",
             "calibration.json", "config.json", "MODEL_CARD.md", "manifest.json"}


def digest(path):
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_bundle(bundle_dir=None, *, expected_sha256=None):
    """Check every payload and the manifest. Optionally pin SHA256SUMS externally."""
    root = Path(bundle_dir or Path(__file__).parent).resolve()
    index = root/"SHA256SUMS"
    if index.is_symlink() or (expected_sha256 is not None and digest(index) != expected_sha256):
        raise ValueError("Untrusted checksum index")
    hashes = {}
    for line in index.read_text(encoding="utf8").splitlines():
        checksum, name = line.split("  ", 1)
        if name in hashes or Path(name).name != name or len(checksum) != 64:
            raise ValueError("Invalid checksum entry")
        hashes[name] = checksum
    files = set()
    for path in root.iterdir():
        if path.name == "__pycache__" and path.is_dir() and not path.is_symlink():
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Unexpected bundle entry {path.name}")
        files.add(path.name)
    if not _REQUIRED <= hashes.keys() or files != set(hashes) | {"SHA256SUMS"}:
        raise ValueError("Missing or untracked bundle files")
    for name, checksum in hashes.items():
        if digest(root/name) != checksum:
            raise ValueError(f"Checksum mismatch for {name}")
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf8"))
    hashes.pop("manifest.json")
    if manifest["sha256"] != hashes or manifest["version"] != "3.0":
        raise ValueError("Manifest mismatch")
    return True


def load_engine(bundle_dir, device="auto", bot=None):
    root = Path(bundle_dir).resolve()
    verify_bundle(root)
    config = json.loads((root/"config.json").read_text(encoding="utf8"))
    # Treat engine.py as a private package so all sibling imports stay local.
    name = "_satori3_" + sha256(str(root).encode()).hexdigest() + digest(root/"SHA256SUMS")
    with _LOCK:
        if name not in sys.modules:
            spec = spec_from_file_location(name, root/"engine.py", submodule_search_locations=[str(root)])
            module = module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            except BaseException:
                sys.modules.pop(name, None)
                raise
        engine = sys.modules[name].Satori3Engine
    return engine(root, device=device, bot=config["default_bot"] if bot is None else bot)
