import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from nexus.config import get_settings
from nexus.models import Base


def run(conn):
    context.configure(connection=conn, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main():
    engine = create_async_engine(get_settings().database_url)
    async with engine.connect() as conn:
        await conn.run_sync(run)
        await conn.commit()
    await engine.dispose()


asyncio.run(main())
