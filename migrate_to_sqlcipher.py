"""One-time migration: decrypt old Fernet brain.db.enc -> SQLCipher brain.db.

Reuses the same BRAIN_DB_KEY (Fernet key = base64 of 32 bytes) as the SQLCipher
raw key. Keeps the old file as brain.db.enc.bak until you are confident.

Prerequisites:
    pip install sqlcipher3-binary cryptography

Run:
    BRAIN_DB_KEY=<your-key> python migrate_to_sqlcipher.py
"""

import base64
import os
import sys
import tempfile
from pathlib import Path
from cryptography.fernet import Fernet
import sqlcipher3

ROOT = Path(__file__).parent.resolve()
OLD_ENC = ROOT / "brain.db.enc"
BACKUP = ROOT / "brain.db.enc.bak"

if not OLD_ENC.exists():
    sys.exit("brain.db.enc not found - nothing to migrate.")
if BACKUP.exists():
    sys.exit("brain.db.enc.bak already exists - migration may have run already. Move it aside first.")

key_b64 = os.environ.get("BRAIN_DB_KEY")
if not key_b64:
    sys.exit("BRAIN_DB_KEY environment variable is required.")

key_hex = base64.urlsafe_b64decode(key_b64).hex()

tmp_plain = None
tmp_sqlcipher = None
try:
    # Step 1: decrypt old Fernet file to a temp plaintext SQLite
    tmp_plain = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_plain.write(Fernet(key_b64.encode()).decrypt(OLD_ENC.read_bytes()))
    tmp_plain.close()

    # Step 2: create new SQLCipher database at a temp path, then export
    tmp_sqlcipher = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_sqlcipher.close()

    conn = sqlcipher3.connect(tmp_plain.name)
    conn.execute(
        f"ATTACH DATABASE '{tmp_sqlcipher.name}' AS encrypted KEY \"x'{key_hex}\""
    )
    conn.execute("SELECT sqlcipher_export('encrypted')")
    conn.execute("DETACH DATABASE encrypted")
    conn.close()

    # Step 3: verify the new database opens with the key
    check = sqlcipher3.connect(tmp_sqlcipher.name)
    check.execute(f'PRAGMA key = "x\'{key_hex}"')
    n = check.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    check.close()
    assert n > 0, "Migration verification failed!"

    # Step 4: cleanup plaintext temp first (never leave plaintext on disk)
    os.unlink(tmp_plain.name)
    tmp_plain = None

    # Step 5: replace old Fernet file with new SQLCipher file (atomic)
    # Keep the old Fernet file as .bak backup
    OLD_ENC.rename(BACKUP)
    os.replace(tmp_sqlcipher.name, OLD_ENC)
    tmp_sqlcipher = None

    print(f"Done: {n} schema objects migrated. Old file kept as brain.db.enc.bak")
finally:
    # Guarantee cleanup of any leftover temp files, even on failure
    if tmp_plain is not None:
        try:
            os.unlink(tmp_plain.name)
        except OSError:
            pass
    if tmp_sqlcipher is not None:
        try:
            os.unlink(tmp_sqlcipher.name)
        except OSError:
            pass
