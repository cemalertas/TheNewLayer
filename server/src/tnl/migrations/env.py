"""Alembic environment. Migrations only run through ``tnl.db.migrate.upgrade``, which passes
the connection of the application's ``Database``: there is no engine here and no ``alembic.ini``.
"""

from __future__ import annotations

from alembic import context

from tnl.db.migrate import include_object
from tnl.db.models import Base

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("run migrations with `tnl db upgrade`, not with the alembic command")

context.configure(
    connection=connection,
    target_metadata=Base.metadata,
    include_object=include_object,
    compare_type=True,
    render_as_batch=True,  # SQLite cannot alter most things in place
)
with context.begin_transaction():
    context.run_migrations()
