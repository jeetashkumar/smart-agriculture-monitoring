
# import base64
# import hashlib
# from datetime import datetime, timezone
# from uuid import uuid4

# import cv2
# import numpy as np

# from fastapi import FastAPI, UploadFile, File, Form, HTTPException

# from app.config import LOCAL_TEMP_DIR
# from app.database import init_db
# from app.firebase_service import get_incoming_ref, init_firebase


# app = FastAPI(title="Agriculture Monitoring API", version="0.1.0")

# @app.on_event("startup")
# def startup():
#     init_db()
#     init_firebase()

# @app.get("/health")
# def health():
#     return {"status": "ok", "service": "agriculture-monitoring-api"}


# @app.post("/api/v1/images/upload")
# async def upload_image(
#     file: UploadFile = File(...),
#     farm_id: str = Form(...),
#     field_id: str = Form(...),
#     camera_id: str = Form(...),
#     captured_at: str | None = Form(default=None)
# ):
#     allowed_types = {
#         "image/jpeg": ".jpg",
#         "image/jpg": ".jpg",
#         "image/png": ".png"
#     }

#     if file.content_type not in allowed_types:
#         raise HTTPException(
#             status_code=415,
#             detail="Only JPEG and PNG images are accepted"
#         )

#     content = await file.read()

#     if not content or len(content) > 3 * 1024 * 1024:
#         raise HTTPException(
#             status_code=413,
#             detail="Image is empty or exceeds 3 MB"
#         )

#     decoded = cv2.imdecode(
#         np.frombuffer(content, np.uint8),
#         cv2.IMREAD_COLOR
#     )

#     if decoded is None:
#         raise HTTPException(status_code=400, detail="Invalid image")

#     image_id = uuid4().hex
#     image_base64 = base64.b64encode(content).decode("utf-8")

#     timestamp = captured_at or datetime.now(timezone.utc).isoformat()

#     record = {
#         "image_id": image_id,
#         "farm_id": farm_id,
#         "field_id": field_id,
#         "camera_id": camera_id,
#         "captured_at": timestamp,
#         "image_base64": image_base64,
#         "sha256": hashlib.sha256(content).hexdigest(),
#         "file_size_bytes": len(content),
#         "status": "pending",
#         "source": "fastapi_upload"
#     }

#     try:
#         get_incoming_ref().child(image_id).set(record)
#     except Exception as exc:
#         raise HTTPException(
#             status_code=502,
#             detail=f"Firebase Realtime Database upload failed: {exc}"
#         )

#     return {
#         "image_id": image_id,
#         "status": "pending",
#         "message": "Image saved in Firebase Realtime Database"
#     }


###########




import base64
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    Form,
    HTTPException,
    Query
)
from fastapi.responses import FileResponse
from sqlalchemy import select, func

from app.database import (
    init_db,
    SessionLocal,
    ImageFrame,
    ImageAnalysis
)
from app.firebase_service import get_incoming_ref, init_firebase


# ---------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

app = FastAPI(
    title="Agriculture Monitoring API",
    description="Agriculture field image processing and monitoring API",
    version="0.2.0"
)


# ---------------------------------------------------------
# STARTUP
# ---------------------------------------------------------

@app.on_event("startup")
def startup():
    init_db()
    init_firebase()


# ---------------------------------------------------------
# HEALTH CHECK
# ---------------------------------------------------------

@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "agriculture-monitoring-api",
        "version": "0.2.0"
    }


# ---------------------------------------------------------
# HELPER FUNCTIONS
# ---------------------------------------------------------

def get_latest_analysis(session, image_id: str):
    return session.scalar(
        select(ImageAnalysis)
        .where(ImageAnalysis.image_id == image_id)
        .order_by(ImageAnalysis.created_at.desc())
        .limit(1)
    )


def serialize_image(frame, analysis=None):
    return {
        "image_id": frame.image_id,
        "farm_id": frame.farm_id,
        "field_id": frame.field_id,
        "camera_id": frame.camera_id,
        "captured_at": (
            frame.captured_at.isoformat()
            if frame.captured_at else None
        ),
        "processing_status": frame.processing_status,
        "file_size_bytes": frame.file_size_bytes,
        "image_width": frame.image_width,
        "image_height": frame.image_height,
        "sha256": frame.sha256,
        "original_url": (
            f"/api/v1/images/{frame.image_id}/original"
        ),
        "annotated_url": (
            f"/api/v1/images/{frame.image_id}/annotated"
            if frame.annotated_storage_path else None
        ),
        "metrics": analysis.result_json if analysis else None
    }


def resolve_image_path(relative_path: str | None) -> Path:
    if not relative_path:
        raise HTTPException(
            status_code=404,
            detail="Image path is not available"
        )

    path = (BASE_DIR / relative_path).resolve()

    # Prevent access to files outside the project directory.
    if not path.is_relative_to(BASE_DIR.resolve()):
        raise HTTPException(
            status_code=403,
            detail="Invalid image path"
        )

    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Image file not found on server"
        )

    return path


# ---------------------------------------------------------
# UPLOAD IMAGE
# ---------------------------------------------------------

