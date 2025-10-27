"""
SQLAlchemy ORM models mirroring the schema defined in scripts/seed_data.sql.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import Date, ForeignKey, Integer, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base class for all ORM models."""


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    grade_level: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("7")
    )
    enrollment_date: Mapped[date] = mapped_column(Date, nullable=False)

    answers: Mapped[list["Answer"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    grade_level: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("7")
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str] = mapped_column(String(100), nullable=False)

    criteria: Mapped[list["Criterion"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan"
    )
    practices: Mapped[list["Practice"]] = relationship(
        back_populates="subject", cascade="all, delete-orphan"
    )
    answers: Mapped[list["Answer"]] = relationship(back_populates="subject")


class Criterion(Base):
    __tablename__ = "criteria"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    criterion_code: Mapped[str] = mapped_column(String(1), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    max_level: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("8")
    )
    date_created: Mapped[date] = mapped_column(
        Date, nullable=False, server_default=text("CURRENT_DATE")
    )

    subject: Mapped["Subject"] = relationship(back_populates="criteria")
    practices: Mapped[list["Practice"]] = relationship(
        back_populates="criterion", cascade="all, delete-orphan"
    )
    answers: Mapped[list["Answer"]] = relationship(back_populates="criterion")


class Practice(Base):
    __tablename__ = "practices"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    criterion_id: Mapped[int] = mapped_column(ForeignKey("criteria.id"), nullable=False)
    practice_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    generation_group: Mapped[str | None] = mapped_column(String(64))
    generation_label: Mapped[str | None] = mapped_column(Text)

    subject: Mapped["Subject"] = relationship(back_populates="practices")
    criterion: Mapped["Criterion"] = relationship(back_populates="practices")
    answers: Mapped[list["Answer"]] = relationship(back_populates="practice")


class Answer(Base):
    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), nullable=False)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    criterion_id: Mapped[int] = mapped_column(ForeignKey("criteria.id"), nullable=False)
    practice_id: Mapped[int] = mapped_column(ForeignKey("practices.id"), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    date_recorded: Mapped[date] = mapped_column(Date, nullable=False)

    student: Mapped["Student"] = relationship(back_populates="answers")
    subject: Mapped["Subject"] = relationship(back_populates="answers")
    criterion: Mapped["Criterion"] = relationship(back_populates="answers")
    practice: Mapped["Practice"] = relationship(back_populates="answers")
