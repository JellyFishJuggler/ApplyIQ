from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATA_DIR

SQLALCHEMY_DATABASE_URL = f"sqlite:///{DATA_DIR / 'app.db'}"

engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread":False})
sessionMaker = sessionmaker(autocommit=False,autoflush=False,bind=engine)
Base = declarative_base()
