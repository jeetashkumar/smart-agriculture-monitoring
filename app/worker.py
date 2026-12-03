
import time
import logging

from app.config import POLL_SECONDS
from app.database import init_db
from app.firebase_service import (
    get_incoming_ref,
    update_incoming,
    init_firebase
)
from app.pipeline import process_storage_record


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


def run_worker():
    init_db()
    init_firebase()

    logging.info("Agriculture Base64 image worker started")

    while True:
        try:
            records = get_incoming_ref().get() or {}

            if isinstance(records, dict):
                for image_id, record in records.items():
                    if not isinstance(record, dict):
                        continue

                    if record.get("status", "pending") != "pending":
                        continue

                    try:
                        update_incoming(image_id, {
                            "status": "processing"
                        })

                        process_storage_record(image_id, record)

                        logging.info("Processed image %s", image_id)

                    except Exception as exc:
                        logging.exception("Failed image %s", image_id)

                        update_incoming(image_id, {
                            "status": "error",
                            "error": str(exc)
                        })

        except Exception:
            logging.exception("Worker polling failed")

        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    run_worker()
