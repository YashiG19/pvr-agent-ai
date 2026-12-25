import json
import os
import sys
import tempfile

import mysql.connector

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

OUTPUT_FOLDER = "data"

ALLOWED_TABLES = (
    "movies",
    "theatres",
    "screens",
    "shows",
    "seats",
    "food",
    "offers",
    "bookings",
    "booking_seats",
    "payments",
)


def _atomic_write_json(file_path, payload):
    abs_path = os.path.abspath(file_path)
    dir_name = os.path.dirname(abs_path)
    os.makedirs(dir_name, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            json.dump(payload, tmp_file, indent=4, default=str, ensure_ascii=False)
            tmp_file.flush()
            os.fsync(tmp_file.fileno())
        os.replace(tmp_path, abs_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def main():
    db_host = os.getenv("DB_HOST", "localhost")
    db_user = os.getenv("DB_USER", "root")
    db_password = os.getenv("DB_PASSWORD")
    db_name = os.getenv("DB_NAME", "pvr")

    if not db_password:
        print(
            "Error: DB_PASSWORD environment variable is not set. "
            "Set it in your environment or .env file (see .env.example)."
        )
        sys.exit(1)

    os.makedirs(OUTPUT_FOLDER, exist_ok=True)

    conn = None
    cursor = None
    try:
        conn = mysql.connector.connect(
            host=db_host,
            user=db_user,
            password=db_password,
            database=db_name,
        )
        cursor = conn.cursor(dictionary=True)
        print("Connected to MySQL Successfully!\n")

        allowed_set = set(ALLOWED_TABLES)
        for table in ALLOWED_TABLES:
            if table not in allowed_set:
                raise ValueError(f"Disallowed table name: {table}")

            try:
                cursor.execute(f"SELECT * FROM `{table}`")
                rows = cursor.fetchall()

                target_path = os.path.join(OUTPUT_FOLDER, f"{table}.json")
                _atomic_write_json(target_path, {table: rows})
                print(f"{table}.json exported successfully.")
            except mysql.connector.Error as err:
                print(f"Error exporting '{table}': {err}")

        print("\nAll tables processed.")

    except mysql.connector.Error as err:
        print("Connection Error:", err)
        sys.exit(1)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()


if __name__ == "__main__":
    main()