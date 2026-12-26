"""Create the initial OWNER account safely using environment variables.

Local CLI usage (PowerShell):
  $env:OWNER_EMAIL="owner@example.com"
  $env:OWNER_PASSWORD="YourStrongOwnerPassword1!"
  python -m app.init_owner

Render Free startup usage (no Shell access):
  Temporarily set:
    INIT_OWNER_ON_STARTUP=true
    OWNER_EMAIL="owner@example.com"
    OWNER_PASSWORD="YourStrongOwnerPassword1!"
    (optional) OWNER_NAME="Twiggy Owner"
    (optional) OWNER_CITY="Bengaluru"
  After verifying login at /login -> /admin, remove OWNER_PASSWORD and set
  INIT_OWNER_ON_STARTUP=false.

Security guarantees:
- Never hardcodes credentials.
- Hashes password securely using bcrypt.
- Never overwrites existing customer, staff, or admin accounts.
- Never creates a second OWNER account under any email.
- Never logs passwords, password hashes, or database URLs.
- Never exposed as a public HTTP endpoint.
"""

from __future__ import annotations

import logging
import os
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.database import SessionLocal, init_db
from app.models.user import User
from app.security import hash_password

logger = logging.getLogger(__name__)

_TRUTHY_VALUES = frozenset({"1", "true", "yes", "on"})


class OwnerBootstrapError(RuntimeError):
    """Raised when initial OWNER creation cannot proceed safely."""


def _is_truthy(raw: str) -> bool:
    return raw.strip().lower() in _TRUTHY_VALUES


def _validate_owner_credentials(email: str, password: str) -> tuple[str, str]:
    cleaned_email = email.strip().lower()
    if not cleaned_email:
        raise OwnerBootstrapError("Error: OWNER_EMAIL environment variable is required.")
    if "@" not in cleaned_email or "." not in cleaned_email.split("@", 1)[1]:
        raise OwnerBootstrapError("Error: OWNER_EMAIL must be a valid email address.")
    if len(password) < 10:
        raise OwnerBootstrapError("Error: OWNER_PASSWORD (min 10 characters) is required.")
    if len(password.encode("utf-8")) > 72:
        raise OwnerBootstrapError("Error: OWNER_PASSWORD must not exceed 72 UTF-8 bytes.")
    return cleaned_email, password


def create_initial_owner(
    db: Session,
    *,
    email: str,
    password: str,
    full_name: str = "Twiggy Owner",
    city: str = "Bengaluru",
) -> tuple[str, str]:
    """Create the single platform OWNER account atomically if none exists.

    Returns (status, message) where status is 'created' or 'already_exists'.
    Raises OwnerBootstrapError on invalid input or conflicting accounts.
    """
    cleaned_email, valid_password = _validate_owner_credentials(email, password)
    cleaned_name = full_name.strip() or "Twiggy Owner"
    cleaned_city = city.strip() or "Bengaluru"

    existing_owner = db.scalar(select(User).where(User.role == "owner"))
    if existing_owner is not None:
        if existing_owner.email == cleaned_email:
            return (
                "already_exists",
                f"Owner account '{cleaned_email}' already exists. No changes were made.",
            )
        raise OwnerBootstrapError(
            f"Refusing to create a second OWNER account: an OWNER account "
            f"('{existing_owner.email}') already exists in this database."
        )

    existing = db.scalar(select(User).where(User.email == cleaned_email))
    if existing is not None:
        raise OwnerBootstrapError(
            f"Refusing to overwrite existing '{existing.role}' account '{cleaned_email}'. "
            "Use a dedicated email for the OWNER account."
        )

    owner = User(
        email=cleaned_email,
        password_hash=hash_password(valid_password),
        full_name=cleaned_name,
        city=cleaned_city,
        diet="veg",
        allergens=[],
        role="owner",
        is_eval_user=False,
    )
    db.add(owner)
    db.commit()
    return ("created", f"Created OWNER account '{cleaned_email}' with role='owner'.")


def bootstrap_owner_on_startup(session_factory: sessionmaker[Session] | None = None) -> str:
    """Opt-in one-time OWNER bootstrap for environments without Shell access (e.g., Render Free).

    Runs ONLY when INIT_OWNER_ON_STARTUP is truthy ('true', '1', 'yes', 'on').
    If an OWNER account already exists, safely skips without requiring OWNER_PASSWORD
    so subsequent restarts never fail if secrets were already cleaned up.
    """
    if not _is_truthy(os.environ.get("INIT_OWNER_ON_STARTUP", "")):
        return "disabled"

    factory = session_factory or SessionLocal
    with factory() as db:
        existing_owner = db.scalar(select(User).where(User.role == "owner"))
        if existing_owner is not None:
            logger.info(
                "INIT_OWNER_ON_STARTUP is enabled, but an OWNER account already exists; skipping."
            )
            return "already_exists"

        email = os.environ.get("OWNER_EMAIL", "")
        password = os.environ.get("OWNER_PASSWORD", "")
        full_name = os.environ.get("OWNER_NAME", "Twiggy Owner")
        city = os.environ.get("OWNER_CITY", "Bengaluru")
        status, message = create_initial_owner(
            db,
            email=email,
            password=password,
            full_name=full_name,
            city=city,
        )
        logger.info("%s", message)
        return status


def main() -> None:
    email = os.environ.get("OWNER_EMAIL", "")
    password = os.environ.get("OWNER_PASSWORD", "")
    full_name = os.environ.get("OWNER_NAME", "Twiggy Owner")
    city = os.environ.get("OWNER_CITY", "Bengaluru")

    try:
        cleaned_email, valid_password = _validate_owner_credentials(email, password)
    except OwnerBootstrapError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    init_db()
    with SessionLocal() as db:
        try:
            status, message = create_initial_owner(
                db,
                email=cleaned_email,
                password=valid_password,
                full_name=full_name,
                city=city,
            )
        except OwnerBootstrapError as exc:
            print(str(exc), file=sys.stderr)
            sys.exit(1)

    if status == "already_exists":
        print(message, file=sys.stderr)
        sys.exit(0)
    print(message)


if __name__ == "__main__":
    main()
