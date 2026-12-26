from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

import config

# Development → SQLite file. Production → PostgreSQL (config refuses SQLite there).
DATABASE_URL = config.DATABASE_URL

if config.IS_SQLITE:
    # check_same_thread=False: FastAPI uses a session from more than one thread.
    # timeout: wait for a locked database instead of failing at once.
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 15})
else:
    engine = create_engine(
        DATABASE_URL,
        pool_size=config.DB_POOL_SIZE,
        max_overflow=config.DB_MAX_OVERFLOW,
        pool_timeout=10,        # seconds to wait for a free connection before erroring
        pool_recycle=1800,      # replace connections every 30 min (managed Postgres drops idle ones)
        pool_pre_ping=True,     # test each connection before use, so a dropped one is replaced, not an error
        connect_args={"connect_timeout": 10, "application_name": "langcall-api"},
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
