# AgriVision – Smart Agriculture Monitoring System

AgriVision is an intelligent agriculture monitoring platform designed to monitor crop fields using camera imagery, image processing, and data analytics.

The system captures field images using an IMOU IP camera, transfers images through an ESP32 device to Firebase, processes images on an Ubuntu PC using Python and FastAPI, and stores numerical analysis results and image references in Neon PostgreSQL.

The platform is designed to support multiple users, farms, fields, and cameras.

---

## 1. System Architecture

### Main Data Flow

```text
IMOU Cruiser SC IP Camera
          |
          | HTTP Snapshot / ONVIF
          v
       ESP32 DevKit
          |
          | Wi-Fi + HTTPS
          v
 Firebase Realtime Database
          |
          | Incoming Image Queue
          v
     Ubuntu PC Worker
          |
          v
   FastAPI Processing Pipeline
          |
          +----------------------+
          |                      |
          v                      v
  Image Processing         Firebase Storage
  RGB Vegetation Metrics   Original / Annotated Images
  ExG / VARI / GLI
  Yellow Pixel Analysis
          |
          v
   Neon PostgreSQL
          |
          v
    FastAPI REST API
          |
          v
    AgriVision Frontend
```

### Component Responsibilities

| Component | Responsibility |
|---|---|
| IMOU Camera | Captures field images |
| ESP32 DevKit | Controls scheduled capture and transfers JPEG images |
| Firebase Realtime Database | Receives incoming image records and queue metadata |
| Firebase Storage | Stores original and processed images |
| Ubuntu PC | Runs the processing pipeline |
| FastAPI | Provides backend APIs and processing integration |
| Python Worker | Retrieves and processes incoming images |
| Neon PostgreSQL | Stores users, farms, fields, image metadata and analysis results |
| Next.js Frontend | Displays farm dashboards, images, metrics and reports |

**Important hardware note:** The ESP32 DevKit V1 is not an ESP32-CAM and does not have PSRAM or an SD card in the current configuration. It retrieves JPEG snapshots from the IMOU camera over the network. JPEG size and available heap must be checked before allocating image memory. Large main-stream snapshots may exceed available RAM.

---

## 2. Repository Structure

```text
smart-agriculture-monitoring/
│
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── firebase_service.py
│   ├── image_analysis.py
│   ├── pipeline.py
│   ├── worker.py
│   └── auth.py
│
├── credentials/
│   └── firebase-service-account.json
│
├── temp_uploads/
│
├── tests/
│
├── .env
├── .env.example
├── .gitignore
├── pyproject.toml
├── uv.lock
└── README.md
```

The actual repository may contain additional modules as development progresses.

---

## 3. Requirements

### Hardware

- IMOU Cruiser SC IP Camera
- ESP32 DevKit V1 (ESP32-WROOM-32)
- Ubuntu/Linux PC or server
- Wi-Fi network
- Stable power supply for the camera and ESP32

### Software

- Python 3.11
- uv package manager
- FastAPI
- PostgreSQL / Neon
- Firebase Realtime Database
- Firebase Storage
- Firebase Admin SDK
- Arduino IDE
- ESP32 Arduino Core

---

## 4. Backend Installation

Clone the repository:

```bash
git clone https://github.com/jeetashkumar/smart-agriculture-monitoring.git

cd smart-agriculture-monitoring
```

Install `uv` if it is not already installed:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Check installation:

```bash
uv --version
python3 --version
```

Create and synchronize the Python environment:

```bash
uv sync
```

If the project requires Python 3.11:

```bash
uv python install 3.11
uv python pin 3.11
uv sync
```

Activate the virtual environment if needed:

```bash
source .venv/bin/activate
```

Alternatively, run commands using `uv run` without manually activating the environment.

---

## 5. Environment Configuration
Create the environment file:

```bash
cp .env.example .env
```

Create the credentials directory:

```bash
mkdir -p credentials
```

Place the Firebase service-account JSON file here:

```text
credentials/firebase-service-account.json
```

Configure `.env` with the required values.

Example:

```env
# Application
APP_NAME=Agriculture Monitoring API
APP_VERSION=0.2.0
API_HOST=0.0.0.0
API_PORT=8000

# Neon PostgreSQL
DATABASE_URL=postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require

# Firebase
FIREBASE_CREDENTIALS=credentials/firebase-service-account.json
FIREBASE_STORAGE_BUCKET=YOUR_PROJECT.firebasestorage.app
FIREBASE_DATABASE_URL=https://YOUR_PROJECT-default-rtdb.firebaseio.com

# Firebase queue paths
FIREBASE_INCOMING_PREFIX=agriculture/incoming
FIREBASE_PROCESSED_PREFIX=agriculture/processed

# Worker
POLL_SECONDS=5

# Temporary image storage
LOCAL_TEMP_DIR=temp_uploads
```

