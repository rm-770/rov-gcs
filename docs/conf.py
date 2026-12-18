"""Sphinx configuration. Build with: python -m sphinx -b html docs docs/_build/html"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

project = "AAST Triton ROVs - Ground Control Station"
extensions = ["sphinx.ext.autodoc", "sphinx.ext.napoleon", "sphinx.ext.viewcode"]
# Libraries that need hardware or a display are faked, so the docs build anywhere.
autodoc_mock_imports = ["pygame", "pynput", "cv2", "serial", "PySide6", "pymavlink"]
autodoc_member_order = "bysource"
html_theme = "alabaster"