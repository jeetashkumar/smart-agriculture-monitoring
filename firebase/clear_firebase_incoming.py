import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.firebase_service import init_firebase, get_incoming_ref


from app.firebase_service import init_firebase
from app.firebase_service import delete_all_incoming_records


def main():
    print("Initializing Firebase...")
    init_firebase()

    confirmation = input(
        "Delete ALL records under /agriculture/incoming? (yes/no): "
    )

    if confirmation.lower() != "yes":
        print("Deletion cancelled.")
        return

    delete_all_incoming_records()

    print("Firebase incoming cleanup completed.")


if __name__ == "__main__":
    main()