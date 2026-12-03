import os
from pathlib import Path

import requests
from requests.auth import HTTPDigestAuth
from dotenv import load_dotenv

load_dotenv()

ip = os.getenv("CAMERA_IP")
username = os.getenv("CAMERA_USERNAME", "admin")
password = os.getenv("CAMERA_PASSWORD")

if not ip or not password:
    raise SystemExit("CAMERA_IP or CAMERA_PASSWORD missing from .env")

urls = [
    f"http://{ip}:80/onvifsnapshot/media_service/snapshot?channel=1&subtype=1",
    f"http://{ip}:80/onvifsnapshot/media_service/snapshot?channel=1&subtype=0",
]

for index, url in enumerate(urls, start=1):
    print(f"\nTesting profile {index}...")

    try:
        response = requests.get(
            url,
            auth=HTTPDigestAuth(username, password),
            timeout=20
        )

        print("HTTP status:", response.status_code)
        print("Content-Type:", response.headers.get("Content-Type"))
        print("Response size:", len(response.content), "bytes")

        if response.status_code == 200 and response.content.startswith(b"\xff\xd8"):
            output = Path(f"imou_snapshot_profile_{index}.jpg")
            output.write_bytes(response.content)
            print("SUCCESS: JPEG saved:", output)
        else:
            print("Not a JPEG.")
            print(response.text[:1000])

    except requests.RequestException as error:
        print("Request failed:", error)