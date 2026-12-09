import base64
import hashlib
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from fastapi import (
    FastAPI, UploadFile, File, Form, HTTPException,
    Query, Depends
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.database import (
    init_db, SessionLocal, ImageFrame, ImageAnalysis, Farm, User
)
from app.firebase_service import get_incoming_ref, init_firebase
from app.auth import router as auth_router, get_current_user, get_db


BASE_DIR = Path(__file__).resolve().parent.parent

app = FastAPI(
    title="Agriculture Monitoring API",
    description="Agriculture field image processing and monitoring API",
    version="0.3.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://10.200.250.232:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)


@app.on_event("startup")
def startup():
    init_db()
    init_firebase()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "agriculture-monitoring-api",
        "version": "0.3.0",
    }


# ---------------------------------------------------------
# FARM OWNERSHIP AND DATE FILTER HELPERS
# ---------------------------------------------------------

def get_owned_farm_ids(db: Session, user: User) -> list[str]:
    return list(
        db.scalars(
            select(Farm.farm_id).where(Farm.owner_user_id == user.id)
        ).all()
    )


def verify_farm_ownership(db: Session, user: User, farm_id: str):
    farm = db.scalar(
        select(Farm).where(
            Farm.farm_id == farm_id,
            Farm.owner_user_id == user.id,
        )
    )
    if not farm:
        raise HTTPException(
            status_code=404,
            detail="Farm not found in your account",
        )
    return farm


def apply_date_filters(query, start_date: date | None, end_date: date | None):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=422,
            detail="start_date must be before or equal to end_date",
        )

    if start_date:
        start_datetime = datetime.combine(
            start_date, time.min, tzinfo=timezone.utc
        )
        query = query.where(ImageFrame.captured_at >= start_datetime)

    if end_date:
        # Exclusive upper bound includes the complete end_date.
        end_exclusive = datetime.combine(
            end_date + timedelta(days=1),
            time.min,
            tzinfo=timezone.utc,
        )
        query = query.where(ImageFrame.captured_at < end_exclusive)

    return query


def get_latest_analysis(db: Session, image_id: str):
    return db.scalar(
        select(ImageAnalysis)
        .where(ImageAnalysis.image_id == image_id)
        .order_by(ImageAnalysis.created_at.desc())
        .limit(1)
    )


def serialize_image(frame: ImageFrame, analysis=None):
    return {
        "image_id": frame.image_id,
        "farm_id": frame.farm_id,
        "field_id": frame.field_id,
        "camera_id": frame.camera_id,
        "captured_at": (
            frame.captured_at.isoformat() if frame.captured_at else None
        ),
        "processing_status": frame.processing_status,
        "file_size_bytes": frame.file_size_bytes,
        "image_width": frame.image_width,
        "image_height": frame.image_height,
        "original_url": f"/api/v1/images/{frame.image_id}/original",
        "annotated_url": (
            f"/api/v1/images/{frame.image_id}/annotated"
            if frame.annotated_storage_path else None
        ),
        "vegetation_coverage_pct": (
            analysis.vegetation_coverage_pct if analysis else None
        ),
        "exposed_soil_pct": (
            analysis.exposed_soil_pct if analysis else None
        ),
        "exg_mean": analysis.exg_mean if analysis else None,
        "vari_mean": analysis.vari_mean if analysis else None,
        "gli_mean": analysis.gli_mean if analysis else None,
        "yellowing_pct": analysis.yellowing_pct if analysis else None,
        "weed_count": analysis.weed_count if analysis else None,
        "metrics": analysis.result_json if analysis else None,
    }


def get_owned_frame(
    db: Session,
    user: User,
    image_id: str,
) -> ImageFrame:
    frame = db.scalar(
        select(ImageFrame).where(ImageFrame.image_id == image_id)
    )
    if not frame:
        raise HTTPException(status_code=404, detail="Image not found")

    verify_farm_ownership(db, user, frame.farm_id)
    return frame


