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
SETTLE_SECONDS = float(os.getenv("PTZ_SETTLE_SECONDS", "1.0"))
CAPTURE_WIDTH = int(os.getenv("CAPTURE_WIDTH", "2688"))
CAPTURE_HEIGHT = int(os.getenv("CAPTURE_HEIGHT", "1664"))
CAPTURE_DIR = Path(os.getenv("CAPTURE_DIR", "captured_frames"))

# User's measured calibration: centre -> either mechanical limit is
# approximately 9.0-9.5 seconds. Therefore the full limit-to-limit
# travel is expected to be approximately 18-19 seconds.
CENTRE_TO_LIMIT_SECONDS = float(os.getenv("PTZ_CENTRE_TO_LIMIT_SECONDS", "9.0"))
MAX_FULL_TRAVEL_SECONDS = float(os.getenv("PTZ_MAX_FULL_TRAVEL_SECONDS", "19.5"))

# Short ONVIF pulses reduce pressure against the mechanical stops.
MOVE_PULSE_SECONDS = float(os.getenv("PTZ_MOVE_PULSE_SECONDS", "0.25"))
PULSE_SETTLE_SECONDS = float(os.getenv("PTZ_PULSE_SETTLE_SECONDS", "0.25"))
NO_MOTION_PULSES_TO_LIMIT = int(os.getenv("PTZ_NO_MOTION_PULSES_TO_LIMIT", "3"))
MIN_FLOW_PIXELS = float(os.getenv("PTZ_MIN_FLOW_PIXELS", "0.8"))
MIN_TRACKS = int(os.getenv("PTZ_MIN_TRACKS", "12"))

RTSP_CHANNEL = 1
RTSP_SUBTYPE = 0

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s | %(levelname)s | %(message)s",
                    datefmt="%H:%M:%S")
logger = logging.getLogger("IMOU-PTZ")


def build_rtsp_url():
    if RTSP_URL:
        return RTSP_URL
    username = quote(CAMERA_USERNAME, safe="")
    password = quote(CAMERA_PASSWORD, safe="")
    return (f"rtsp://{username}:{password}@{CAMERA_IP}:554"
            f"/cam/realmonitor?channel={RTSP_CHANNEL}&subtype={RTSP_SUBTYPE}")


