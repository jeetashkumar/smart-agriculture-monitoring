import os
from pathlib import Path
from urllib.parse import quote

import cv2
from dotenv import load_dotenv

load_dotenv()

ip = os.getenv("CAMERA_IP")
username = quote(os.getenv("CAMERA_USERNAME", "admin"), safe="")
password = quote(os.getenv("CAMERA_PASSWORD", ""), safe="")
port = os.getenv("CAMERA_RTSP_PORT", "554")
channel = os.getenv("CAMERA_CHANNEL", "1")
subtype = os.getenv("CAMERA_SUBTYPE", "1")

if not ip or not password:
    raise SystemExit("Set CAMERA_IP and CAMERA_PASSWORD in .env first.")

url = (
    f"rtsp://{username}:{password}@{ip}:{port}"
    f"/cam/realmonitor?channel={channel}&subtype={subtype}"
)

os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

print("Connecting to camera RTSP stream...")

cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)

try:
    if not cap.isOpened():
        raise RuntimeError("Could not open RTSP stream.")

    success, frame = cap.read()

    if not success or frame is None:
        raise RuntimeError("Connected, but could not read a video frame.")

    output = Path("test_images/camera_test.jpg")
    output.parent.mkdir(parents=True, exist_ok=True)

    if not cv2.imwrite(str(output), frame):
        raise RuntimeError("Could not save captured frame.")

    height, width = frame.shape[:2]
    print("SUCCESS: Camera video frame received!")
    print(f"Resolution: {width}x{height}")
    print(f"Saved image: {output}")

finally:
    cap.release()
