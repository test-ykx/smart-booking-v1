import sys
from pathlib import Path

# The pytest console script does not put the project root on sys.path in CI.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