class IMOUCamera:
    def __init__(self):
        self.camera = None
        self.ptz = None
        self.media = None
        self.profile = None
        self.profile_token = None
        self.video = None
        self.connected = False

    def connect(self):
        logger.info("Connecting to IMOU camera...")
        if not CAMERA_PASSWORD:
            raise ValueError("CAMERA_PASSWORD is empty. Check your .env file.")
        self.camera = ONVIFCamera(CAMERA_IP, CAMERA_PORT,
                                  CAMERA_USERNAME, CAMERA_PASSWORD)
        self.media = self.camera.create_media_service()
        self.ptz = self.camera.create_ptz_service()
        profiles = self.media.GetProfiles()
        self.profile = next((p for p in profiles
                             if getattr(p, "PTZConfiguration", None)), None)
        if self.profile is None:
            raise RuntimeError("No ONVIF profile with PTZ configuration.")
        self.profile_token = self.profile.token
        self.connected = True
        logger.info("ONVIF connected | camera=%s | profile=%s",
                    CAMERA_IP, self.profile_token)

    def stop(self):
        if not self.ptz or not self.profile_token:
            return
        try:
            req = self.ptz.create_type("Stop")
            req.ProfileToken = self.profile_token
            req.PanTilt = True
            req.Zoom = False
            self.ptz.Stop(req)
        except Exception as exc:
            logger.warning("PTZ STOP error: %s", exc)

    def pulse(self, velocity, seconds=MOVE_PULSE_SECONDS):
        if not self.connected:
            raise RuntimeError("Camera is not connected.")
        if velocity == 0 or not -1 <= velocity <= 1:
            raise ValueError("Invalid pan velocity.")
        req = self.ptz.create_type("ContinuousMove")
        req.ProfileToken = self.profile_token
        req.Velocity = {"PanTilt": {"x": float(velocity), "y": 0.0}}
        # The camera was previously tested successfully with PT1S.
        req.Timeout = "PT1S"
        try:
            self.ptz.ContinuousMove(req)
            time.sleep(seconds)
        finally:
            self.stop()
        time.sleep(PULSE_SETTLE_SECONDS)

    def connect_video(self):
        logger.info("Connecting to RTSP stream...")
        self.video = cv2.VideoCapture(build_rtsp_url(), cv2.CAP_FFMPEG)
        if not self.video.isOpened():
            self.video.release()
            self.video = None
            raise RuntimeError("RTSP connection failed. Check URL and credentials.")
        self.video.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        logger.info("RTSP stream connected.")

    def fresh_frame(self, flush_seconds=0.35):
        if self.video is None or not self.video.isOpened():
            raise RuntimeError("RTSP stream is not connected.")
        latest = None
        end = time.monotonic() + flush_seconds
        while time.monotonic() < end:
            ok, frame = self.video.read()
            if ok and frame is not None:
                latest = frame
            else:
                time.sleep(0.03)
        if latest is None:
            raise RuntimeError("Could not read a fresh RTSP frame.")
        return latest

    def capture_image(self, output_path):
        if SETTLE_SECONDS > 0:
            time.sleep(SETTLE_SECONDS)
        frame = self.fresh_frame(0.6)
        h, w = frame.shape[:2]
        logger.info("Frame resolution: %d x %d", w, h)
        if (w, h) != (CAPTURE_WIDTH, CAPTURE_HEIGHT):
            logger.warning("Actual resolution %dx%d; configured %dx%d",
                           w, h, CAPTURE_WIDTH, CAPTURE_HEIGHT)
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(output_path), frame,
                           [cv2.IMWRITE_JPEG_QUALITY, 95]):
            raise RuntimeError(f"Could not save image: {output_path}")
        logger.info("Saved %s (%.1f KB)", output_path,
                    output_path.stat().st_size / 1024)
        return frame

    def close(self):
        self.stop()
        if self.video is not None:
            self.video.release()
            self.video = None
        self.connected = False
        logger.info("Camera connections closed.")


