"""Shared by all features: database, tables, demo login, sample data."""
import json
import math
import random
import re
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Optional
import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import (Boolean, Column, DateTime, Float, ForeignKey, Integer,
                        String, Text, create_engine)
from sqlalchemy.orm import Session, declarative_base, sessionmaker

# Comments (lines starting with #) are ignored by Python. These banners just separate the
# sections of a long file. The same applies to every banner below.
# =============================================================================
# DATABASE (SQLite file "exam_engine.db" is created automatically)
# =============================================================================
# Creates the connection to a SQLite database stored in the file exam_engine.db. SQLite
# needs no separate server. check_same_thread=False is needed because FastAPI may handle a
# request on a different thread, and SQLite would otherwise refuse.
engine = create_engine("sqlite:///exam_engine.db", connect_args={"check_same_thread": False})


# A factory: calling SessionLocal() gives a new "conversation" with the database.
# autocommit=False means nothing is saved permanently until you call commit().
# autoflush=False means pending changes are not sent automatically before every query.
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


# The parent class of all table classes. Base remembers every table so they can all be
# created at once.
Base = declarative_base()


# def get_db(): defines a function that provides one database session per request.
# db = SessionLocal() opens it. yield db hands it to the endpoint and pauses here while the
# endpoint works.
# finally: db.close() runs afterwards even if an error happened. Why: unclosed sessions
# would pile up and lock resources.
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Returns the current time in UTC. "-> datetime" is a hint about the return type. Why a
# function: it can be given as a column default, so it is called each time a row is created.
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# Each class that inherits from Base is one table. __tablename__ is the table's name in the
# database.
# =============================================================================
# TABLES
# =============================================================================
class User(Base):
    __tablename__ = "users"
    # Unique number for each user. primary_key identifies the row; index makes searching
    # faster. The number is assigned automatically if not given.
    id = Column(Integer, primary_key=True, index=True)
    # Name, up to 120 characters. nullable=False means it cannot be empty. (SQLite does not
    # actually enforce the length.)
    full_name = Column(String(120), nullable=False)
    # unique=True stops two users having the same email.
    email = Column(String(160), unique=True, nullable=False)
    # Decides permissions: only faculty may add questions and build exams.
    role = Column(String(24), nullable=False)  # faculty / student


# Table of all questions (the question bank) and each question's unique number.
class QuestionBankItem(Base):  # feature 21
    __tablename__ = "question_bank"
    id = Column(Integer, primary_key=True, index=True)
    # Which user wrote it. ForeignKey links to users.id.
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # e.g. CSE470. Indexed because we filter by it often.
    course_code = Column(String(32), index=True, nullable=False)
    # The "tags" required by feature #21: topic, learning outcome and difficulty.
    topic = Column(String(120), nullable=False)
    learning_outcome = Column(String(64), nullable=False)  # e.g., LO1, LO2
    difficulty = Column(String(16), nullable=False)        # easy, medium, hard
    # Decides how the answer is graded: exact match, partial credit, or text scoring.
    question_type = Column(String(24), nullable=False)     # mcq, multi_select, short_answer, essay, code
    # The question text. Text allows long content.
    prompt = Column(Text, nullable=False)
    # Choices, answer key and rubric keywords. A database cell cannot directly hold a Python
    # list here, so they are saved as JSON text. Defaults are an empty list "[]" or "null".
    options_json = Column(Text, default="[]", nullable=False)
    correct_answer_json = Column(Text, default="null", nullable=False)
    rubric_keywords_json = Column(Text, default="[]", nullable=False)
    # Marks the question is worth (decimals allowed), and when it was created.
    # default=utcnow has no brackets: the function itself is passed and called at insert
    # time.
    max_points = Column(Float, default=10.0, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# Table of built exams: its number, the faculty member who built it, its title and course.
class Exam(Base):  # feature 22
    __tablename__ = "exams"
    id = Column(Integer, primary_key=True, index=True)
    creator_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String(180), nullable=False)
    course_code = Column(String(32), index=True, nullable=False)
    # Time limit. Used by the countdown.
    duration_minutes = Column(Integer, default=45, nullable=False)
    # The rules used to build the exam, and the numbers of the chosen questions. Saving the
    # IDs fixes the question set, so all students get the same questions.
    rules_json = Column(Text, default="{}", nullable=False)
    question_ids_json = Column(Text, default="[]", nullable=False)
    # True/False switches for randomising order, a published flag (stored and listed, but
    # never checked when a student starts), and creation time.
    shuffle_questions = Column(Boolean, default=True, nullable=False)
    shuffle_options = Column(Boolean, default=True, nullable=False)
    is_published = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)


