import os
import runpy
from pathlib import Path


ROOT = Path(__file__).resolve().parent
MODEL = ROOT / "models" / "card_model.json"

if not MODEL.is_file():
    raise FileNotFoundError(f"HarvestHand recognition model not found: {MODEL}")

os.chdir(ROOT)
os.environ["HARVESTHAND_CARD_MODEL"] = str(MODEL)
runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
