"""Command line: `honkura serve` and `honkura reset-password NAME`."""

import argparse
import getpass
import logging
import sys

from sqlalchemy import select


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="honkura", description="Honkura reading server")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("serve", help="run the server (the default)")
    reset = sub.add_parser("reset-password", help="set a new password for an account (for a lost admin password)")
    reset.add_argument("username")
    args = parser.parse_args(argv)

    from .config import get_settings
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)  # hide routine migration chatter

    if args.cmd == "reset-password":
        return _reset_password(settings, args.username)

    import uvicorn
    from .main import create_app
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, proxy_headers=True)
    return 0


def _reset_password(settings, username: str) -> int:
    from . import security
    from .db import Database, run_migrations
    from .models import User
    from .storage import ensure_layout

    ensure_layout(settings)
    db = Database(settings)
    run_migrations(db.engine)
    with db.SessionLocal() as s:
        user = s.scalar(select(User).where(User.username == username.lower()))
        if user is None:
            print(f"No account called {username!r}.", file=sys.stderr)
            return 1
        pw = getpass.getpass("New password (8+ characters): ")
        if len(pw) < 8 or pw != getpass.getpass("Again: "):
            print("Passwords too short or did not match.", file=sys.stderr)
            return 1
        user.password_hash = security.hash_password(pw)
        user.disabled = False
        security.delete_user_sessions(s, user.id)
        s.commit()
    print(f"Password changed for {username}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
