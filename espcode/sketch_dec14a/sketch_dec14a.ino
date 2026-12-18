/*
  IMOU Cruiser SC -> ESP32-WROOM-32 -> Firebase RTDB

  No PSRAM or SD card required.
  JPEG is streamed from the camera to Firebase in small chunks.
  No complete JPEG buffer is allocated in ESP32 RAM.

  Schedule:
    One image every hour, 24 hours/day.
    Karachi timezone: UTC+05:00.
    Retry failed uploads every 60 seconds.

  Firebase destination:
    /agriculture/incoming/<image_id>.json

  Arduino libraries:
    - ArduinoJson
    - ESP32 Arduino core (WiFi, HTTPClient, Preferences, SHA2Builder)
*/
 
#include <WiFi.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <MD5Builder.h>
#include <SHA2Builder.h>
#include <esp_system.h>
#include <time.h>

// ============================================================
// 1. USER SETTINGS
// ============================================================

// Wi-Fi
const char* WIFI_SSID     = "Jazz 4G MIFI_6DCC";
const char* WIFI_PASSWORD = "22978554";

// IMOU camera
const char* CAMERA_IP       = "192.168.2.102";
const uint16_t CAMERA_PORT  = 80;
const char* CAMERA_USERNAME = "admin";
const char* CAMERA_PASSWORD = "L2DEDD2E";

// subtype=0 is the main stream.
// Keep this if you want the camera's main-stream snapshot.
const char* CAMERA_SNAPSHOT_URI =
  "/onvifsnapshot/media_service/snapshot?channel=1&subtype=0";

// Firebase Authentication
const char* FIREBASE_WEB_API_KEY = "AIzaSyDE1ylzlm_7pxAgXFVtXjUeOz_NLWv592c";
const char* FIREBASE_EMAIL       = "jeetashkumar2019@gmail.com";
const char* FIREBASE_PASSWORD    = "Jetash#456";

// Firebase Realtime Database hostname.
// Hostname only; no https:// and no trailing slash.
const char* RTDB_HOST =
  "weatherstation1-b92a1-default-rtdb.firebaseio.com";

// AgriVision metadata
const char* FARM_ID   = "farm_001";
const char* FIELD_ID  = "field_001";
const char* CAMERA_ID = "imou_camera_001";

// ============================================================
// 2. CONFIGURATION
// ============================================================

// A safety limit, NOT a RAM allocation size.
// Increase only if you have tested the camera and Firebase path.
const size_t MAX_JPEG_BYTES = 3UL * 1024UL * 1024UL;

// The ESP32 only holds this small working buffer.
const size_t STREAM_CHUNK_SIZE = 768;

// Network timeouts
const uint32_t WIFI_CONNECT_TIMEOUT_MS = 20000UL;
const uint32_t CAMERA_CONNECT_TIMEOUT_MS = 12000UL;
const uint32_t CAMERA_READ_TIMEOUT_MS = 15000UL;
const uint32_t FIREBASE_CONNECT_TIMEOUT_MS = 25000UL;
const uint32_t FIREBASE_RESPONSE_TIMEOUT_MS = 45000UL;

// Retry failed scheduled capture every minute.
const uint32_t RETRY_INTERVAL_MS = 60000UL;

// Refresh Firebase token before its usual expiry.
const uint32_t FIREBASE_TOKEN_REFRESH_MS =
  50UL * 60UL * 1000UL;

// NTP synchronization
const uint32_t NTP_SYNC_RETRY_MS = 60000UL;

// Karachi is UTC+05:00. POSIX timezone sign is reversed.
const char* TIMEZONE = "PKT-5";

// ============================================================
// 3. GLOBALS
// ============================================================

Preferences preferences;

String firebaseIdToken = "";

uint32_t firebaseTokenIssuedAt = 0;

bool clockIsValid = false;

uint32_t lastSuccessfulHour = 0;

uint32_t attemptedHour = 0;

unsigned long lastCaptureAttemptAt = 0;
unsigned long lastNtpAttemptAt = 0;

static const char BASE64_TABLE[] =
  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static const char* INCOMING_PATH =
  "/agriculture/incoming/";

