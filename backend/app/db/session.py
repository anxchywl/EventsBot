from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings

settings = get_settings()

# creates the async database engine
engine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,
    # kept open, extra connections would be reopened for every burst
    pool_size=15,
    max_overflow=0,
    # below the 10 s the app waits, so no work is done for a request it gave up
    pool_timeout=8,
    # a stuck query must not hold its connection for ever
    connect_args={"server_settings": {"statement_timeout": "30000"}},
)

# builds sessions used by handlers and services
async_session_maker = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


# yields one async database session
async def get_session() -> AsyncIterator[AsyncSession]:
    async with async_session_maker() as session:
        yield session