def motion_measure(before, after):
    """Estimate horizontal camera motion using sparse optical flow.

    Returns (median horizontal pixel displacement, valid track count).
    The central image area is used to reduce edge distortion.
    """
    def prepare(img):
        h, w = img.shape[:2]
        x1, x2 = int(w * 0.15), int(w * 0.85)
        y1, y2 = int(h * 0.15), int(h * 0.85)
        crop = img[y1:y2, x1:x2]
        return cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY),
                          (960, 540), interpolation=cv2.INTER_AREA)

    a, b = prepare(before), prepare(after)
    points = cv2.goodFeaturesToTrack(a, maxCorners=300, qualityLevel=0.01,
                                     minDistance=7, blockSize=7)
    if points is None or len(points) < MIN_TRACKS:
        return 0.0, 0 if points is None else len(points)
    moved, status, _ = cv2.calcOpticalFlowPyrLK(
        a, b, points, None, winSize=(21, 21), maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    if moved is None or status is None:
        return 0.0, 0
    valid_old = points[status.reshape(-1) == 1]
    valid_new = moved[status.reshape(-1) == 1]
    if len(valid_old) < MIN_TRACKS:
        return 0.0, len(valid_old)
    dx = valid_new[:, 0, 0] - valid_old[:, 0, 0]
    # Median signed displacement rejects isolated moving objects.
    return float(abs(__import__("numpy").median(dx))), len(dx)


def home_match_score(home, current):
    """Return ORB/RANSAC inlier count indicating whether views match."""
    orb = cv2.ORB_create(nfeatures=1800)
    g1 = cv2.cvtColor(cv2.resize(home, (960, 540)), cv2.COLOR_BGR2GRAY)
    g2 = cv2.cvtColor(cv2.resize(current, (960, 540)), cv2.COLOR_BGR2GRAY)
    k1, d1 = orb.detectAndCompute(g1, None)
    k2, d2 = orb.detectAndCompute(g2, None)
    if d1 is None or d2 is None or len(k1) < 15 or len(k2) < 15:
        return 0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(d1, d2, k=2)
    good = [m for pair in pairs if len(pair) == 2
            for m, n in [pair] if m.distance < 0.70 * n.distance]
    if len(good) < 12:
        return 0
    src = __import__("numpy").float32([k1[m.queryIdx].pt for m in good])
    dst = __import__("numpy").float32([k2[m.trainIdx].pt for m in good])
    _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    return int(mask.sum()) if mask is not None else 0


def sweep_to_limit(camera, direction, max_seconds):
    """Move in short pulses; stop after repeated pulses show no image motion."""
    sign = -1 if direction == "LEFT" else 1
    before = camera.fresh_frame(0.5)
    elapsed = 0.0
    actual_motion_seconds = 0.0
    still_count = 0
    logger.info("Searching for %s mechanical limit...", direction)
    while elapsed < max_seconds:
        pulse_seconds = min(MOVE_PULSE_SECONDS, max_seconds - elapsed)
        camera.pulse(sign * PAN_SPEED, pulse_seconds)
        after = camera.fresh_frame(0.35)
        displacement, tracks = motion_measure(before, after)
        logger.info("%s pulse: %.2fs | image motion %.2f px | tracks=%d",
                    direction, pulse_seconds, displacement, tracks)
        elapsed += pulse_seconds
        if displacement >= MIN_FLOW_PIXELS and tracks >= MIN_TRACKS:
            still_count = 0
            actual_motion_seconds += pulse_seconds
        else:
            still_count += 1
            logger.warning("No reliable image movement (%d/%d)",
                           still_count, NO_MOTION_PULSES_TO_LIMIT)
        before = after
        if still_count >= NO_MOTION_PULSES_TO_LIMIT:
            logger.info("%s limit likely detected; stopping sweep.", direction)
            break
    else:
        logger.warning("Maximum sweep time reached in %s.", direction)
    camera.stop()
    logger.info("%s measured moving time: %.2f seconds (including %.2f seconds probing)",
                direction, actual_motion_seconds, elapsed)
    return actual_motion_seconds, before


def move_for(camera, direction, seconds):
    sign = -1 if direction == "LEFT" else 1
    remaining = max(0.0, seconds)
    while remaining > 0:
        part = min(MOVE_PULSE_SECONDS, remaining)
        camera.pulse(sign * PAN_SPEED, part)
        remaining -= part


def run_test():
    camera = IMOUCamera()
    try:
        camera.connect()
        camera.connect_video()
        print("\nPTZ MOVEMENT TEST")
        direction = input("Direction (R=right, L=left) [R]: ").strip().upper() or "R"
        if direction not in ("R", "L"):
            raise ValueError("Enter R or L.")
        duration = float(input("Duration in seconds [1]: ") or "1")
        move_for(camera, "RIGHT" if direction == "R" else "LEFT", duration)
        print("Movement command completed; physically verify the view.")
    finally:
        camera.close()


def run_scan():
    if not 0 < PAN_SPEED <= 1:
        raise ValueError("PTZ_PAN_SPEED must be between 0 and 1.")
    if MOVE_PULSE_SECONDS <= 0 or NO_MOTION_PULSES_TO_LIMIT < 2:
        raise ValueError("Invalid pulse or limit-detection configuration.")

    # 9-9.5 sec centre-to-stop implies ~18-19 sec full end-to-end.
    # A little margin is allowed, but image feedback should stop first.
    sweep_cap = min(MAX_FULL_TRAVEL_SECONDS, 2.0 * CENTRE_TO_LIMIT_SECONDS + 1.5)
    camera = IMOUCamera()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = CAPTURE_DIR / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\nIMOU AUTOMATIC PAN-RANGE SCAN")
    print(f"Measured centre-to-limit baseline: {CENTRE_TO_LIMIT_SECONDS:.1f}s")
    print(f"Expected full pan travel: about {2*CENTRE_TO_LIMIT_SECONDS:.1f}s")
    print("The controller will probe both limits using short image-checked pulses.")
    print("Do not touch the camera during the scan.")
    if input("Type START to begin: ").strip() != "START":
        print("Scan cancelled.")
        return

    try:
        camera.connect()
        camera.connect_video()
        home = camera.capture_image(out_dir / "home.jpg")

        # 1) Discover left endpoint from the user's arbitrary starting angle.
        left_seconds, left_frame = sweep_to_limit(camera, "LEFT", sweep_cap)
        camera.capture_image(out_dir / "left_limit.jpg")

        # 2) Traverse from left endpoint to right endpoint and measure span.
        span_seconds, right_frame = sweep_to_limit(camera, "RIGHT", sweep_cap)
        camera.capture_image(out_dir / "right_limit.jpg")
        if span_seconds < 1.0:
            raise RuntimeError("Measured pan span is too small; check RTSP image motion and PTZ.")

        # 3) Return to left endpoint, then make repeatable captures across
        #    the measured available arc. We do not assume a full 360 degrees.
        logger.info("Returning to left endpoint before evenly spaced captures...")
        back_seconds, _ = sweep_to_limit(camera, "LEFT", sweep_cap)
        # The second left sweep begins at the right endpoint, so it should
        # traverse the same full mechanical span.
        measured_span = min(span_seconds, back_seconds)
        if measured_span <= 0:
            raise RuntimeError("Could not measure the mechanical pan range.")

        camera.capture_image(out_dir / "view_1_left.jpg")
        move_for(camera, "RIGHT", measured_span / 3.0)
        camera.capture_image(out_dir / "view_2_one_third.jpg")
        move_for(camera, "RIGHT", measured_span / 3.0)
        camera.capture_image(out_dir / "view_3_two_thirds.jpg")
        move_for(camera, "RIGHT", measured_span / 3.0)
        camera.capture_image(out_dir / "view_4_right.jpg")

        # 4) Return toward the original HOME view. The original position is
        #    not encoded in ONVIF status, so use image matching while moving
        #    left in very short pulses. A timed estimate is only a fallback.
        logger.info("Returning toward original HOME image using visual matching...")
        matched = False
        no_match_elapsed = 0.0
        best_score = 0
        best_frame = None
        while no_match_elapsed < sweep_cap:
            camera.pulse(-PAN_SPEED, MOVE_PULSE_SECONDS)
            current = camera.fresh_frame(0.35)
            score = home_match_score(home, current)
            logger.info("HOME visual match score: %d", score)
            if score > best_score:
                best_score, best_frame = score, current.copy()
            # Require repeated strong matches to avoid stopping on a false match.
            if score >= 18:
                verify = camera.fresh_frame(0.35)
                verify_score = home_match_score(home, verify)
                logger.info("HOME verification score: %d", verify_score)
                if verify_score >= 18:
                    matched = True
                    break
            no_match_elapsed += MOVE_PULSE_SECONDS

        camera.stop()
        if matched:
            camera.capture_image(out_dir / "home_return.jpg")
            logger.info("HOME view visually matched and return completed.")
        else:
            logger.error("Could not confidently match HOME image. Camera stopped safely.")
            if best_frame is not None:
                cv2.imwrite(str(out_dir / "best_home_candidate.jpg"), best_frame)
            raise RuntimeError(
                "HOME image match was not strong enough. Camera has been stopped; "
                "inspect home.jpg and current view before further movement."
            )

        print("\nSCAN FINISHED")
        print("Images saved in:", out_dir.resolve())
        print("Measured leftward travel from HOME:", round(left_seconds, 2), "seconds")
        print("Measured full pan span:", round(measured_span, 2), "seconds")
        print("HOME visual-match score:", best_score)
        print("Note: four views span the available mechanical arc, not a guaranteed full 360 degrees.")
    finally:
        camera.close()


def main():
    parser = argparse.ArgumentParser(description="IMOU automatic pan-limit scanner")
    parser.add_argument("--test-move", action="store_true", help="Test left/right movement")
    parser.add_argument("--scan", action="store_true", help="Detect pan limits, scan, and return HOME")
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