# One row = one student's attempt at one exam. It links to the exam and the student.
class ExamSession(Base):  # features 23-26
    __tablename__ = "exam_sessions"
    id = Column(Integer, primary_key=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # This student's personal question order. Stored so it stays the same after
    # reconnecting.
    question_order_json = Column(Text, default="[]", nullable=False)
    # Saved answers (question id -> answer) and the per-question marking result.
    answers_json = Column(Text, default="{}", nullable=False)
    grading_breakdown_json = Column(Text, default="{}", nullable=False)
    # Start time (for the timer), last auto-save time, and submission time. submitted_at may
    # be empty because the student has not submitted yet.
    started_at = Column(DateTime, default=utcnow, nullable=False)
    last_saved_at = Column(DateTime, default=utcnow, nullable=False)
    submitted_at = Column(DateTime, nullable=True)
    # How many times the student resumed (#24), and whether the attempt is still open.
    reconnect_count = Column(Integer, default=0, nullable=False)
    status = Column(String(24), default="in_progress", nullable=False)  # in_progress, graded
    # Marks from MCQ/multi-select, marks from written answers, a manual bonus or penalty (no
    # endpoint sets it yet), the total, and the maximum possible.
    objective_score = Column(Float, default=0.0, nullable=False)
    subjective_score = Column(Float, default=0.0, nullable=False)
    instructor_override_delta = Column(Float, default=0.0, nullable=False)
    final_score = Column(Float, default=0.0, nullable=False)
    max_score = Column(Float, default=0.0, nullable=False)


# Finds who is calling. FastAPI reads the header X-User-Id (underscores become hyphens) and
# converts it to int; if missing it is 2. Depends(get_db) supplies the database session.
# =============================================================================
# DEMO LOGIN + SAMPLE DATA
# =============================================================================
def get_current_user(x_user_id: int = Header(default=2), db: Session = Depends(get_db)) -> User:
    # Looks up the user by primary key.
    user = db.get(User, x_user_id)
    # If no such user, stop with 401 (unauthorised); otherwise return the user. This is NOT
    # real security: anyone can send 1 and become faculty.
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user id (use 1=faculty, 2/3=students)")
    return user


# A second guard built on the first. It gets the user, returns 403 (forbidden) if not
# faculty, else passes the user on. Why: write the permission check once and reuse it.
def require_faculty(user: User = Depends(get_current_user)) -> User:
    if user.role != "faculty":
        raise HTTPException(status_code=403, detail="Faculty only (send header X-User-Id: 1)")
    return user


# Fills the database with demo data. If any user already exists it stops, so restarting does
# not duplicate data. "-> None" means it returns nothing.
def seed_database(db: Session) -> None:
    if db.query(User).count():
        return
    # add_all queues one faculty and two students. flush sends them to the database now
    # (without committing), so questions can safely refer to creator_id=1.
    db.add_all([
        User(id=1, full_name="Dr. Faculty", email="faculty@university.edu", role="faculty"),
        User(id=2, full_name="Student One", email="student1@university.edu", role="student"),
        User(id=3, full_name="Student Two", email="student2@university.edu", role="student"),
    ])
    db.flush()

    # A small inner helper that builds one question object. It fills in the common values
    # (creator 1, course CSE470) and converts lists to JSON text. Why: avoids repeating the
    # same long code five times.
    def q(topic, lo, diff, qtype, prompt, options, answer, keywords, pts):
        return QuestionBankItem(
            creator_id=1, course_code="CSE470", topic=topic, learning_outcome=lo,
            difficulty=diff, question_type=qtype, prompt=prompt,
            options_json=json.dumps(options), correct_answer_json=json.dumps(answer),
            rubric_keywords_json=json.dumps(keywords), max_points=pts)

    # Two easy MCQs worth 5 marks. Order of values: topic, outcome, difficulty, type,
    # question, options, correct answer, keywords (none), points.
    db.add_all([
        q("Agile", "LO1", "easy", "mcq", "Which Scrum event happens at the end of a sprint?",
          ["Sprint Review", "Daily Scrum", "Backlog", "Standup"], "Sprint Review", [], 5),
        q("UML", "LO1", "easy", "mcq", "Which UML diagram shows object interactions over time?",
          ["Sequence diagram", "Class diagram", "ER diagram", "Gantt chart"], "Sequence diagram", [], 5),
        # A multi-select question worth 10 with three correct options; used to show partial
        # credit.
        q("Testing", "LO2", "medium", "multi_select", "Select all kinds of black-box testing.",
          ["Boundary value", "Equivalence partition", "Statement coverage", "Decision table"],
          ["Boundary value", "Equivalence partition", "Decision table"], [], 10),
        # A short-answer and an essay question. They have no options; they have a model
        # answer and rubric keywords for feature #26. commit() saves everything permanently.
        q("Design", "LO2", "medium", "short_answer", "What is the purpose of the Singleton pattern?",
          [], "Ensure a class has only one instance with a global access point",
          ["one instance", "global", "access"], 10),
        q("Process", "LO3", "hard", "essay", "Explain why version control matters in team projects.",
          [], "Version control tracks changes lets teams collaborate merge branches and revert mistakes",
          ["track", "collaborate", "branch", "merge", "revert"], 15),
    ])
    db.commit()


# Every run starts with clean sample data, so each video begins the same way.
def run(*routers):
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_database(db)
    # A ready-made exam (id 1) so features 23-26 work without running #22 first.
    db.add(Exam(id=1, creator_id=1, title="Demo Exam", course_code="CSE470",
                duration_minutes=30, question_ids_json="[1, 2, 3, 4, 5]"))
    db.commit()
    db.close()
    app = FastAPI(title="CampusSphere Feature Demo")
    for r in routers:
        app.include_router(r)
    uvicorn.run(app, host="127.0.0.1", port=8000)
