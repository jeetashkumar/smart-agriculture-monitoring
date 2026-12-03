import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value

DATABASE_URL = required("DATABASE_URL")
FIREBASE_CREDENTIALS = str((BASE_DIR / os.getenv(
    "FIREBASE_CREDENTIALS", "credentials/firebase-service-account.json"
)).resolve())
FIREBASE_STORAGE_BUCKET = required("FIREBASE_STORAGE_BUCKET")
FIREBASE_DATABASE_URL = required("FIREBASE_DATABASE_URL")
INCOMING_PREFIX = os.getenv("FIREBASE_INCOMING_PREFIX", "agriculture/incoming").strip("/")
PROCESSED_PREFIX = os.getenv("FIREBASE_PROCESSED_PREFIX", "agriculture/processed").strip("/")
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "5"))
LOCAL_TEMP_DIR = BASE_DIR / os.getenv("LOCAL_TEMP_DIR", "temp_uploads")
LOCAL_TEMP_DIR.mkdir(parents=True, exist_ok=True)
