import os
from dotenv import load_dotenv
from onvif import ONVIFCamera

load_dotenv()

IP = os.getenv("CAMERA_IP")
USERNAME = os.getenv("CAMERA_USERNAME", "admin")
PASSWORD = os.getenv("CAMERA_PASSWORD")

if not IP or not PASSWORD:
    raise SystemExit("Set CAMERA_IP and CAMERA_PASSWORD in .env")

print(f"Connecting to ONVIF service at {IP}:80")

try:
    camera = ONVIFCamera(
        IP,
        80,
        USERNAME,
        PASSWORD
    )

    print("ONVIF connection successful!")

    media = camera.create_media_service()

    profiles = media.GetProfiles()

    print(f"\nFound {len(profiles)} media profiles.")

    for index, profile in enumerate(profiles):
        print(f"\nProfile {index + 1}: {profile.Name}")
        print(f"Token: {profile.token}")

        request = media.create_type("GetSnapshotUri")
        request.ProfileToken = profile.token

        result = media.GetSnapshotUri(request)

        print("SNAPSHOT URL:")
        print(result.Uri)

except Exception as error:
    print("\nONVIF ERROR:")
    print(type(error).__name__, error)