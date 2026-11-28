"""Provision an account without exposing a public registration endpoint.

Run: python -m backend.security.manage_user --email owner@example.com [--member]
Passwords are read from a hidden prompt; resetting a password revokes all sessions.
"""
import argparse
import getpass

from sqlalchemy import delete

from backend.db.session import SessionLocal
from backend.models.auth_session import AuthSession
from backend.models.user import User
from backend.security.auth import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--member", action="store_true", help="Create an ordinary account instead of an administrator")
    args = parser.parse_args()
    from backend.db.migrate import run_migrations
    run_migrations()
    email = args.email.strip().lower()
    if "@" not in email or len(email) > 255:
        parser.error("A valid email address is required")
    password = getpass.getpass("New password (at least 12 characters): ")
    if password != getpass.getpass("Repeat password: "):
        parser.error("Passwords do not match")
    encoded = hash_password(password)
    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email).one_or_none()
        if user is None:
            user = User(email=email, password=encoded, plan="free" if args.member else "admin")
            db.add(user)
        else:
            user.password = encoded
            user.plan = "free" if args.member else "admin"
            db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        db.commit()
    print("Account provisioned. Sign in from the dashboard.")


if __name__ == "__main__":
    main()
