
# import base64
# import hashlib
# from datetime import datetime, timezone
# from pathlib import Path

# from sqlalchemy import select

# from app.database import SessionLocal, ImageFrame, ImageAnalysis
# from app.firebase_service import update_incoming
# from app.image_analysis import analyse_rgb_image
# from app.config import LOCAL_TEMP_DIR


# def process_storage_record(image_id: str, record: dict):
#     required = ["image_base64", "farm_id", "field_id", "camera_id"]
#     missing = [key for key in required if not record.get(key)]

#     if missing:
#         raise ValueError(f"Missing fields: {', '.join(missing)}")

#     LOCAL_TEMP_DIR.mkdir(parents=True, exist_ok=True)

#     suffix = record.get("image_suffix", ".jpg")
#     if suffix not in (".jpg", ".png"):
#         suffix = ".jpg"

#     local_original = LOCAL_TEMP_DIR / f"{image_id}_original{suffix}"
#     local_annotated = LOCAL_TEMP_DIR / f"{image_id}_annotated.jpg"

#     try:
#         image_bytes = base64.b64decode(
#             record["image_base64"],
#             validate=True
#         )
#         local_original.write_bytes(image_bytes)

#         import cv2

#         img = cv2.imread(str(local_original))
#         if img is None:
#             raise ValueError("Invalid image decoded from Firebase")

#         height, width = img.shape[:2]
#         file_size = len(image_bytes)
#         digest = hashlib.sha256(image_bytes).hexdigest()

#         captured = record.get("captured_at")
#         captured_at = (
#             datetime.fromisoformat(captured.replace("Z", "+00:00"))
#             if captured else datetime.now(timezone.utc)
#         )

#         if captured_at.tzinfo is None:
#             captured_at = captured_at.replace(tzinfo=timezone.utc)

#         with SessionLocal() as session:
#             frame = session.scalar(
#                 select(ImageFrame).where(ImageFrame.image_id == image_id)
#             )

#             if frame and frame.processing_status == "processed":
#                 update_incoming(image_id, {
#                     "status": "processed",
#                     "message": "Already processed"
#                 })
#                 return

#             if not frame:
#                 frame = ImageFrame(
#                     image_id=image_id,
#                     farm_id=record["farm_id"],
#                     field_id=record["field_id"],
#                     camera_id=record["camera_id"],
#                     captured_at=captured_at,
#                     original_storage_path=f"rtdb:/agriculture/incoming/{image_id}/image_base64",
#                     file_size_bytes=file_size,
#                     image_width=width,
#                     image_height=height,
#                     sha256=digest,
#                     processing_status="processing"
#                 )
#                 session.add(frame)
#             else:
#                 frame.processing_status = "processing"

#             session.commit()

#             metrics = analyse_rgb_image(
#                 str(local_original),
#                 str(local_annotated)
#             )

#             if not local_annotated.exists():
#                 raise RuntimeError("RGB analysis did not create annotated image")

#             annotated_bytes = local_annotated.read_bytes()
#             annotated_base64 = base64.b64encode(
#                 annotated_bytes
#             ).decode("utf-8")

#             frame.annotated_storage_path = (
#                 f"rtdb:/agriculture/incoming/{image_id}/annotated_image_base64"
#             )
#             frame.processing_status = "processed"

#             session.add(ImageAnalysis(
#                 image_id=image_id,
#                 result_json=metrics,
#                 **{
#                     key: metrics.get(key)
#                     for key in [
#                         "vegetation_coverage_pct",
#                         "exposed_soil_pct",
#                         "exg_mean",
#                         "vari_mean",
#                         "gli_mean",
#                         "yellowing_pct",
#                         "weed_count"
#                     ]
#                 }
#             ))

#             session.commit()

#         update_incoming(image_id, {
#             "status": "processed",
#             "processed_at": datetime.now(timezone.utc).isoformat(),
#             "annotated_image_base64": annotated_base64,
#             "metrics": metrics
#         })

#     finally:
#         for path in (local_original, local_annotated):
#             try:
#                 path.unlink(missing_ok=True)
#             except OSError:
#                 pass


