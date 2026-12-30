from alembic import context

from backend.db import engine

store = engine()
with store.begin() as c:
    context.configure(connection=c)
    context.run_migrations()
store.dispose()
