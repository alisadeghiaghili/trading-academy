"""Test configuration: make the shared/ package importable without PYTHONPATH."""

import sys
from pathlib import Path

_SHARED_ROOT = Path(__file__).resolve().parents[1]
if str(_SHARED_ROOT) not in sys.path:
    sys.path.insert(0, str(_SHARED_ROOT))