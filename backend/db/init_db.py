from __future__ import annotations

from backend.db.migrate import run_migrations


def init_db() -> None:
    """Create a fresh schema and apply additive upgrades to existing databases."""
    run_migrations()


if __name__ == "__main__":
    init_db()