// ============================================================
// 4. GENERAL HELPERS
// ============================================================

bool isPlaceholder(const char* value) {
  return value == nullptr ||
         strlen(value) == 0 ||
         String(value).startsWith("YOUR_");
}

template <typename ClientType>
bool writeAll(
  ClientType& client,
  const uint8_t* data,
  size_t length
) {
  size_t sent = 0;
  unsigned long lastProgress = millis();

  while (sent < length) {

    if (!client.connected() && !client.available()) {
      return false;
    }

    size_t n = client.write(data + sent, length - sent);

    if (n > 0) {
      sent += n;
      lastProgress = millis();
    } else {
      if (millis() - lastProgress > 10000UL) {
        return false;
      }

      delay(1);
    }

    yield();
  }

  return true;
}

template <typename ClientType>
bool writeAll(ClientType& client, const String& value) {
  return writeAll(
    client,
    reinterpret_cast<const uint8_t*>(value.c_str()),
    value.length()
  );
}

// Read exactly the requested number of bytes.
// This uses only the supplied small buffer.
bool readExact(
  WiFiClient* stream,
  uint8_t* buffer,
  size_t length
) {
  if (!stream || !buffer) {
    return false;
  }

  size_t received = 0;
  unsigned long lastByteAt = millis();

  while (received < length) {

    int availableBytes = stream->available();

    if (availableBytes > 0) {

      size_t remaining = length - received;

      size_t amount = (size_t)availableBytes;

      if (amount > remaining) {
        amount = remaining;
      }

      int n = stream->readBytes(
        buffer + received,
        amount
      );

      if (n > 0) {
        received += (size_t)n;
        lastByteAt = millis();
      }

    } else {

      if (!stream->connected()) {
        return false;
      }

      if (millis() - lastByteAt > CAMERA_READ_TIMEOUT_MS) {
        return false;
      }

      delay(2);
      yield();
    }
  }

  return true;
}

// ============================================================
// 5. CAMERA DIGEST AUTHENTICATION
// ============================================================

String md5Hex(const String& value) {

  MD5Builder md5;

  md5.begin();

  md5.add(
    reinterpret_cast<const uint8_t*>(value.c_str()),
    value.length()
  );

  md5.calculate();

  return md5.toString();
}

String extractDigestParam(
  const String& header,
  const String& key
) {
  int idx = header.indexOf(key + "=\"");

  if (idx >= 0) {

    int start = idx + key.length() + 2;

    int end = header.indexOf('"', start);

    if (end < 0) {
      return "";
    }

    return header.substring(start, end);
  }

  idx = header.indexOf(key + "=");

  if (idx < 0) {
    return "";
  }

  int start = idx + key.length() + 1;

  int end = header.indexOf(',', start);

  if (end < 0) {
    end = header.length();
  }

  String value = header.substring(start, end);

  value.trim();

  return value;
}

String digestAuthHeader(
  const String& challenge,
  const String& method,
  const String& uri
) {
  String realm = extractDigestParam(challenge, "realm");
  String nonce = extractDigestParam(challenge, "nonce");
  String qop = extractDigestParam(challenge, "qop");

  if (realm.isEmpty() || nonce.isEmpty()) {
    return "";
  }

  if (qop.length() && qop.indexOf("auth") < 0) {
    return "";
  }

  const char* nc = "00000001";

  char randomHex[17];

  snprintf(
    randomHex,
    sizeof(randomHex),
    "%08lx%08lx",
    (unsigned long)esp_random(),
    (unsigned long)esp_random()
  );

  String cnonce(randomHex);

  String ha1 = md5Hex(
    String(CAMERA_USERNAME) + ":" +
    realm + ":" +
    CAMERA_PASSWORD
  );

  String ha2 = md5Hex(
    method + ":" + uri
  );

  if (ha1.isEmpty() || ha2.isEmpty()) {
    return "";
  }

  String response;

  if (qop.length()) {

    response = md5Hex(
      ha1 + ":" +
      nonce + ":" +
      nc + ":" +
      cnonce + ":auth:" +
      ha2
    );

  } else {

    response = md5Hex(
      ha1 + ":" +
      nonce + ":" +
      ha2
    );
  }

  if (response.isEmpty()) {
    return "";
  }

  String header =
    "Digest username=\"" + String(CAMERA_USERNAME) +
    "\", realm=\"" + realm +
    "\", nonce=\"" + nonce +
    "\", uri=\"" + uri +
    "\", response=\"" + response + "\"";

  if (qop.length()) {

    header +=
      ", qop=auth, nc=" + String(nc) +
      ", cnonce=\"" + cnonce + "\"";
  }

  header += ", algorithm=MD5";

  String opaque = extractDigestParam(challenge, "opaque");

  if (opaque.length()) {
    header += ", opaque=\"" + opaque + "\"";
  }

  return header;
}

