"""Load earlier modules with their own relative imports from a pinned Git snapshot."""
import importlib
import io
from pathlib import Path
import subprocess
import sys
import types
import zipfile


def previous(work,revision,name):
    root = Path(__file__).resolve().parents[1]
    package = "_fixture_"+revision
    folder = work/package
    if not folder.exists():
        data = subprocess.check_output(["git","archive","--format=zip",revision,"src/skynet"],cwd=root)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(folder)
    module = types.ModuleType(package)
    module.__path__ = [str(folder/"src/skynet")]
    sys.modules[package] = module
    try:
        return importlib.import_module(package+"."+name)
    finally:
        for key in list(sys.modules):
            if key==package or key.startswith(package+"."):
                del sys.modules[key]
