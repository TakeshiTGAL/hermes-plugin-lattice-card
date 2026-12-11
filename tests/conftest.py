"""Load the plugin as a package so relative imports resolve."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = "lattice_card_pkg"


def _load() -> None:
    if PKG in sys.modules and getattr(sys.modules[PKG], "__file__", None):
        return
    spec = importlib.util.spec_from_file_location(
        PKG,
        ROOT / "__init__.py",
        submodule_search_locations=[str(ROOT)],
    )
    module = importlib.util.module_from_spec(spec)
    module.__package__ = PKG
    module.__path__ = [str(ROOT)]
    sys.modules[PKG] = module
    spec.loader.exec_module(module)


_load()
