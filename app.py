import sys
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent
# A Hugging Face Space installs requirements.txt but does not install this
# project in editable mode, so both import styles used in api.py need a path.
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from src.chatbot.api import app  # noqa: E402  (path setup must happen first)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=7860)