def resolve_image_path(relative_path: str | None) -> Path:
    if not relative_path:
        raise HTTPException(
            status_code=404,
            detail="Image path is not available",
        )

    path = (BASE_DIR / relative_path).resolve()

    if not path.is_relative_to(BASE_DIR.resolve()):
        raise HTTPException(status_code=403, detail="Invalid image path")

    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Image file not found on server",
        )

    return path


# ---------------------------------------------------------
# CAMERA UPLOAD
# Keep this route for the camera / Firebase pipeline.
# ---------------------------------------------------------

@app.post("/api/v1/images/upload")
async def upload_image(
    file: UploadFile = File(...),
    farm_id: str = Form(...),
    field_id: str = Form(...),
    camera_id: str = Form(...),
    captured_at: str | None = Form(default=None),
):
    allowed_types = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
    }

    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=415,
            detail="Only JPEG and PNG images are accepted",
        )

    content = await file.read()

    if not content or len(content) > 3 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="Image is empty or exceeds 3 MB",
        )

    decoded = cv2.imdecode(
        np.frombuffer(content, np.uint8),
        cv2.IMREAD_COLOR,
    )
    if decoded is None:
        raise HTTPException(status_code=400, detail="Invalid image")

    image_id = uuid4().hex
    image_base64 = base64.b64encode(content).decode("utf-8")
    timestamp = captured_at or datetime.now(timezone.utc).isoformat()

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
        "source": "fastapi_upload",
    }

    try:
        get_incoming_ref().child(image_id).set(record)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Firebase Realtime Database upload failed: {exc}",
        )

    return {
        "image_id": image_id,
        "status": "pending",
        "message": "Image saved in Firebase Realtime Database",
    }


# ---------------------------------------------------------
# LIST IMAGES - AUTHENTICATED AND FARM-OWNERSHIP FILTERED
# ---------------------------------------------------------

