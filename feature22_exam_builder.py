"""#22 Rule-based exam builder"""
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

router = APIRouter(prefix="/api/exams", tags=["#22"])


# A function that receives the available questions and the rules, and returns a list of
# chosen question ids. The docstring explains its two modes.
# =============================================================================
# FEATURE #22 - Rule-Based Exam Builder with Shuffling & Randomization
#   POST /api/exams/build   build an exam from rules (faculty only)
#   GET  /api/exams         list exams
# =============================================================================
# HOW IT WORKS
#   - Faculty sends rules, such as 2 easy, 2 medium and 1 hard question.
#   - The system groups the course questions by difficulty, shuffles each group and takes
#     the number asked for.
#   - The chosen question ids are saved as the exam.
# SAMPLE REQUEST: POST /api/exams/build
# SAMPLE OUTPUT (shortened):
#   {"exam_id": 1, "title": "Quiz 1", "question_ids": [4, 2, 3, 5, 6]}
def select_questions_by_rules(questions: list[QuestionBankItem], rules: dict[str, Any],
                              shuffle: bool = True) -> list[int]:
    """With difficulty quotas: take N from each difficulty.
    Without quotas: take total_questions from the whole pool."""
    # Reads the quotas, e.g. {"easy": 2, "hard": 1} ("or {}" handles a missing value), and
    # starts an empty result list.
    quotas = rules.get("difficulty_quotas") or {}
    selected: list[QuestionBankItem] = []
    # Quota mode: for each difficulty, collect matching questions, shuffle so the pick is
    # random, and take the first "count". pool[:n] is a slice. If there are too few
    # questions, it silently takes fewer.
    if quotas:
        for diff, count in quotas.items():
            pool = [q for q in questions if q.difficulty == diff]
            if shuffle:
                random.shuffle(pool)
            selected.extend(pool[: int(count)])
    # No quotas: copy the whole list (so the original is not changed), shuffle it, take
    # total_questions.
    else:
        pool = list(questions)
        if shuffle:
            random.shuffle(pool)
        selected = pool[: int(rules.get("total_questions", len(pool)))]
    # Shuffle again so difficulties are mixed, then return only the ids.
    if shuffle:
        random.shuffle(selected)
    return [q.id for q in selected]


# The JSON needed to build an exam. ge/le mean "at least / at most": time 1-360 minutes,
# 1-100 questions. Quotas default to empty. total_questions is ignored when quotas are
# given.
class ExamCreate(BaseModel):
    title: str = Field(min_length=3)
    course_code: str
    duration_minutes: int = Field(default=30, ge=1, le=360)
    difficulty_quotas: dict[str, int] = Field(default_factory=dict)
    total_questions: int = Field(default=5, ge=1, le=100)
    shuffle_questions: bool = True
    shuffle_options: bool = True


# The endpoint POST /api/exams/build, faculty only.
@router.post("/build", status_code=201, summary="#22 Build an exam from rules (faculty)")
def build_exam(payload: ExamCreate, user: User = Depends(require_faculty),
               db: Session = Depends(get_db)):
    # Loads all questions of that course. If none, reply 400 (bad request). The f-string
    # puts the course code into the message.
    pool = db.query(QuestionBankItem).filter(
        QuestionBankItem.course_code == payload.course_code.upper()).all()
    if not pool:
        raise HTTPException(400, f"No questions in bank for course '{payload.course_code}'")
    # Packs the rules, runs the selector, and rejects an empty result (e.g. a quota for a
    # difficulty that has no questions). With shuffle off, the pick is simply the first
    # matching questions.
    rules = {"difficulty_quotas": payload.difficulty_quotas,
             "total_questions": payload.total_questions}
    selected_ids = select_questions_by_rules(pool, rules, shuffle=payload.shuffle_questions)
    if not selected_ids:
        raise HTTPException(400, "Rule selection produced zero questions")
    # Creates the exam row (published immediately), saves it, and returns its id and chosen
    # questions.
    exam = Exam(
        creator_id=user.id, title=payload.title, course_code=payload.course_code.upper(),
        duration_minutes=payload.duration_minutes, rules_json=json.dumps(rules),
        question_ids_json=json.dumps(selected_ids),
        shuffle_questions=payload.shuffle_questions,
        shuffle_options=payload.shuffle_options, is_published=True)
    db.add(exam)
    db.commit()
    return {"exam_id": exam.id, "title": exam.title, "question_ids": selected_ids}


# GET /api/exams (empty path + prefix). Returns every exam, newest first. It shows only the
# number of questions, not which ones.
@router.get("", summary="#22 List exams")
def list_exams(db: Session = Depends(get_db)):
    return [{
        "id": e.id, "title": e.title, "course_code": e.course_code,
        "duration_minutes": e.duration_minutes,
        "question_count": len(json.loads(e.question_ids_json or "[]")),
        "shuffle_questions": e.shuffle_questions, "is_published": e.is_published,
    } for e in db.query(Exam).order_by(Exam.id.desc()).all()]


if __name__ == "__main__":
    run(router)