// ============================================================
// 6. OPEN CAMERA SNAPSHOT STREAM
// ============================================================

bool openCameraSnapshot(
  HTTPClient& imageHttp,
  WiFiClient& imageClient,
  size_t& jpegLength
) {
  jpegLength = 0;

  String uri = String(CAMERA_SNAPSHOT_URI);

  String url =
    "http://" + String(CAMERA_IP) +
    ":" + String(CAMERA_PORT) +
    uri;

  // First request: obtain Digest challenge.
  WiFiClient challengeClient;

  HTTPClient challengeHttp;

  challengeHttp.setConnectTimeout(CAMERA_CONNECT_TIMEOUT_MS);
  challengeHttp.setTimeout(CAMERA_CONNECT_TIMEOUT_MS);

  const char* responseHeaders[] = {
    "WWW-Authenticate"
  };

  if (!challengeHttp.begin(challengeClient, url)) {
    Serial.println("Camera: challenge request could not start.");
    return false;
  }

  challengeHttp.collectHeaders(responseHeaders, 1);

  int challengeStatus = challengeHttp.GET();

  String challenge =
    challengeHttp.header("WWW-Authenticate");

  challengeHttp.end();

  if (challengeStatus != 401 || challenge.isEmpty()) {
    Serial.printf(
      "Camera challenge failed. HTTP %d\n",
      challengeStatus
    );

    return false;
  }

  String authorization =
    digestAuthHeader(challenge, "GET", uri);

  if (authorization.isEmpty()) {
    Serial.println("Camera Digest header could not be generated.");
    return false;
  }

  // Second request: authenticated snapshot.
  imageClient.setTimeout(CAMERA_READ_TIMEOUT_MS);

  imageHttp.setConnectTimeout(CAMERA_CONNECT_TIMEOUT_MS);
  imageHttp.setTimeout(CAMERA_READ_TIMEOUT_MS);

  if (!imageHttp.begin(imageClient, url)) {
    Serial.println("Camera: authenticated request could not start.");
    return false;
  }

  imageHttp.addHeader(
    "Authorization",
    authorization
  );

  int status = imageHttp.GET();

  if (status != 200) {
    Serial.printf(
      "Camera snapshot failed. HTTP %d\n",
      status
    );

    imageHttp.end();

    return false;
  }

  int contentLength = imageHttp.getSize();

  if (contentLength <= 0) {

    Serial.println(
      "Camera did not provide a valid Content-Length. "
      "Cannot safely stream this response."
    );

    imageHttp.end();

    return false;
  }

  if ((size_t)contentLength > MAX_JPEG_BYTES) {

    Serial.printf(
      "JPEG is too large: %u bytes. Configured limit: %u bytes.\n",
      (unsigned)contentLength,
      (unsigned)MAX_JPEG_BYTES
    );

    imageHttp.end();

    return false;
  }

  jpegLength = (size_t)contentLength;

  Serial.printf(
    "Camera stream opened. JPEG size: %u bytes\n",
    (unsigned)jpegLength
  );

  return true;
}

// ============================================================
// 7. BASE64 STREAM ENCODER
// ============================================================

// Input chunks are 768 bytes except the final chunk.
// 768 is divisible by 3, so only the final chunk needs padding.

