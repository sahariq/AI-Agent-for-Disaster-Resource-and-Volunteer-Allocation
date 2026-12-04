import sys
from pathlib import Path

# Make the AI-Agent-System packages importable without `pip install -e .`
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
