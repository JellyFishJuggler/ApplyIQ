import os

from dotenv import load_dotenv

load_dotenv()

ENV = os.getenv("ENV", "development").lower()
IS_PRODUCTION = ENV == "production"

# langchain-google-genai reads GOOGLE_API_KEY. Older local setups used
# GEMINI_API_KEY, so keep accepting it as a fallback.
if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