template <typename ClientType>
bool sendBase64Block(
  ClientType& client,
  const uint8_t* data,
  size_t length
) {
  char encoded[1024];

  size_t outputLength = 0;

  for (size_t i = 0; i < length; i += 3) {

    uint8_t a = data[i];

    bool hasB = (i + 1 < length);
    bool hasC = (i + 2 < length);

    uint8_t b = hasB ? data[i + 1] : 0;
    uint8_t c = hasC ? data[i + 2] : 0;

    encoded[outputLength++] = BASE64_TABLE[a >> 2];

    encoded[outputLength++] =
      BASE64_TABLE[((a & 0x03) << 4) | (b >> 4)];

    encoded[outputLength++] =
      hasB
        ? BASE64_TABLE[((b & 0x0F) << 2) | (c >> 6)]
        : '=';

    encoded[outputLength++] =
      hasC
        ? BASE64_TABLE[c & 0x3F]
        : '=';
  }

  return writeAll(
    client,
    reinterpret_cast<const uint8_t*>(encoded),
    outputLength
  );
}

// ============================================================
// 8. TIME / NTP
// ============================================================

bool syncClock() {

  configTzTime(
    TIMEZONE,
    "pool.ntp.org",
    "time.google.com",
    "time.cloudflare.com"
  );

  Serial.print("Synchronizing Karachi time");

  unsigned long started = millis();

  time_t now = time(nullptr);

  while (
    now < 1700000000 &&
    millis() - started < 30000UL
  ) {
    delay(500);

    Serial.print(".");

    now = time(nullptr);
  }

  Serial.println();

  clockIsValid = (now >= 1700000000);

  if (!clockIsValid) {
    Serial.println(
      "NTP unavailable. Hourly capture is paused."
    );

    return false;
  }

  struct tm localTime;

  localtime_r(&now, &localTime);

  Serial.printf(
    "Karachi time: %04d-%02d-%02d %02d:%02d:%02d PKT\n",
    localTime.tm_year + 1900,
    localTime.tm_mon + 1,
    localTime.tm_mday,
    localTime.tm_hour,
    localTime.tm_min,
    localTime.tm_sec
  );

  return true;
}

String currentIsoTimestamp() {

  time_t now = time(nullptr);

  if (now < 1700000000) {
    return "time_unavailable";
  }

  struct tm localTime;

  localtime_r(&now, &localTime);

  char buffer[32];

  strftime(
    buffer,
    sizeof(buffer),
    "%Y-%m-%dT%H:%M:%S+05:00",
    &localTime
  );

  return String(buffer);
}

// ============================================================
// 9. FIREBASE AUTHENTICATION
// ============================================================

bool firebaseSignIn() {

  if (
    isPlaceholder(FIREBASE_WEB_API_KEY) ||
    isPlaceholder(FIREBASE_EMAIL) ||
    isPlaceholder(FIREBASE_PASSWORD)
  ) {
    Serial.println(
      "Firebase credentials are not configured."
    );

    return false;
  }

  Serial.println("Signing in to Firebase...");

  WiFiClientSecure authClient;

  // TLS encryption is enabled, but certificate verification
  // is disabled here. Use certificate validation for production.
  authClient.setInsecure();

  authClient.setTimeout(20000);

  HTTPClient http;

  String url =
    "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key=" +
    String(FIREBASE_WEB_API_KEY);

  if (!http.begin(authClient, url)) {
    Serial.println("Firebase Auth: HTTPS request could not start.");
    return false;
  }

  http.setConnectTimeout(15000);
  http.setTimeout(20000);

  http.addHeader(
    "Content-Type",
    "application/json"
  );

  JsonDocument requestDoc;

  requestDoc["email"] = FIREBASE_EMAIL;
  requestDoc["password"] = FIREBASE_PASSWORD;
  requestDoc["returnSecureToken"] = true;

  String requestBody;

  serializeJson(requestDoc, requestBody);

  int status = http.POST(requestBody);

  String responseBody = http.getString();

  http.end();

  if (status != 200) {

    Serial.printf(
      "Firebase sign-in failed. HTTP %d\n",
      status
    );

    if (responseBody.length()) {
      Serial.println(responseBody);
    }

    return false;
  }

  JsonDocument responseDoc;

  DeserializationError error =
    deserializeJson(responseDoc, responseBody);

  if (error) {

    Serial.print("Firebase Auth JSON error: ");
    Serial.println(error.c_str());

    return false;
  }

  String token =
    responseDoc["idToken"].as<String>();

  if (token.isEmpty()) {
    Serial.println("Firebase did not return an ID token.");
    return false;
  }

  firebaseIdToken = token;

  firebaseTokenIssuedAt = millis();

  Serial.println("Firebase authentication successful.");

  return true;
}

bool ensureFirebaseToken() {

  bool expired =
    firebaseIdToken.isEmpty() ||
    millis() - firebaseTokenIssuedAt >=
      FIREBASE_TOKEN_REFRESH_MS;

  if (expired) {

    firebaseIdToken = "";

    return firebaseSignIn();
  }

  return true;
}

// ============================================================
// 10. STREAM CAMERA JPEG DIRECTLY TO FIREBASE
// ============================================================

int streamCameraToFirebase(
  uint32_t hourKey,
  const String& capturedAt
) {

  // Authenticate before opening the camera stream.
  if (!ensureFirebaseToken()) {

    Serial.println(
      "Firebase authentication unavailable."
    );

    return -1;
  }

  // Stable ID: the same camera and the same hour always
  // produce the same RTDB path.
  //
  // If power fails after Firebase accepts the upload but
  // before Preferences is updated, retrying overwrites
  // the same path instead of creating a second record.

  String imageId =
    String(CAMERA_ID) + "_" + String(hourKey);

  String timestamp = capturedAt;

  // Open camera response.
  HTTPClient imageHttp;

  WiFiClient imageClient;

  size_t jpegLength = 0;

  if (!openCameraSnapshot(
        imageHttp,
        imageClient,
        jpegLength
      )) {
    return -1;
  }

  WiFiClient* cameraStream =
    imageHttp.getStreamPtr();

  if (!cameraStream) {

    Serial.println("Camera stream pointer is unavailable.");

    imageHttp.end();

    return -1;
  }

  // Only a small working buffer is used.
  uint8_t jpegChunk[STREAM_CHUNK_SIZE];

  size_t firstChunkLength =
    jpegLength > STREAM_CHUNK_SIZE
      ? STREAM_CHUNK_SIZE
      : jpegLength;

  // Read first chunk before starting Firebase request.
  if (!readExact(
        cameraStream,
        jpegChunk,
        firstChunkLength
      )) {

    Serial.println("Could not read first JPEG chunk.");

    imageHttp.end();

    return -1;
  }

  // Check JPEG start marker.
  if (
    firstChunkLength < 4 ||
    jpegChunk[0] != 0xFF ||
    jpegChunk[1] != 0xD8
  ) {

    Serial.println("Camera response is not a valid JPEG.");

    imageHttp.end();

    return -1;
  }

  // If the complete JPEG fits in the first chunk,
  // also validate its end marker.
  if (firstChunkLength == jpegLength) {

    if (
      jpegChunk[firstChunkLength - 2] != 0xFF ||
      jpegChunk[firstChunkLength - 1] != 0xD9
    ) {

      Serial.println("JPEG end marker is invalid.");

      imageHttp.end();

      return -1;
    }
  }

  // Firebase metadata before image_base64.
  String prefix =
    "{\"image_id\":\"" + imageId +
    "\",\"farm_id\":\"" + String(FARM_ID) +
    "\",\"field_id\":\"" + String(FIELD_ID) +
    "\",\"camera_id\":\"" + String(CAMERA_ID) +
    "\",\"captured_at\":\"" + timestamp +
    "\",\"image_base64\":\"";

  // SHA-256 is calculated incrementally while streaming.
  SHA2Builder sha256;

  sha256.begin();

  // Hash the first chunk.
  sha256.add(jpegChunk, firstChunkLength);

  // Base64 size.
  size_t base64Length =
    ((jpegLength + 2) / 3) * 4;

  // SHA-256 is always 64 hexadecimal characters.
  String hashPlaceholder;

  for (int i = 0; i < 64; i++) {
    hashPlaceholder += '0';
  }

  String suffixTemplate =
    "\",\"sha256\":\"" + hashPlaceholder +
    "\",\"file_size_bytes\":" + String(jpegLength) +
    ",\"status\":\"pending\",\"source\":\"esp32\"}";

  size_t bodyLength =
    prefix.length() +
    base64Length +
    suffixTemplate.length();

  String path =
    String(INCOMING_PATH) +
    imageId +
    ".json?auth=" +
    firebaseIdToken;

  // Open Firebase TLS connection.
  WiFiClientSecure firebaseClient;

  firebaseClient.setInsecure();

  firebaseClient.setTimeout(
    FIREBASE_RESPONSE_TIMEOUT_MS
  );

  firebaseClient.setHandshakeTimeout(
    FIREBASE_CONNECT_TIMEOUT_MS / 1000
  );

  String host = String(RTDB_HOST);

  Serial.printf(
    "Connecting to Firebase for image %s...\n",
    imageId.c_str()
  );

  if (!firebaseClient.connect(
        host.c_str(),
        443,
        FIREBASE_CONNECT_TIMEOUT_MS
      )) {

    Serial.println("Firebase TLS connection failed.");

    firebaseClient.stop();

    imageHttp.end();

    return -1;
  }

  // HTTP PUT headers.
  String headers =
    "PUT " + path + " HTTP/1.1\r\n";

  headers +=
    "Host: " + host + "\r\n";

  headers +=
    "User-Agent: ESP32-IMOU-Agri/2.0\r\n";

  headers +=
    "Content-Type: application/json\r\n";

  headers +=
    "Accept: application/json\r\n";

  headers +=
    "Connection: close\r\n";

  headers +=
    "Content-Length: " + String(bodyLength) + "\r\n\r\n";

  bool sent =
    writeAll(firebaseClient, headers) &&
    writeAll(firebaseClient, prefix);

  if (!sent) {

    Serial.println("Could not send Firebase request headers.");

    firebaseClient.stop();

    imageHttp.end();

    return -1;
  }

  // Send the first JPEG chunk as Base64.
  if (!sendBase64Block(
        firebaseClient,
        jpegChunk,
        firstChunkLength
      )) {

    Serial.println("First Base64 chunk upload failed.");

    firebaseClient.stop();

    imageHttp.end();

    return -1;
  }

  size_t remaining =
    jpegLength - firstChunkLength;

  size_t totalSent = firstChunkLength;

  // Stream all remaining chunks.
  while (remaining > 0) {

    size_t amount =
      remaining > STREAM_CHUNK_SIZE
        ? STREAM_CHUNK_SIZE
        : remaining;

    if (!readExact(
          cameraStream,
          jpegChunk,
          amount
        )) {

      Serial.println(
        "Camera stream ended before the JPEG was complete."
      );

      firebaseClient.stop();

      imageHttp.end();

      return -1;
    }

    // Validate JPEG end marker on final chunk.
    if (amount == remaining) {

      if (
        amount < 2 ||
        jpegChunk[amount - 2] != 0xFF ||
        jpegChunk[amount - 1] != 0xD9
      ) {

        Serial.println("JPEG end marker is invalid.");

        firebaseClient.stop();

        imageHttp.end();

        return -1;
      }
    }

    // Update hash without retaining previous chunks.
    sha256.add(jpegChunk, amount);

    // Send this chunk as Base64.
    if (!sendBase64Block(
          firebaseClient,
          jpegChunk,
          amount
        )) {

      Serial.println("Firebase Base64 chunk upload failed.");

      firebaseClient.stop();

      imageHttp.end();

      return -1;
    }

    remaining -= amount;

    totalSent += amount;

    if ((totalSent % (64UL * 1024UL)) < STREAM_CHUNK_SIZE) {

      Serial.printf(
        "JPEG streamed: %u / %u bytes\n",
        (unsigned)totalSent,
        (unsigned)jpegLength
      );
    }

    yield();
  }

  // Camera response has been fully consumed.
  imageHttp.end();

  // Finish SHA-256.
  sha256.calculate();

  String sha256Hex = sha256.toString();

  if (sha256Hex.length() != 64) {

    Serial.println("SHA-256 calculation failed.");

    firebaseClient.stop();

    return -1;
  }

  // Final JSON suffix.
  String suffix =
    "\",\"sha256\":\"" + sha256Hex +
    "\",\"file_size_bytes\":" + String(jpegLength) +
    ",\"status\":\"pending\",\"source\":\"esp32\"}";

  if (suffix.length() != suffixTemplate.length()) {

    Serial.println("Unexpected Firebase JSON length.");

    firebaseClient.stop();

    return -1;
  }

  // Finish JSON request.
  if (!writeAll(firebaseClient, suffix)) {

    Serial.println("Could not send Firebase JSON suffix.");

    firebaseClient.stop();

    return -1;
  }

  Serial.println("Complete JPEG sent. Waiting for Firebase response...");

  // Wait for Firebase response.
  unsigned long started = millis();

  while (
    !firebaseClient.available() &&
    firebaseClient.connected() &&
    millis() - started < FIREBASE_RESPONSE_TIMEOUT_MS
  ) {

    delay(10);

    yield();
  }

  if (!firebaseClient.available()) {

    Serial.println("Firebase response timeout.");

    firebaseClient.stop();

    return -1;
  }

  String statusLine =
    firebaseClient.readStringUntil('\n');

  statusLine.trim();

  int firstSpace = statusLine.indexOf(' ');

  int statusCode =
    firstSpace > 0
      ? statusLine.substring(firstSpace + 1).toInt()
      : -1;

  Serial.print("Firebase response: ");
  Serial.println(statusLine);

  // Consume response headers.
  while (
    firebaseClient.connected() ||
    firebaseClient.available()
  ) {

    String line =
      firebaseClient.readStringUntil('\n');

    if (line == "\r" || line.length() == 0) {
      break;
    }
  }

  // Read a small error response if available.
  String responseBody;

  unsigned long responseStarted = millis();

  while (
    firebaseClient.available() &&
    responseBody.length() < 500 &&
    millis() - responseStarted < 1500UL
  ) {
    responseBody +=
      static_cast<char>(firebaseClient.read());
  }

  firebaseClient.stop();

  if (statusCode == 401 || statusCode == 403) {

    // Force authentication again on the next attempt.
    firebaseIdToken = "";
  }

  if (statusCode != 200) {

    Serial.printf(
      "Firebase upload failed. HTTP %d\n",
      statusCode
    );

    if (responseBody.length()) {
      Serial.println(responseBody);
    }

    return statusCode;
  }

  Serial.printf(
    "Firebase upload successful: %s\n",
    imageId.c_str()
  );

  return 200;
}

