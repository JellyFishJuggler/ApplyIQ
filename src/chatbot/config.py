import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Every persistent store lives under this one directory so a single mounted
# volume keeps the whole application state across deploys.
DATA_DIR = Path(os.getenv("DATA_DIR", Path.home() / ".local/share/chatbot_data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

ENV = os.getenv("ENV", "development").lower()
IS_PRODUCTION = ENV == "production"

# langchain-google-genai reads GOOGLE_API_KEY. Older local setups used
# GEMINI_API_KEY, so keep accepting it as a fallback.
if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
