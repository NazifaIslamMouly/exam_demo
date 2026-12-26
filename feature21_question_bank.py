"""#21 Tagged question bank"""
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

router = APIRouter(prefix="/api/exams", tags=["#21"])


# Describes the JSON a teacher must send to add a question. Fields without a default are
# required. Wrong or missing data gets an automatic 422 error.
class QuestionCreate(BaseModel):
    course_code: str
    topic: str
    # Outcome defaults to LO1. The pattern (a regular expression) allows only the listed
    # words: ^ is start, $ is end, | means "or".
    learning_outcome: str = "LO1"
    difficulty: str = Field(pattern="^(easy|medium|hard)$")
    question_type: str = Field(pattern="^(mcq|multi_select|short_answer|essay|code)$")
    # Question text needs 5+ characters. default_factory=list makes a new empty list each
    # time. The answer may be any type. gt=0 means points must be greater than zero.
    prompt: str = Field(min_length=5)
    options: list[str] = Field(default_factory=list)
    correct_answer: Any = None
    rubric_keywords: list[str] = Field(default_factory=list)
    max_points: float = Field(default=10.0, gt=0)


# A decorator: run the function below on GET /api/exams/questions. summary is the label on
# /docs.
@router.get("/questions", summary="#21 List/filter the question bank")
# The three optional values become URL query parameters, e.g. ?difficulty=easy. db is
# injected. Note: no login check here, so students can see prompts and rubric keywords.
def list_questions(course_code: Optional[str] = None, difficulty: Optional[str] = None,
                   learning_outcome: Optional[str] = None, db: Session = Depends(get_db)):
    # Starts a query on the question table. Nothing runs yet.
    q = db.query(QuestionBankItem)
    # Adds a condition only for each filter the caller gave. upper() makes "cse470" match
    # "CSE470".
    if course_code:
        q = q.filter(QuestionBankItem.course_code == course_code.upper())
    if difficulty:
        q = q.filter(QuestionBankItem.difficulty == difficulty)
    if learning_outcome:
        q = q.filter(QuestionBankItem.learning_outcome == learning_outcome)
    # A list comprehension: run the query (newest first), and for each row i build a
    # dictionary that FastAPI sends as JSON. json.loads turns stored text back into lists.
    # The correct answer is deliberately left out.
    return [{
        "id": i.id, "course_code": i.course_code, "topic": i.topic,
        "learning_outcome": i.learning_outcome, "difficulty": i.difficulty,
        "question_type": i.question_type, "prompt": i.prompt,
        "options": json.loads(i.options_json or "[]"),
        "rubric_keywords": json.loads(i.rubric_keywords_json or "[]"),
        "max_points": i.max_points,
    } for i in q.order_by(QuestionBankItem.id.desc()).all()]


# POST adds data; 201 means "created". payload is the validated JSON body. require_faculty
# blocks students.
@router.post("/questions", status_code=201, summary="#21 Add a tagged question (faculty)")
def create_question(payload: QuestionCreate, user: User = Depends(require_faculty),
                    db: Session = Depends(get_db)):
    # Builds a new row from the request: records the creator, uppercases the course code and
    # converts lists to JSON text.
    q = QuestionBankItem(
        creator_id=user.id, course_code=payload.course_code.upper(), topic=payload.topic,
        learning_outcome=payload.learning_outcome, difficulty=payload.difficulty,
        question_type=payload.question_type, prompt=payload.prompt,
        options_json=json.dumps(payload.options),
        correct_answer_json=json.dumps(payload.correct_answer),
        rubric_keywords_json=json.dumps(payload.rubric_keywords),
        max_points=payload.max_points)
    # Queue the row, save it, and reply with a short confirmation including the new id.
    db.add(q)
    db.commit()
    return {"id": q.id, "course_code": q.course_code, "difficulty": q.difficulty,
            "learning_outcome": q.learning_outcome}


if __name__ == "__main__":
    run(router)
