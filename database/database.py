"""
Database configuration.

This module initializes the SQLAlchemy engine, session factory,
and declarative base for the application.
"""

from collections.abc import Generator

# pyrefly: ignore [missing-import]
from sqlalchemy import create_engine, event
# pyrefly: ignore [missing-import]
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """
    Base class for all SQLAlchemy ORM models.
    """
    pass


# ==========================
# Database Engine
# ==========================

# Normalize postgres:// and postgresql:// to use psycopg2 (installed via psycopg2-binary)
db_url = settings.DATABASE_URL
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql+psycopg2://", 1)
elif db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg2://", 1)

connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}

engine = create_engine(
    db_url,
    echo=settings.DEBUG,          # Print SQL queries in debug mode
    pool_pre_ping=True,           # Checks connections before using them
    connect_args=connect_args,
)


# ==========================
# Session Factory
# ==========================

if db_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


# ==========================
# Database Dependency
# ==========================

def get_db() -> Generator[Session, None, None]:
    """
    Yields a database session.

    Used as a FastAPI dependency.

    Example:
        db: Session = Depends(get_db)
    """
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


# ==========================
# Utility
# ==========================

def create_tables() -> None:
    """
    Create all database tables.
    """
    from database import models  # noqa: F401

    Base.metadata.create_all(bind=engine)