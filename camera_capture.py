import os
import time
import logging
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import cv2
import requests
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

CAMERA_IP = os.getenv("CAMERA_IP")
USERNAME = quote(os.getenv("CAMERA_USERNAME", "admin"), safe="")
PASSWORD = quote(os.getenv("CAMERA_PASSWORD", ""), safe="")
PORT = os.getenv("CAMERA_RTSP_PORT", "554")
CHANNEL = os.getenv("CAMERA_CHANNEL", "1")
SUBTYPE = os.getenv("CAMERA_SUBTYPE", "1")

INTERVAL = int(os.getenv("CAMERA_CAPTURE_INTERVAL", "10"))
API_URL = os.getenv(
    "CAMERA_API_URL", "http://127.0.0.1:8000"
)

RTSP_URL = (
    f"rtsp://{USERNAME}:{PASSWORD}@{CAMERA_IP}:{PORT}"
    f"/cam/realmonitor?channel={CHANNEL}&subtype={SUBTYPE}"
)

SAVE_DIR = Path("captured_frames")
SAVE_DIR.mkdir(parents=True, exist_ok=True)

def upload_frame(image_path):
    try:
        with open(image_path, "rb") as image:
            response = requests.post(
                f"{API_URL}/api/v1/images/upload",
                files={
                    "file": (
                        image_path.name,
                        image,
                        "image/jpeg"
                    )
                },
                data={
                    "farm_id": "farm_001",
                    "field_id": "field_001",
                    "camera_id": "camera_001",
                    "captured_at": datetime.now().astimezone().isoformat()
                },
                timeout=60
            )

        response.raise_for_status()
        logging.info("Uploaded: %s", response.json())

    except requests.RequestException as exc:
        logging.error("Upload failed: %s", exc)


def run_camera():
    while True:
        cap = None

        try:
            logging.info("Connecting to camera...")
            cap = cv2.VideoCapture(RTSP_URL, cv2.CAP_FFMPEG)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            if not cap.isOpened():
                raise RuntimeError("Could not open RTSP stream")

            logging.info("Camera connected successfully")

            while True:
                success, frame = cap.read()

                if not success or frame is None:
                    raise RuntimeError("Camera frame unavailable")

                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                image_path = SAVE_DIR / f"frame_{timestamp}.jpg"

                if not cv2.imwrite(
                    str(image_path),
                    frame,
                    [cv2.IMWRITE_JPEG_QUALITY, 90]
                ):
                    raise RuntimeError("Could not save image")

                logging.info(
                    "Saved %s | Resolution: %s",
                    image_path,
                    frame.shape
                )

                upload_frame(image_path)

                time.sleep(INTERVAL)

        except Exception as exc:
            logging.error("Camera error: %s", exc)
            time.sleep(5)

        finally:
            if cap is not None:
                cap.release()


if __name__ == "__main__":
    if not CAMERA_IP or not PASSWORD:
        raise SystemExit("Set CAMERA_IP and CAMERA_PASSWORD in .env")

    run_camera()
