"""
Database connection setup — SQL Server, matching schema-pyramid-backstage.sql
(database name: PyramidBackstage).

Connection string format (ODBC Driver 18 example):
  mssql+pyodbc://<user>:<password>@<host>:1433/PyramidBackstage?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes

If you later restore NuGet access and run `dotnet ef migrations add InitialCreate`
against PyramidContext, this URL still works unchanged — only the table/column
shapes in models.py would need to match whatever the EF migration produces.
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "mssql+pyodbc://sa:YourPassword@localhost:1433/PyramidBackstage"
    "?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes"
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency that yields a DB session and closes it after the request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
