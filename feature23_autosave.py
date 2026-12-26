"""#23 Timed assessment with auto-save"""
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
from common import *

router = APIRouter(prefix="/api/exams", tags=["#23"])


# The auto-save body: a dictionary of question id (as text) to answer.
# =============================================================================
# FEATURE #23 - Timed Online Assessment Engine with Auto-Save
#   PUT /api/exams/sessions/{session_id}/autosave
#   Countdown = exam duration - seconds since the session started.
#   New answers are MERGED into answers_json so nothing is lost.
# =============================================================================
# HOW IT WORKS
#   - Start creates a session with a personal question order and records the start time.
#   - Time left = duration minus time passed since the start.
#   - Auto-save merges new answers into the saved ones. The front end has to call it
#     regularly.
# SAMPLE REQUEST: PUT /api/exams/sessions/1/autosave
# SAMPLE OUTPUT (shortened):
#   {"session_id": 1, "saved_count": 5,
#    "last_saved_at": "2026-12-25T18:12:42"}
class AutoSaveRequest(BaseModel):
    answers: dict[str, Any]


# Makes a new attempt. It reads the exam's question ids and shuffles them for this student.
def create_session(db: Session, exam: Exam, user: User) -> ExamSession:
    q_ids = list(json.loads(exam.question_ids_json or "[]"))
    if exam.shuffle_questions:
        random.shuffle(q_ids)
    # Creates the row with that order and no answers. flush() writes it so the database
    # assigns session.id and default values (needed immediately). The caller commits later.
    # Note: "session" here means an exam attempt, not a database session (that is db).
    session = ExamSession(exam_id=exam.id, student_id=user.id,
                          question_order_json=json.dumps(q_ids),
                          answers_json="{}", status="in_progress")
    db.add(session)
    db.flush()
    return session


# SQLite drops the time-zone label, so this puts UTC back. Python cannot subtract a time
# without a zone from one with a zone.
def remaining_seconds(exam: Exam, session: ExamSession) -> int:
    started = session.started_at.replace(tzinfo=utcnow().tzinfo)
    # Seconds used = now minus start. Seconds left = duration x 60 minus used; max(0, ...)
    # prevents negatives. The server calculates it, so changing the student's computer clock
    # does not help.
    elapsed = int((utcnow() - started).total_seconds())
    return max(0, exam.duration_minutes * 60 - elapsed)


# Reads this student's order and loads those questions in one query (in_ is SQL "IN"). q_map
# is a dictionary id -> question, needed because the database returns rows in its own order.
def render_questions(db: Session, exam: Exam, session: ExamSession) -> list[dict]:
    """Questions as the student sees them (answer keys are NOT included)."""
    q_ids = json.loads(session.question_order_json or "[]")
    q_map = {q.id: q for q in db.query(QuestionBankItem).filter(QuestionBankItem.id.in_(q_ids)).all()}
    # Goes through ids in the student's order; skips any question that no longer exists.
    rendered = []
    for qid in q_ids:
        q = q_map.get(qid)
        if not q:
            continue
        # Gets the choices and shuffles them with a fixed "seed" made from session and
        # question ids. The same seed gives the same order every time, so options do not
        # jump around after reconnecting.
        opts = list(json.loads(q.options_json or "[]"))
        if exam.shuffle_options and opts:
            random.Random(session.id * 1000 + q.id).shuffle(opts)  # stable per student
        # Adds only safe fields (no correct answer, no keywords) and returns the list.
        rendered.append({
            "id": q.id, "topic": q.topic, "learning_outcome": q.learning_outcome,
            "difficulty": q.difficulty, "question_type": q.question_type,
            "prompt": q.prompt, "options": opts, "max_points": q.max_points})
    return rendered


# PUT updates data. {session_id} in the URL becomes the function argument. The front end
# would call this every few seconds; the server does not save by itself.
@router.put("/sessions/{session_id}/autosave", summary="#23 Auto-save answers")
def autosave_answers(session_id: int, payload: AutoSaveRequest,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # A student can save only their own attempt. 404 is used so others cannot even learn
    # that it exists.
    session = db.get(ExamSession, session_id)
    if not session or session.student_id != user.id:
        raise HTTPException(404, "Exam session not found")
    # Blocks changes after submission. Note: it does not check whether time has run out.
    if session.status != "in_progress":
        raise HTTPException(400, "Session already submitted")
    # Loads old answers, merges new ones (same question is overwritten, others are kept),
    # and stores them again.
    current = json.loads(session.answers_json or "{}")
    current.update(payload.answers)
    session.answers_json = json.dumps(current)
    # Records the time, saves, and confirms how many answers are stored. isoformat() gives a
    # standard time string.
    session.last_saved_at = utcnow()
    db.commit()
    return {"session_id": session.id, "saved_count": len(current),
            "last_saved_at": session.last_saved_at.isoformat()}


if __name__ == "__main__":
    from feature24_resume import router as start_router
    run(start_router, router)