@app.get("/api/v1/images")
def list_images(
    farm_id: str | None = None,
    field_id: str | None = None,
    camera_id: str | None = None,
    processing_status: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if farm_id:
        verify_farm_ownership(db, user, farm_id)
        owned_ids = [farm_id]
    else:
        owned_ids = get_owned_farm_ids(db, user)

    query = select(ImageFrame).where(ImageFrame.farm_id.in_(owned_ids))

    if field_id:
        query = query.where(ImageFrame.field_id == field_id)
    if camera_id:
        query = query.where(ImageFrame.camera_id == camera_id)
    if processing_status:
        query = query.where(
            ImageFrame.processing_status == processing_status
        )

    query = apply_date_filters(query, start_date, end_date)

    total = db.scalar(
        select(func.count()).select_from(query.subquery())
    ) or 0

    frames = db.scalars(
        query.order_by(ImageFrame.captured_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    images = [
        serialize_image(frame, get_latest_analysis(db, frame.image_id))
        for frame in frames
    ]

    return {
        "total": total,
        "count": len(images),
        "limit": limit,
        "offset": offset,
        "images": images,
    }


# ---------------------------------------------------------
# IMAGE DETAILS AND IMAGE FILES
# ---------------------------------------------------------

@app.get("/api/v1/images/{image_id}")
def get_image_details(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    frame = get_owned_frame(db, user, image_id)
    analysis = get_latest_analysis(db, image_id)
    return serialize_image(frame, analysis)


@app.get("/api/v1/images/{image_id}/original")
def get_original_image(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    frame = get_owned_frame(db, user, image_id)
    path = resolve_image_path(frame.original_storage_path)

    media_type = (
        "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    )
    return FileResponse(path=path, media_type=media_type, filename=path.name)


@app.get("/api/v1/images/{image_id}/annotated")
def get_annotated_image(
    image_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    frame = get_owned_frame(db, user, image_id)
    path = resolve_image_path(frame.annotated_storage_path)
    media_type = (
        "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    )
    return FileResponse(path=path, media_type=media_type, filename=path.name)


# ---------------------------------------------------------
# DASHBOARD SUMMARY
# ---------------------------------------------------------

@app.get("/api/v1/dashboard/summary")
def dashboard_summary(
    farm_id: str | None = None,
    field_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if farm_id:
        verify_farm_ownership(db, user, farm_id)
        owned_ids = [farm_id]
    else:
        owned_ids = get_owned_farm_ids(db, user)

    query = select(ImageFrame).where(ImageFrame.farm_id.in_(owned_ids))

    if field_id:
        query = query.where(ImageFrame.field_id == field_id)

    query = apply_date_filters(query, start_date, end_date)
    frames = db.scalars(query).all()

    total = len(frames)
    processed = sum(f.processing_status == "processed" for f in frames)
    pending = sum(
        f.processing_status in ("pending", "processing") for f in frames
    )
    errors = sum(f.processing_status == "error" for f in frames)

    analyses = []
    for frame in frames:
        analysis = get_latest_analysis(db, frame.image_id)
        if analysis:
            analyses.append(analysis)

    def average(attribute):
        values = [
            getattr(item, attribute)
            for item in analyses
            if getattr(item, attribute) is not None
        ]
        return round(sum(values) / len(values), 2) if values else None

    latest_frame = max(
        frames,
        key=lambda f: f.captured_at or datetime.min.replace(tzinfo=timezone.utc),
        default=None,
    )

    return {
        "total_images": total,
        "processed_images": processed,
        "pending_images": pending,
        "error_images": errors,
        "average_vegetation_coverage_pct": average("vegetation_coverage_pct"),
        "average_exposed_soil_pct": average("exposed_soil_pct"),
        "average_yellowing_pct": average("yellowing_pct"),
        "latest_image": (
            serialize_image(
                latest_frame,
                get_latest_analysis(db, latest_frame.image_id),
            )
            if latest_frame else None
        ),
    }


# ---------------------------------------------------------
# OVERALL FARM REPORT
# ---------------------------------------------------------

@app.get("/api/v1/reports/overall")
def overall_report(
    farm_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if farm_id:
        farm = verify_farm_ownership(db, user, farm_id)
        owned_ids = [farm_id]
        farm_name = farm.name
    else:
        owned_ids = get_owned_farm_ids(db, user)
        farm_name = "All my farms"

    frame_query = select(ImageFrame).where(
        ImageFrame.farm_id.in_(owned_ids)
    )
    frame_query = apply_date_filters(frame_query, start_date, end_date)

    frames = db.scalars(frame_query).all()
    image_ids = [frame.image_id for frame in frames]

    analyses = []
    for image_id in image_ids:
        analysis = get_latest_analysis(db, image_id)
        if analysis:
            analyses.append(analysis)

    def average(attribute):
        values = [
            getattr(item, attribute)
            for item in analyses
            if getattr(item, attribute) is not None
        ]
        return round(sum(values) / len(values), 2) if values else None

    processed_count = sum(
        frame.processing_status == "processed" for frame in frames
    )

    # Build daily image counts for a simple activity trend.
    daily_counts = {}
    for frame in frames:
        if frame.captured_at:
            day = frame.captured_at.date().isoformat()
            daily_counts[day] = daily_counts.get(day, 0) + 1

    return {
        "farm_name": farm_name,
        "farm_id": farm_id,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "total_images": len(frames),
        "processed_images": processed_count,
        "pending_images": sum(
            f.processing_status in ("pending", "processing") for f in frames
        ),
        "failed_images": sum(
            f.processing_status == "error" for f in frames
        ),
        "analysed_images": len(analyses),
        "average_vegetation_coverage_pct": average(
            "vegetation_coverage_pct"
        ),
        "average_exposed_soil_pct": average("exposed_soil_pct"),
        "average_yellowing_pct": average("yellowing_pct"),
        "average_exg_mean": average("exg_mean"),
        "average_vari_mean": average("vari_mean"),
        "average_gli_mean": average("gli_mean"),
        "weed_detection": {
            "available": False,
            "message": "Weed detection model has not been connected yet.",
        },
        "daily_image_counts": [
            {"date": day, "images": count}
            for day, count in sorted(daily_counts.items())
        ],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }