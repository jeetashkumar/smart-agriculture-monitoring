import firebase_admin
from firebase_admin import credentials, db
from app.config import FIREBASE_CREDENTIALS, FIREBASE_DATABASE_URL


def init_firebase():
    if not firebase_admin._apps:
        cred = credentials.Certificate(FIREBASE_CREDENTIALS)
        firebase_admin.initialize_app(cred, {
            "databaseURL": FIREBASE_DATABASE_URL
        })


def get_incoming_ref():
    init_firebase()
    return db.reference("/agriculture/incoming")


def update_incoming(image_id: str, values: dict):
    init_firebase()
    db.reference(f"/agriculture/incoming/{image_id}").update(values)


def get_processed_ref():
    init_firebase()
    return db.reference("/agriculture/processed")
