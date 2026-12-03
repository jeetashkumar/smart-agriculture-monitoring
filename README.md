<<<<<<< HEAD
# Agriculture Monitoring Starter

This starter accepts crop images, stores originals in Firebase Storage, queues metadata in Firebase Realtime Database, processes RGB metrics on the PC, stores numerical results and image paths in Neon PostgreSQL, and saves an annotated image in Firebase Storage.

## Important hardware note

A normal ESP32 DevKit V1 has no camera sensor and cannot decode/relay the IMOU 5MP video stream. If the image originates from the IMOU camera, use the Ubuntu PC with a supported RTSP/ONVIF stream to extract JPEG frames. The ESP32 can send weather sensor readings, triggers and status. If you have a separate ESP32-CAM or another JPEG-producing device, it can upload images using the same Firebase Storage + Realtime Database queue contract described below.

## 1. Install

From `~/Desktop/weather_station`:

```bash
cd agriculture_monitoring_starter
uv sync
cp .env.example .env
mkdir -p credentials
```

Edit `.env` and add Neon and Firebase values. Put your Firebase service account JSON at `credentials/firebase-service-account.json`.

Enable Firebase Storage and Realtime Database. Set Firebase Storage rules so only authenticated service accounts / authorized devices can write. Do not make the bucket public.

## 2. Start API

```bash
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Health check: `http://127.0.0.1:8000/health`

## 3. Start worker in another terminal

```bash
cd ~/Desktop/weather_station/agriculture_monitoring_starter
uv run python -m app.worker
```

## 4. Test with a local JPEG

```bash
curl -X POST http://127.0.0.1:8000/api/v1/images/upload   -F "file=@/absolute/path/to/test.jpg"   -F "farm_id=farm_001"   -F "field_id=field_001"   -F "camera_id=camera_001"
```

The API uploads the original image to Firebase Storage and creates a pending queue item in Realtime Database. The worker downloads it, computes RGB metrics, uploads an annotated image, and stores results in Neon.

## 5. Firebase queue contract for an ESP32-CAM / JPEG-producing device

Upload the binary JPEG to Firebase Storage, for example:

`agriculture/incoming/farm_001/field_001/<image_id>.jpg`

Then create this Realtime Database record at `/agriculture/incoming/<image_id>`:

```json
{
  "image_id": "unique-image-id",
  "farm_id": "farm_001",
  "field_id": "field_001",
  "camera_id": "camera_001",
  "captured_at": "2026-11-27T10:30:00+00:00",
  "storage_path": "agriculture/incoming/farm_001/field_001/unique-image-id.jpg",
  "status": "pending"
}
```

The PC worker polls pending queue records and updates their status. For a standard ESP32 DevKit, do not attempt to pull the IMOU RTSP stream through it.

## 6. Current analysis scope

The initial analyzer calculates:
- RGB vegetation coverage estimate
- exposed-pixel estimate (currently the complement of the vegetation mask)
- ExG, VARI and GLI
- yellow-colour pixel percentage
- annotated image with vegetation pixels overlaid

These are preliminary RGB image indicators, not NDVI, NDRE, disease diagnosis, nitrogen or moisture measurements. Crop/field masks and calibration are needed before treating them as field-level measurements. Weed count and disease detections are intentionally not fabricated; they remain null/empty until crop-specific trained models are added.

## 7. Data flow

JPEG -> Firebase Storage
metadata -> Firebase Realtime Database queue
PC worker -> RGB analysis
results + image paths -> Neon PostgreSQL
annotated JPEG -> Firebase Storage
=======
# smart-agriculture-monitoring
agricultural land, camera and sensor analysis
>>>>>>> a23509aeae86aeac4e3b4b2ab51102c4586fdce1
