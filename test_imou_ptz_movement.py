
# import os
# import time
# import logging
# from dotenv import load_dotenv
# from onvif import ONVIFCamera

# load_dotenv()

# IP = os.getenv("CAMERA_IP", "192.168.100.2")
# PORT = int(os.getenv("CAMERA_PORT", "80"))
# USER = os.getenv("CAMERA_USERNAME", "admin")
# PASSWORD = os.getenv("CAMERA_PASSWORD", "")

# logging.basicConfig(level=logging.INFO)

# camera = None
# ptz = None
# profile_token = None


# def stop_camera():
#     global ptz, profile_token

#     if ptz is None or profile_token is None:
#         return

#     try:
#         req = ptz.create_type("Stop")
#         req.ProfileToken = profile_token
#         req.PanTilt = True
#         req.Zoom = False
#         ptz.Stop(req)
#         print("STOP sent.")
#     except Exception as exc:
#         print("STOP ERROR:", repr(exc))


# try:
#     print("Connecting to ONVIF...")
#     camera = ONVIFCamera(IP, PORT, USER, PASSWORD)

#     media = camera.create_media_service()
#     ptz = camera.create_ptz_service()

#     profiles = media.GetProfiles()
#     profile = next(
#         (p for p in profiles if getattr(p, "PTZConfiguration", None)),
#         None
#     )

#     if profile is None:
#         raise RuntimeError("No profile with PTZ configuration.")

#     profile_token = profile.token

#     print("Connected:", IP)
#     print("Profile:", profile_token)

#     print("\nKeep the camera visible.")
#     input("Press ENTER to move RIGHT...")

#     request = ptz.create_type("ContinuousMove")
#     request.ProfileToken = profile_token
#     request.Velocity = {
#     "PanTilt": {
#         "x": 0.15,
#         "y": 0.0
#     }
#     }
#     request.Timeout = "PT1S"

#     print("\nSending ContinuousMove...")
#     response = ptz.ContinuousMove(request)
#     print("Response:", repr(response))

#     print("Waiting 2 seconds...")
#     time.sleep(2)

#     stop_camera()

#     print("\nMovement test finished.")

# except Exception as exc:
#     print("\nERROR:", repr(exc))

# finally:
#     stop_camera()
#     print("Test closed.")

















import os
import sys
import cv2
import time
import argparse
import logging

from pathlib import Path
from datetime import datetime
from urllib.parse import quote
from dotenv import load_dotenv
from onvif import ONVIFCamera


# ============================================================
# CONFIGURATION
# ============================================================

load_dotenv()

CAMERA_IP = os.getenv("CAMERA_IP", "192.168.100.2")
CAMERA_PORT = int(os.getenv("CAMERA_PORT", "80"))
CAMERA_USERNAME = os.getenv("CAMERA_USERNAME", "admin")
CAMERA_PASSWORD = os.getenv("CAMERA_PASSWORD", "")

RTSP_URL = os.getenv("CAMERA_RTSP_URL", "").strip()

PAN_SPEED = abs(float(os.getenv("PTZ_PAN_SPEED", "0.15")))

# Provisional value. Calibrate this for an approximately 90-degree turn.
QUARTER_TURN_SECONDS = float(
    os.getenv("PTZ_QUARTER_TURN_SECONDS", "5.0")
)

SETTLE_SECONDS = float(os.getenv("PTZ_SETTLE_SECONDS", "3.0"))

CAPTURE_WIDTH = int(os.getenv("CAPTURE_WIDTH", "2688"))
CAPTURE_HEIGHT = int(os.getenv("CAPTURE_HEIGHT", "1664"))

CAPTURE_DIR = Path(
    os.getenv("CAPTURE_DIR", "captured_frames")
)

MAX_MOVE_SECONDS = 15.0

# Camera was tested with 1-second ONVIF timeout.
# Use shorter pulses for controlled movement.
MOVE_PULSE_SECONDS = 0.8

RTSP_CHANNEL = 1
RTSP_SUBTYPE = 0


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%H:%M:%S"
)

logger = logging.getLogger("IMOU-PTZ")


# ============================================================
# RTSP URL
# ============================================================

def build_rtsp_url():

    if RTSP_URL:
        return RTSP_URL

    username = quote(CAMERA_USERNAME, safe="")
    password = quote(CAMERA_PASSWORD, safe="")

    return (
        f"rtsp://{username}:{password}@{CAMERA_IP}:554"
        f"/cam/realmonitor?channel={RTSP_CHANNEL}"
        f"&subtype={RTSP_SUBTYPE}"
    )


# ============================================================
# CAMERA CONTROLLER
# ============================================================

class IMOUCamera:

    def __init__(self):

        self.camera = None
        self.ptz = None
        self.media = None

        self.profile = None
        self.profile_token = None

        self.video = None
        self.connected = False

    # --------------------------------------------------------
    # ONVIF CONNECTION
    # --------------------------------------------------------

    def connect(self):

        logger.info("Connecting to IMOU camera...")

        if not CAMERA_PASSWORD:
            raise ValueError(
                "CAMERA_PASSWORD is empty. Check your .env file."
            )

        self.camera = ONVIFCamera(
            CAMERA_IP,
            CAMERA_PORT,
            CAMERA_USERNAME,
            CAMERA_PASSWORD
        )

        self.media = self.camera.create_media_service()
        self.ptz = self.camera.create_ptz_service()

        profiles = self.media.GetProfiles()

        if not profiles:
            raise RuntimeError("No ONVIF profiles found.")

        self.profile = next(
            (
                p for p in profiles
                if getattr(p, "PTZConfiguration", None)
            ),
            None
        )

        if self.profile is None:
            raise RuntimeError(
                "No ONVIF profile with PTZ configuration."
            )

        self.profile_token = self.profile.token
        self.connected = True

        logger.info("ONVIF connection successful.")
        logger.info("Camera: %s", CAMERA_IP)
        logger.info("Profile: %s", self.profile_token)

    # --------------------------------------------------------
    # STOP
    # --------------------------------------------------------

    def stop(self):

        if not self.ptz or not self.profile_token:
            return

        try:

            request = self.ptz.create_type("Stop")

            request.ProfileToken = self.profile_token
            request.PanTilt = True
            request.Zoom = False

            self.ptz.Stop(request)

        except Exception as exc:
            logger.error("PTZ STOP error: %s", exc)

    # --------------------------------------------------------
    # CONTROLLED MOVEMENT
    # --------------------------------------------------------

    def move_pan(self, velocity, duration):

        if not self.connected:
            raise RuntimeError("Camera is not connected.")

        if not -1.0 <= velocity <= 1.0 or velocity == 0:
            raise ValueError("Invalid pan velocity.")

        if not 0 < duration <= MAX_MOVE_SECONDS:
            raise ValueError(
                f"Movement duration must be between 0 and "
                f"{MAX_MOVE_SECONDS} seconds."
            )

        direction = "RIGHT" if velocity > 0 else "LEFT"

        logger.info(
            "Moving %s | speed=%.2f | duration=%.2f seconds",
            direction,
            velocity,
            duration
        )

        remaining = duration

        try:

            while remaining > 0:

                pulse = min(
                    MOVE_PULSE_SECONDS,
                    remaining
                )

                request = self.ptz.create_type("ContinuousMove")

                request.ProfileToken = self.profile_token

                request.Velocity = {
                    "PanTilt": {
                        "x": velocity,
                        "y": 0.0
                    }
                }

                # The camera has been tested with PT1S.
                request.Timeout = "PT1S"

                self.ptz.ContinuousMove(request)

                time.sleep(pulse)

                self.stop()

                remaining -= pulse

                time.sleep(0.15)

        finally:
            self.stop()

        logger.info("%s movement finished.", direction)

    # --------------------------------------------------------
    # RTSP CONNECTION
    # --------------------------------------------------------

    def connect_video(self):

        logger.info("Connecting to RTSP stream...")

        self.video = cv2.VideoCapture(
            build_rtsp_url(),
            cv2.CAP_FFMPEG
        )

        if not self.video.isOpened():

            self.video.release()
            self.video = None

            raise RuntimeError(
                "RTSP connection failed. Check camera credentials."
            )

        self.video.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        logger.info("RTSP connection successful.")

    # --------------------------------------------------------
    # FRESH IMAGE CAPTURE
    # --------------------------------------------------------

    def capture_image(self, output_path):

        if self.video is None or not self.video.isOpened():
            raise RuntimeError("RTSP stream is not connected.")

        logger.info(
            "Waiting %.1f seconds for camera stabilization...",
            SETTLE_SECONDS
        )

        time.sleep(SETTLE_SECONDS)

        # Flush old buffered frames.
        latest_frame = None

        flush_until = time.monotonic() + 2.0

        while time.monotonic() < flush_until:

            if self.video.grab():

                success, frame = self.video.retrieve()

                if success and frame is not None:
                    latest_frame = frame

            else:
                time.sleep(0.05)

        if latest_frame is None:
            raise RuntimeError("Could not obtain a fresh RTSP frame.")

        height, width = latest_frame.shape[:2]

        logger.info(
            "Frame resolution: %d x %d",
            width,
            height
        )

        if (
            width != CAPTURE_WIDTH
            or height != CAPTURE_HEIGHT
        ):
            logger.warning(
                "Actual resolution %dx%d differs from configured "
                "%dx%d.",
                width,
                height,
                CAPTURE_WIDTH,
                CAPTURE_HEIGHT
            )

        output_path = Path(output_path)
        output_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        success = cv2.imwrite(
            str(output_path),
            latest_frame,
            [cv2.IMWRITE_JPEG_QUALITY, 95]
        )

        if not success:
            raise RuntimeError(
                f"Could not save image: {output_path}"
            )

        logger.info(
            "Saved: %s (%.1f KB)",
            output_path,
            output_path.stat().st_size / 1024
        )

        return output_path

    # --------------------------------------------------------
    # CLEANUP
    # --------------------------------------------------------

    def close(self):

        self.stop()

        if self.video is not None:
            self.video.release()
            self.video = None

        self.connected = False

        logger.info("Camera connections closed.")


# ============================================================
# MOVEMENT TEST
# ============================================================

def run_test():

    camera = IMOUCamera()

    try:

        camera.connect()

        print("\n================================")
        print("       PTZ MOVEMENT TEST")
        print("================================")

        direction = input(
            "Direction (R = right, L = left) [R]: "
        ).strip().upper() or "R"

        if direction not in ("R", "L"):
            raise ValueError("Enter R or L.")

        duration = float(
            input("Duration in seconds [1]: ") or "1"
        )

        velocity = PAN_SPEED if direction == "R" else -PAN_SPEED

        camera.move_pan(
            velocity,
            duration
        )

        print("\nMovement command completed.")
        print("Physically verify the camera position.")

    finally:
        camera.close()


# ============================================================
# RELATIVE FOUR-POSITION SCAN
# ============================================================

def run_scan():

    if QUARTER_TURN_SECONDS <= 0:
        raise ValueError("Quarter-turn duration must be positive.")

    if QUARTER_TURN_SECONDS > MAX_MOVE_SECONDS:
        raise ValueError("Quarter-turn duration is too large.")

    camera = IMOUCamera()

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    session_dir = CAPTURE_DIR / timestamp
    session_dir.mkdir(parents=True, exist_ok=True)

    moved_right_seconds = 0.0
    returned_home = False

    try:

        print("\n================================")
        print("     IMOU RELATIVE 360 SCAN")
        print("================================")

        print("\nIMPORTANT:")
        print("1. Current camera angle becomes HOME.")
        print("2. No compass alignment is assumed.")
        print("3. Camera must have enough free pan travel.")
        print("4. Do not touch the camera during scanning.")
        print("5. This scan uses timed relative movement.")

        print(
            "\nConfigured quarter-turn duration:",
            QUARTER_TURN_SECONDS,
            "seconds"
        )

        confirmation = input(
            "\nType START to begin: "
        ).strip()

        if confirmation != "START":
            print("Scan cancelled.")
            return

        camera.connect()
        camera.connect_video()

        # ----------------------------------------------------
        # HOME
        # ----------------------------------------------------

        logger.info("Capturing current starting position...")

        camera.capture_image(
            session_dir / "home.jpg"
        )

        # ----------------------------------------------------
        # RIGHT 90
        # ----------------------------------------------------

        logger.info("Moving to relative position 1...")

        camera.move_pan(
            PAN_SPEED,
            QUARTER_TURN_SECONDS
        )

        moved_right_seconds += QUARTER_TURN_SECONDS

        camera.capture_image(
            session_dir / "right_90.jpg"
        )

        # ----------------------------------------------------
        # RIGHT 180
        # ----------------------------------------------------

        logger.info("Moving to relative position 2...")

        camera.move_pan(
            PAN_SPEED,
            QUARTER_TURN_SECONDS
        )

        moved_right_seconds += QUARTER_TURN_SECONDS

        camera.capture_image(
            session_dir / "right_180.jpg"
        )

        # ----------------------------------------------------
        # RIGHT 270
        # ----------------------------------------------------

        logger.info("Moving to relative position 3...")

        camera.move_pan(
            PAN_SPEED,
            QUARTER_TURN_SECONDS
        )

        moved_right_seconds += QUARTER_TURN_SECONDS

        camera.capture_image(
            session_dir / "right_270.jpg"
        )

        # ----------------------------------------------------
        # RETURN TO STARTING POSITION
        # ----------------------------------------------------

        logger.info(
            "Returning along the reverse path to HOME..."
        )

        camera.move_pan(
            -PAN_SPEED,
            moved_right_seconds
        )

        camera.capture_image(
            session_dir / "home_return.jpg"
        )

        returned_home = True

        print("\n================================")
        print("          SCAN FINISHED")
        print("================================")

        print("\nImages saved in:")
        print(session_dir.resolve())

        for filename in (
            "home.jpg",
            "right_90.jpg",
            "right_180.jpg",
            "right_270.jpg",
            "home_return.jpg"
        ):
            print("  ", filename)

        print("\nCompare home.jpg and home_return.jpg.")

        print(
            "Note: time-based return is not an exact "
            "position measurement."
        )

    except KeyboardInterrupt:

        logger.warning("Scan interrupted.")

    except Exception:

        logger.exception("Scan failed.")

        raise

    finally:

        # If scanning fails after movement, attempt to reverse
        # the successfully completed rightward movement.
        if moved_right_seconds > 0 and not returned_home:

            logger.warning(
                "Attempting return to starting position..."
            )

            try:

                camera.move_pan(
                    -PAN_SPEED,
                    moved_right_seconds
                )

            except Exception:
                logger.exception("Automatic return failed.")

        camera.close()


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="IMOU relative PTZ scanner"
    )

    parser.add_argument(
        "--test-move",
        action="store_true",
        help="Test left or right movement."
    )

    parser.add_argument(
        "--scan",
        action="store_true",
        help="Capture four relative positions and return HOME."
    )

    args = parser.parse_args()

    try:

        if args.test_move:
            run_test()

        elif args.scan:
            run_scan()

        else:
            parser.print_help()

    except Exception as exc:

        logger.error("ERROR: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
