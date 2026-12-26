from alembic import context
from app.models.organizer import Base
from app.models.topic_review import TopicReview  # noqa: F401 - register the optional review table

# The application owns the SQLite connection and its instance directory.
connection = context.config.attributes["connection"]
context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
with context.begin_transaction():
    context.run_migrations()