// ============================================================
// 11. HOURLY SCHEDULER
// ============================================================

void runCaptureSchedule() {

  time_t now = time(nullptr);

  if (now < 1700000000) {

    clockIsValid = false;

    Serial.println("Clock is invalid. Capture paused.");

    return;
  }

  clockIsValid = true;

  struct tm localTime;

  localtime_r(&now, &localTime);

  // Pakistan UTC+05:00 has no daylight-saving changes.
  // Epoch-hour boundaries align with Karachi hour boundaries.
  uint32_t currentHourKey =
    (uint32_t)(now / 3600);

  // Already uploaded this hour.
  if (currentHourKey == lastSuccessfulHour) {
    return;
  }

  // A new hour has started.
  if (attemptedHour != currentHourKey) {

    attemptedHour = currentHourKey;

    lastCaptureAttemptAt = 0;
  }

  // Retry every 60 seconds after a failure.
  if (
    lastCaptureAttemptAt != 0 &&
    millis() - lastCaptureAttemptAt < RETRY_INTERVAL_MS
  ) {
    return;
  }

  lastCaptureAttemptAt = millis();

  Serial.println();
  Serial.println("----------------------------------------");

  Serial.printf(
    "Scheduled hourly capture: %04d-%02d-%02d %02d:%02d PKT\n",
    localTime.tm_year + 1900,
    localTime.tm_mon + 1,
    localTime.tm_mday,
    localTime.tm_hour,
    localTime.tm_min
  );

  String timestamp = currentIsoTimestamp();

  int result =
    streamCameraToFirebase(
      currentHourKey,
      timestamp
    );

  if (result == 200) {

    // Save only after Firebase confirms success.
    preferences.putUInt(
      "last_hour",
      currentHourKey
    );

    lastSuccessfulHour = currentHourKey;

    lastCaptureAttemptAt = 0;

    Serial.println(
      "Hourly capture completed successfully."
    );

  } else {

    Serial.println(
      "Capture/upload failed. Will retry in 60 seconds."
    );
  }

  Serial.println("----------------------------------------");
}