Use the actual values from your Firebase and Neon projects.

**Security:**

- Never commit `.env`.
- Never commit Firebase service-account JSON files.
- Do not make Firebase Storage publicly writable.
- Do not expose database credentials in frontend code.
- Use restricted Firebase database and storage rules.

---

## 6. Firebase Configuration
Enable the following services in Firebase Console:

1. Firebase Authentication, if required by the ESP32 email/password authentication method.
2. Firebase Realtime Database.
3. Firebase Storage.

### Firebase Realtime Database
The incoming image queue uses:

```text
/agriculture/incoming/
```

The processed records may use:

```text
/agriculture/processed/
```

### Firebase Storage
Original and annotated images should be stored in Firebase Storage.

Example structure:

```text
agriculture/
│
├── incoming/
│   └── farm_001/
│       └── field_001/
│           └── image_001.jpg
│
└── processed/
    └── farm_001/
        └── field_001/
            └── image_001_annotated.jpg
```

Firebase Storage should be used for long-term image files rather than keeping large Base64 images permanently in Realtime Database.

---

## 7. ESP32 Camera Capture and Upload

The ESP32 connects to the IMOU camera through its HTTP snapshot endpoint.
Current camera configuration:

```text
Camera IP: 192.168.100.2
HTTP Port: 80
Snapshot endpoint:
/onvifsnapshot/media_service/snapshot?channel=1&subtype=0
```

The current configuration uses:

```text
subtype=0
```

This requests the main stream. Its JPEG size can be considerably larger than the available RAM of an ESP32-WROOM.

### Current capture schedule

The intended deployment schedule is:

- One image every hour, 24 hours per day.
- Karachi timezone: UTC+05:00.
- NTP synchronization after startup.
- Automatic Firebase token refresh.
- Retry failed captures/uploads.
- Persistent capture progress using ESP32 Preferences.

The previous experimental schedule also included additional nighttime and security captures. The firmware should use one clearly defined production schedule to avoid unintended duplicate captures.

### ESP32 Memory Considerations

The ESP32-WROOM has limited RAM and no PSRAM.
The firmware must:

- Check HTTP Content-Length before allocating memory.
- Check the largest available contiguous heap block.
- Reject JPEGs that exceed the configured memory limit.
- Release JPEG memory after upload.
- Avoid holding unnecessary copies of image data.
- Avoid allocating the complete Base64 representation in RAM.

**Important:** Base64 increases the payload size by approximately 33%. The current firmware streams Base64 in chunks, which avoids allocating another complete Base64 buffer, but it still holds the original JPEG in RAM.

If the main-stream JPEG is too large, lower the camera snapshot resolution/quality or use an alternative upload architecture. Do not assume that a 5MP JPEG will fit into ESP32 RAM.

### Arduino Libraries
Install the compatible ESP32 Arduino board package and required libraries:
- ArduinoJson
- ESP32 WiFi
- ESP32 HTTPClient
- ESP32 WiFiClientSecure
- ESP32 Preferences
- ESP32 MD5Builder
- ESP32 SHA2Builder

The MD5 and SHA-256 implementations must match the installed Arduino-ESP32 core version.

### Upload Procedure
1. Open Arduino IDE.
2. Select ESP32 Dev Module.
3. Select the correct serial port.
4. Configure flash settings for the actual board.
5. Upload the firmware.
6. Open Serial Monitor at 115200 baud.
7. Verify Wi-Fi connection and NTP synchronization.
8. Verify Firebase authentication.
9. Verify a successful image upload.

Expected startup messages:

```text
Wi-Fi connected.
Synchronizing Karachi time...
Karachi time: YYYY-MM-DD HH:MM:SS PKT
Setup completed.
Waiting for the next eligible hourly capture.
```

Expected successful upload:

```text
Scheduled hourly capture: YYYY-MM-DD HH:00 PKT
Signing in to Firebase...
Firebase Authentication successful.
JPEG captured.
Firebase upload successful.
```

The exact messages depend on the firmware version.

---

## 8. Firebase Image Queue
There are two possible ingestion methods. They should not be mixed without corresponding changes to the worker.

### Method A: Current ESP32 Base64 Upload
The current ESP32 firmware uploads JPEG data directly into Realtime Database:

```text
/agriculture/incoming/<image_id>
```

Example record:

```json
{
  "image_id": "imou_camera_001_499230",
  "farm_id": "farm_001",
  "field_id": "field_001",
  "camera_id": "imou_camera_001",
  "captured_at": "2026-12-14T12:00:00+05:00",
  "image_base64": "BASE64_ENCODED_JPEG_DATA",
  "sha256": "SHA256_HASH",
  "file_size_bytes": 120000,
  "status": "pending",
  "source": "esp32"
}
```

The Python worker must decode the Base64 JPEG before processing.

### Method B: Firebase Storage + Metadata Queue

For a more scalable deployment, upload the JPEG as a binary object to Firebase Storage and put only its path and metadata in Realtime Database.

Example Storage path:

```text
agriculture/incoming/farm_001/field_001/image_001.jpg
```

Example queue record:

```json
{
  "image_id": "image_001",
  "farm_id": "farm_001",
  "field_id": "field_001",
  "camera_id": "imou_camera_001",
  "captured_at": "2026-12-14T12:00:00+05:00",
  "storage_path": "agriculture/incoming/farm_001/field_001/image_001.jpg",
  "status": "pending"
}
```

The worker downloads the binary image from Storage.

**Recommendation:** Use Method B for long-term deployment because Realtime Database is intended for queue metadata and application state, not as a long-term image archive.

---

## 9. Start FastAPI Backend

From the project root:

```bash
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

For development with automatic reload:

```bash
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Health check:

```bash
curl http://127.0.0.1:8000/health
```

Expected response:

```json
{
  "status": "ok",
  "service": "agriculture-monitoring-api",
  "version": "0.2.0"
}
```

Open API documentation:

```text
http://127.0.0.1:8000/docs
```

---

## 10. Start the Background Worker

Open another terminal:

```bash
cd ~/Desktop/agri_imou
```

If the repository is in a different location, use its actual directory.

Run:

```bash
uv run python -m app.worker
```

The worker is responsible for:

1. Reading pending image records from Firebase.
2. Downloading or decoding the corresponding JPEG.
3. Validating the image.
4. Running image analysis.
5. Generating an annotated image.
6. Uploading the annotated image to Firebase Storage.
7. Saving analysis results and image paths in Neon PostgreSQL.
8. Updating the queue record's processing status.

### Worker performance recommendations

For long-running deployment:

- Avoid downloading the complete incoming node on every poll.
- Retrieve only pending records.
- Process a limited number of images per batch.
- Use processing status and retry tracking.
- Avoid processing the same image multiple times.
- Set suitable network timeouts.
- Remove or archive Base64 image payloads after successful processing.
- Log failed image IDs and processing errors.

A five-second polling interval is a configuration value, not a requirement to download all images every five seconds.

---

## 11. Test Image Upload Through FastAPI

The API can also accept a JPEG directly from a PC.

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/images/upload \
  -F "file=@/absolute/path/to/test.jpg" \
  -F "farm_id=farm_001" \
  -F "field_id=field_001" \
  -F "camera_id=imou_camera_001"
```

This route is useful for testing image processing independently of the ESP32.

---

## 12. Image Processing

The current RGB image analyzer calculates preliminary vegetation indicators.

### Current metrics

| Metric | Description |
|---|---|
| ExG | Excess Green Index |
| VARI | Visible Atmospherically Resistant Index |
| GLI | Green Leaf Index |
| Vegetation Coverage | Estimated percentage of vegetation pixels |
| Exposed Pixels | Estimated non-vegetation percentage |
| Yellow Pixel Percentage | Estimated yellow-colored pixel percentage |

The system also generates an annotated image with vegetation pixels highlighted.

### Important scientific limitation

These are RGB-derived visual indicators.

They are not equivalent to:

- NDVI
- NDRE
- Chlorophyll concentration
- Nitrogen concentration
- Soil moisture
- Disease diagnosis

Reliable agronomic interpretation requires field calibration, appropriate image acquisition conditions and validation against ground measurements.

Future crop-specific weed and disease detection models can be integrated into the processing pipeline.

---

## 13. Database Architecture

Neon PostgreSQL is the main application database.

It stores structured information such as:

- User accounts
- Farms
- Fields
- Camera associations
- Image metadata
- Image processing status
- RGB analysis metrics
- Original image paths
- Annotated image paths
- Historical analysis results

Firebase is used for camera ingestion, queue management and image storage.

The frontend should retrieve processed data through FastAPI rather than reading raw ESP32 image payloads directly.

One user can have multiple farms, and each farm can have multiple fields and cameras.

Existing image-processing tables should remain compatible when adding authentication and farm ownership functionality.

---

## 14. Frontend Integration

The AgriVision frontend is built with Next.js and React.

The frontend communicates with FastAPI.

Example development commands:

```bash
cd ~/Desktop/smart-agriculture-frontend
npm install
npm run dev
```

Open:

```text
http://localhost:3000
```

The frontend should display:

- User-specific farms
- Farm and field selection
- Camera information
- Original images
- Annotated images
- Selected-time image results
- RGB vegetation metrics
- Historical trends
- Overall farm reports
- Future weed and disease detection modules

Neon-backed authentication should be used for frontend login, signup and password reset. Firebase device authentication is separate from frontend user authentication.

---

## 15. Network and Connectivity Checks

### Check backend health

```bash
curl http://127.0.0.1:8000/health
```

### Check whether the camera is reachable

```bash
ping 192.168.100.2
```

### Check camera HTTP port

```bash
nc -vz 192.168.100.2 80
```

### Check Firebase HTTPS connectivity

```bash
curl -I https://weatherstation1-b92a1-default-rtdb.firebaseio.com/
```

An HTTP response, including an authorization error, confirms that an HTTPS connection was established. It does not prove that the ESP32 credentials or database rules are correct.

### Check local network address

```bash
hostname -I
```

### Check running backend processes

```bash
ps aux | grep uvicorn
```

### Check worker processes

```bash
ps aux | grep app.worker
```

---

## 16. Troubleshooting

### ESP32: Firebase sign-in failed, HTTP -1

HTTP -1 usually indicates a connection-level failure rather than an HTTP authentication response.

Check:

- Wi-Fi connection.
- DNS resolution.
- Firebase HTTPS connectivity.
- Available free heap.
- Largest contiguous heap block.
- TLS handshake timeout.
- Firebase API key and network configuration.

Authenticate before allocating the JPEG buffer to reduce memory pressure.

### ESP32: JPEG exceeds available RAM

The main-stream snapshot may be too large for ESP32-WROOM.

Check:

- Camera snapshot resolution.
- JPEG quality.
- Content-Length.
- Largest free heap block.

Do not increase the memory limit without measuring actual available memory.

### Python worker: Firebase read timeout

If the worker times out while accessing:

```text
/agriculture/incoming.json
```

it may be downloading a large collection containing Base64 images.

The worker should retrieve only pending records or use a more efficient queue design.

### FastAPI: Database connection error

Check:

- `DATABASE_URL`.
- Neon database availability.
- SSL connection settings.
- Network connectivity.

### Firebase permission denied

Check:

- Firebase authentication.
- Realtime Database rules.
- Firebase Storage rules.
- Service-account permissions.
- ID token validity.

---

## 17. Long-Term Deployment Recommendations

The target deployment is continuous field monitoring for a month or longer.

Recommended practices:

1. Capture one image per hour, giving 24 scheduled images per day.
2. Synchronize the clock using NTP.
3. Use Karachi timezone (UTC+05:00).
4. Persist the last successful capture slot in ESP32 Preferences.
5. Retry temporary network failures.
6. Monitor available heap before JPEG allocation.
7. Avoid storing images in ESP32 internal flash.
8. Use Firebase Storage for original and annotated JPEGs.
9. Keep Realtime Database records lightweight.
10. Run the worker continuously using a process manager such as systemd.
11. Log upload failures and processing errors.
12. Test the full system continuously for at least 24–72 hours before field deployment.

**Important limitations:**

- The current ESP32 firmware has no persistent JPEG queue. Images missed during a long Wi-Fi outage cannot automatically be recovered.
- Preferences can preserve scheduling metadata but cannot replace an SD card or image-storage queue.
- A stable power supply and reliable Wi-Fi are essential.
- A month-long deployment should be validated under actual field conditions before being considered reliable.

---

## 18. Useful Development Commands

### Backend

```bash
# Enter project
cd ~/Desktop/agri_imou

# Synchronize dependencies
uv sync

# Activate environment
source .venv/bin/activate

# Start API
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000

# Start API with reload
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Start worker
uv run python -m app.worker

# Check health
curl http://127.0.0.1:8000/health

# Run tests, if configured
uv run pytest
```

### Frontend

```bash
cd ~/Desktop/smart-agriculture-frontend

npm install
npm run dev
npm run build
```

### Git

```bash
# Check changes
git status

# Review changes
git diff

# Stage README
git add README.md

# Commit
git commit -m "Update AgriVision documentation"

# Push
git push origin main
```

