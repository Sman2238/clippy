from alembic import context

from database.models import Base
from database.session import get_engine

with get_engine().connect() as conn:
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