// ============================================================
// 12. WIFI
// ============================================================

bool connectWiFi() {

  if (WiFi.status() == WL_CONNECTED) {
    return true;
  }

  Serial.println("Connecting to Wi-Fi...");

  WiFi.persistent(false);

  WiFi.mode(WIFI_STA);

  WiFi.setSleep(false);

  WiFi.setAutoReconnect(true);

  WiFi.begin(
    WIFI_SSID,
    WIFI_PASSWORD
  );

  unsigned long started = millis();

  while (
    WiFi.status() != WL_CONNECTED &&
    millis() - started < WIFI_CONNECT_TIMEOUT_MS
  ) {

    delay(500);

    Serial.print(".");

    yield();
  }

  Serial.println();

  if (WiFi.status() != WL_CONNECTED) {

    Serial.println("Wi-Fi connection failed.");

    return false;
  }

  Serial.print("Wi-Fi connected. ESP32 IP: ");

  Serial.println(WiFi.localIP());

  return true;
}

// ============================================================
// 13. SETUP
// ============================================================

void setup() {

  Serial.begin(115200);

  delay(1500);

  Serial.println();

  Serial.println("==============================================");
  Serial.println("IMOU Cruiser SC -> ESP32 -> Firebase");
  Serial.println("Mode: Direct JPEG streaming (no image buffer)");
  Serial.println("Board: ESP32-WROOM-32");
  Serial.println("PSRAM: Not required");
  Serial.println("Schedule: One image every hour, 24/7");
  Serial.println("Timezone: Karachi PKT (UTC+05:00)");
  Serial.println("Retry: Every 60 seconds");

  Serial.println("==============================================");

  Serial.printf(
    "PSRAM detected: %s\n",
    psramFound() ? "YES" : "NO"
  );

  Serial.printf(
    "Streaming chunk size: %u bytes\n",
    (unsigned)STREAM_CHUNK_SIZE
  );

  Serial.printf(
    "Maximum accepted JPEG: %u bytes\n",
    (unsigned)MAX_JPEG_BYTES
  );

  // Use a new namespace to avoid conflicts with old
  // Preferences values stored by the previous sketch.
  preferences.begin(
    "agri_stream",
    false
  );

  lastSuccessfulHour =
    preferences.getUInt("last_hour", 0);

  Serial.printf(
    "Last successful hour key: %lu\n",
    (unsigned long)lastSuccessfulHour
  );

  if (connectWiFi()) {

    lastNtpAttemptAt = millis();

    syncClock();
  }

  Serial.println("Setup completed.");

  Serial.println(
    "Waiting for the next eligible hourly capture."
  );
}

// ============================================================
// 14. MAIN LOOP
// ============================================================

void loop() {

  // Reconnect Wi-Fi whenever it is lost.
  if (!connectWiFi()) {

    delay(3000);

    return;
  }

  // Retry NTP synchronization if clock is invalid.
  if (!clockIsValid) {

    if (
      lastNtpAttemptAt == 0 ||
      millis() - lastNtpAttemptAt >= NTP_SYNC_RETRY_MS
    ) {

      lastNtpAttemptAt = millis();

      syncClock();
    }

    delay(1000);

    return;
  }

  // One hourly capture, with retries if required.
  runCaptureSchedule();

  delay(1000);
}