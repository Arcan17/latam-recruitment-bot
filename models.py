import json
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.types import TypeDecorator
from database import Base


class JSONEncodedList(TypeDecorator):
    """Stores a Python list as a JSON string in a TEXT column."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return "[]"
        return json.dumps(value, ensure_ascii=False)

    def process_result_value(self, value, dialect):
        if not value:
            return []
        return json.loads(value)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    email = Column(String(200), unique=True, nullable=False, index=True)
    skills = Column(JSONEncodedList(1000), default="[]")
    experience_years = Column(Integer, default=0)
    location = Column(String(200), nullable=True)
    languages = Column(JSONEncodedList(500), default="[]")
    created_at = Column(DateTime, default=datetime.utcnow)

    applications = relationship("Application", back_populates="user")


class Job(Base):
    __tablename__ = "jobs"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(300), nullable=False)
    company = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    platform = Column(String(50), nullable=False)  # "computrabajo" | "occ"
    location = Column(String(200), nullable=True)
    salary = Column(String(200), nullable=True)
    url = Column(String(1000), unique=True, nullable=False)
    posted = Column(String(100), nullable=True)   # relative date from source e.g. "Hace 3 horas"
    scraped_at = Column(DateTime, default=datetime.utcnow)

    applications = relationship("Application", back_populates="job")


class Application(Base):
    __tablename__ = "applications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False)
    pitch = Column(Text, nullable=False)
    status = Column(String(50), default="pending")  # pending | sent | viewed | rejected
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="applications")
    job = relationship("Job", back_populates="applications")
