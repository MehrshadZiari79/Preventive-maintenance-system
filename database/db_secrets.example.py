# database/db_secrets.example.py
"""
Connection settings for the production database - TEMPLATE.

1. Copy this file to  database/db_secrets.py  (same folder).
2. Fill in the real values.
3. Never commit db_secrets.py: it is listed in .gitignore.

PyInstaller bundles db_secrets.py into the program when it is present on the
build PC; release.py and build_release_qt.bat refuse to build without it, so a
release can never ship without database settings.
"""

DB_SERVER = "your-sql-server"  # SQL Server address (name or IP) on the LAN
DB_PORT = "1433"
DB_NAME = "your-database"
DB_USER = "your-app-login"     # application login (read/write on the database)
DB_PASSWORD = "change-me"

# Used ONCE, only when the users table is completely empty, to create the
# «admin» account. Change the admin password in the program afterwards.
INITIAL_ADMIN_PASSWORD = "change-me"

# Optional: master admin account with a FIXED password (cannot be changed,
# deactivated or deleted in the program; restored at every start and login).
# Store only the SHA-256 of the password, never the password itself:
#   python -c "import hashlib;print(hashlib.sha256(b'NEW PASSWORD').hexdigest())"
MASTER_ADMIN_USERNAME = "admin"
MASTER_ADMIN_PASSWORD_SHA256 = ""   # 64 hex characters; empty = feature off
