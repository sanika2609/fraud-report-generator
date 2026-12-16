"""
users.py - demo users, password hashing and login checks.

Passwords are NEVER stored. We store a "hash": a scrambled fingerprint of the
password that cannot be turned back into the password. At login we hash what
was typed and compare fingerprints (werkzeug does this safely for us).
"""

from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

ROLES = {
    "analyst": "Analyst",                  # can generate, edit, reject, approve and file reports
    "compliance_head": "Compliance head",  # can view everything (metrics come in Step 8)
    "admin": "Admin",                      # can view everything
}

# DEMO ONLY. Real users would be created by an administrator, never written in code.
DEMO_USERS = [
    # username,       full name,               role,              password
    ("analyst1",    "Demo Analyst One",       "analyst",         "demo-analyst-1"),
    ("compliance1", "Demo Compliance Head",   "compliance_head", "demo-compliance-1"),
    ("admin1",      "Demo Admin",             "admin",           "demo-admin-1"),
]


def create_demo_users(conn):
    """Insert the demo users (with hashed passwords)."""
    now = datetime.now().isoformat(timespec="seconds")
    for username, full_name, role, password in DEMO_USERS:
        conn.execute(
            "INSERT INTO users (username, full_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            (username, full_name, role, generate_password_hash(password), now))


def check_login(conn, username, password):
    """Return the user (as a dict, without the hash) if username and password are right, else None."""
    row = conn.execute("SELECT user_id, username, full_name, role, password_hash FROM users WHERE username = ?",
                       (username.strip(),)).fetchone()
    if row is None or not check_password_hash(row[4], password):
        return None
    return {"user_id": row[0], "username": row[1], "full_name": row[2], "role": row[3]}
