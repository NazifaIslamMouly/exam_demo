"""#24 Session resume"""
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
from feature23_autosave import create_session, remaining_seconds, render_questions
from feature23_autosave import router as save_router

router = APIRouter(prefix="/api/exams", tags=["#24"])


# One endpoint for both starting and resuming, so the student's app needs no special
# recovery logic.
# =============================================================================
# FEATURE #24 - Session Resume & Connectivity Recovery
#   POST /api/exams/{exam_id}/start
#   First call = new session (#23). Calling again finds the unfinished session,
#   adds 1 to reconnect_count, and returns saved answers + remaining time.
# =============================================================================
# HOW IT WORKS
#   - The student calls start again for the same exam.
#   - The unfinished session is found and its reconnect count goes up by 1.
#   - Saved answers, the same question order and the remaining time are returned. The timer
#     does not pause.
# SAMPLE REQUEST: POST /api/exams/1/start
# SAMPLE OUTPUT (shortened):
#   {"session_id": 1, "resumed": true, "reconnect_count": 1,
#    "saved_answers": {"2": "Class diagram", ...}}
@router.post("/{exam_id}/start", summary="#23/#24 Start or resume an exam")
def start_or_resume_exam(exam_id: int, user: User = Depends(get_current_user),
                         db: Session = Depends(get_db)):
    # The exam must exist.
    exam = db.get(Exam, exam_id)
    if not exam:
        raise HTTPException(404, "Exam not found")
    # Searches for an unfinished attempt by this student on this exam. first() returns it,
    # or None.
    existing = (db.query(ExamSession)
                .filter(ExamSession.exam_id == exam.id, ExamSession.student_id == user.id,
                        ExamSession.status == "in_progress").first())
    # If found, reuse it and count the reconnection; otherwise create one. Note: after
    # submitting, calling start again creates a new attempt (unlimited retakes).
    resumed = False
    if existing:
        session = existing
        session.reconnect_count += 1
        resumed = True
    else:
        session = create_session(db, exam, user)
    # Builds everything the screen needs: time left, saved answers and questions. It is
    # built first, then commit() saves the new session or counter.
    result = {
        "session_id": session.id, "exam_id": exam.id, "title": exam.title,
        "resumed": resumed, "reconnect_count": session.reconnect_count,
        "remaining_seconds": remaining_seconds(exam, session),
        "saved_answers": json.loads(session.answers_json or "{}"),
        "questions": render_questions(db, exam, session)}
    db.commit()
    return result


if __name__ == "__main__":
    run(router, save_router)