@app.post("/api/v1/images/upload")
async def upload_image(
    file: UploadFile = File(...),
    farm_id: str = Form(...),
    field_id: str = Form(...),
    camera_id: str = Form(...),
    captured_at: str | None = Form(default=None)
):
    allowed_types = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png"
    }

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=415,
            detail="Only JPEG and PNG images are accepted"
        )

    content = await file.read()

    if not content or len(content) > 3 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="Image is empty or exceeds 3 MB"
        )

    decoded = cv2.imdecode(
        np.frombuffer(content, np.uint8),
        cv2.IMREAD_COLOR
    )

    if decoded is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid image"
        )

    image_id = uuid4().hex

    image_base64 = base64.b64encode(
        content
    ).decode("utf-8")

    timestamp = captured_at or datetime.now(
        timezone.utc
    ).isoformat()

    record = {
        "image_id": image_id,
        "farm_id": farm_id,
        "field_id": field_id,
        "camera_id": camera_id,
        "captured_at": timestamp,
        "image_base64": image_base64,
        "image_suffix": allowed_types[file.content_type],
        "sha256": hashlib.sha256(content).hexdigest(),
        "file_size_bytes": len(content),
        "status": "pending",
        "source": "fastapi_upload"
    }

    try:
        get_incoming_ref().child(image_id).set(record)

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Firebase Realtime Database upload failed: {exc}"
        )

    return {
        "image_id": image_id,
        "status": "pending",
        "message": "Image saved in Firebase Realtime Database"
    }


# ---------------------------------------------------------
# LIST IMAGES
# ---------------------------------------------------------

@app.get("/api/v1/images")
def list_images(
    farm_id: str | None = None,
    field_id: str | None = None,
    camera_id: str | None = None,
    processing_status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0)
):
    with SessionLocal() as session:

        query = select(ImageFrame)

        if farm_id:
            query = query.where(
                ImageFrame.farm_id == farm_id
            )

        if field_id:
            query = query.where(
                ImageFrame.field_id == field_id
            )

        if camera_id:
            query = query.where(
                ImageFrame.camera_id == camera_id
            )

        if processing_status:
            query = query.where(
                ImageFrame.processing_status == processing_status
            )

        total = session.scalar(
            select(func.count()).select_from(query.subquery())
        )

        query = (
            query
            .order_by(ImageFrame.captured_at.desc())
            .limit(limit)
            .offset(offset)
        )

        frames = session.scalars(query).all()

        results = []

        for frame in frames:
            analysis = get_latest_analysis(
                session,
                frame.image_id
            )

            results.append(
                serialize_image(frame, analysis)
            )

        return {
            "total": total or 0,
            "count": len(results),
            "limit": limit,
            "offset": offset,
            "images": results
        }


# ---------------------------------------------------------
# IMAGE DETAILS
# ---------------------------------------------------------

@app.get("/api/v1/images/{image_id}")
def get_image_details(image_id: str):

    with SessionLocal() as session:

        frame = session.scalar(
            select(ImageFrame)
            .where(ImageFrame.image_id == image_id)
        )

        if not frame:
            raise HTTPException(
                status_code=404,
                detail="Image not found"
            )

        analysis = get_latest_analysis(
            session,
            image_id
        )

        return serialize_image(frame, analysis)


# ---------------------------------------------------------
# ORIGINAL IMAGE
# ---------------------------------------------------------

@app.get("/api/v1/images/{image_id}/original")
def get_original_image(image_id: str):

    with SessionLocal() as session:

        frame = session.scalar(
            select(ImageFrame)
            .where(ImageFrame.image_id == image_id)
        )

        if not frame:
            raise HTTPException(
                status_code=404,
                detail="Image not found"
            )

        path = resolve_image_path(
            frame.original_storage_path
        )

        return FileResponse(
            path=path,
            media_type="image/jpeg" if path.suffix.lower() == ".jpg" else "image/png",
            filename=path.name
        )


# ---------------------------------------------------------
# ANNOTATED IMAGE
# ---------------------------------------------------------

@app.get("/api/v1/images/{image_id}/annotated")
def get_annotated_image(image_id: str):

    with SessionLocal() as session:

        frame = session.scalar(
            select(ImageFrame)
            .where(ImageFrame.image_id == image_id)
        )

        if not frame:
            raise HTTPException(
                status_code=404,
                detail="Image not found"
            )

        path = resolve_image_path(
            frame.annotated_storage_path
        )

        return FileResponse(
            path=path,
            media_type="image/jpeg",
            filename=path.name
        )


# ---------------------------------------------------------
# DASHBOARD SUMMARY
# ---------------------------------------------------------

@app.get("/api/v1/dashboard/summary")
def dashboard_summary(
    farm_id: str | None = None,
    field_id: str | None = None
):

    with SessionLocal() as session:

        query = select(ImageFrame)

        if farm_id:
            query = query.where(
                ImageFrame.farm_id == farm_id
            )

        if field_id:
            query = query.where(
                ImageFrame.field_id == field_id
            )

        frames = session.scalars(query).all()

        total_images = len(frames)

        processed_images = sum(
            1 for frame in frames
            if frame.processing_status == "processed"
        )

        pending_images = sum(
            1 for frame in frames
            if frame.processing_status in ("pending", "processing")
        )

        error_images = sum(
            1 for frame in frames
            if frame.processing_status == "error"
        )

        latest_frame = None
        latest_analysis = None

        if frames:
            latest_frame = max(
                frames,
                key=lambda frame: frame.captured_at
            )

            latest_analysis = get_latest_analysis(
                session,
                latest_frame.image_id
            )

        return {
            "total_images": total_images,
            "processed_images": processed_images,
            "pending_images": pending_images,
            "error_images": error_images,
            "latest_image": (
                serialize_image(
                    latest_frame,
                    latest_analysis
                )
                if latest_frame else None
            )
        }
