"""Alembic environment. The connection is passed in by honkura.db.run_migrations,
or built from HONKURA_ settings when alembic is run by hand."""

from alembic import context

from honkura.models import Base

target_metadata = Base.metadata


def run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,  # SQLite can't ALTER most things; batch mode rebuilds tables
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    from honkura.config import get_settings
    from honkura.db import make_engine

    settings = get_settings()
    settings.db_dir.mkdir(parents=True, exist_ok=True)
    with make_engine(settings).connect() as conn:
        run(conn)
        conn.commit()