#########




import base64
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

import cv2
from sqlalchemy import select

from app.database import SessionLocal, ImageFrame, ImageAnalysis
from app.firebase_service import update_incoming
from app.image_analysis import analyse_rgb_image

BASE_DIR = Path(__file__).resolve().parent.parent

ORIGINAL_DIR = BASE_DIR / "captured_frames" / "original"
ANNOTATED_DIR = BASE_DIR / "captured_frames" / "annotated"

ORIGINAL_DIR.mkdir(parents=True, exist_ok=True)
ANNOTATED_DIR.mkdir(parents=True, exist_ok=True)


def process_storage_record(image_id: str, record: dict):
    required = ["image_base64", "farm_id", "field_id", "camera_id"]
    missing = [key for key in required if not record.get(key)]
    if missing:
        raise ValueError(f"Missing fields: {', '.join(missing)}")

    # Prevent unsafe filenames.
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", image_id)
    if not safe_id:
        raise ValueError("Invalid image_id")

    suffix = record.get("image_suffix", ".jpg")
    if suffix not in (".jpg", ".png"):
        suffix = ".jpg"

    original_path = ORIGINAL_DIR / f"{safe_id}{suffix}"
    annotated_path = ANNOTATED_DIR / f"{safe_id}_annotated.jpg"

    image_bytes = base64.b64decode(
        record["image_base64"],
        validate=True
    )

    if not image_bytes:
        raise ValueError("Decoded image is empty")

    # Keep the original image permanently.
    original_path.write_bytes(image_bytes)

    image = cv2.imread(str(original_path))
    if image is None:
        raise ValueError("Invalid image decoded from Firebase")

    height, width = image.shape[:2]
    file_size = len(image_bytes)
    digest = hashlib.sha256(image_bytes).hexdigest()

    captured = record.get("captured_at")
    captured_at = (
        datetime.fromisoformat(captured.replace("Z", "+00:00"))
        if captured else datetime.now(timezone.utc)
    )

    if captured_at.tzinfo is None:
        captured_at = captured_at.replace(tzinfo=timezone.utc)

    with SessionLocal() as session:
        frame = session.scalar(
            select(ImageFrame).where(ImageFrame.image_id == image_id)
        )

        if frame and frame.processing_status == "processed":
            update_incoming(image_id, {
                "status": "processed",
                "message": "Already processed"
            })
            return

        if not frame:
            frame = ImageFrame(
                image_id=image_id,
                farm_id=record["farm_id"],
                field_id=record["field_id"],
                camera_id=record["camera_id"],
                captured_at=captured_at,
                original_storage_path=str(
                    original_path.relative_to(BASE_DIR)
                ),
                file_size_bytes=file_size,
                image_width=width,
                image_height=height,
                sha256=digest,
                processing_status="processing"
            )
            session.add(frame)
        else:
            frame.original_storage_path = str(
                original_path.relative_to(BASE_DIR)
            )
            frame.processing_status = "processing"

        session.commit()

        # Analyse the original and save the annotated image permanently.
        metrics = analyse_rgb_image(
            str(original_path),
            str(annotated_path)
        )

        if not annotated_path.exists():
            raise RuntimeError("RGB analysis did not create annotated image")

        annotated_bytes = annotated_path.read_bytes()
        annotated_base64 = base64.b64encode(
            annotated_bytes
        ).decode("utf-8")

        frame.annotated_storage_path = str(
            annotated_path.relative_to(BASE_DIR)
        )
        frame.processing_status = "processed"

        session.add(ImageAnalysis(
            image_id=image_id,
            result_json=metrics,
            **{
                key: metrics.get(key)
                for key in [
                    "vegetation_coverage_pct",
                    "exposed_soil_pct",
                    "exg_mean",
                    "vari_mean",
                    "gli_mean",
                    "yellowing_pct",
                    "weed_count"
                ]
            }
        ))

        session.commit()

    # Keep the existing Firebase processing result as well.
    update_incoming(image_id, {
        "status": "processed",
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "annotated_image_base64": annotated_base64,
        "metrics": metrics
    })
