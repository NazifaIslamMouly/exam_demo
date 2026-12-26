"""#25 Objective auto-grading"""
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
from feature26_written_grading import evaluate_subjective_answer

router = APIRouter(prefix="/api/exams", tags=["#25"])


# Returns two things: marks and a feedback message. First it loads the answer key and
# maximum marks.
# =============================================================================
# FEATURE #25 - Objective Auto-Grading with Partial Credit
#   MCQ: full points for an exact match (ignoring case/spaces), else 0.
#   Multi-select: ratio = max(0, (correct - 0.5*wrong) / number_of_correct_answers)
#   Example: key A,B,C (10 pts); student picks A,B,D -> (2-0.5)/3 = 0.5 -> 5 points.
# =============================================================================
# HOW IT WORKS
#   - Runs on submit for MCQ and multi-select questions.
#   - MCQ: full marks for the correct option, otherwise 0.
#   - Multi-select: (correct picks - 0.5 x wrong picks) / number of correct options, never
#     below 0.
# SAMPLE REQUEST: POST /api/exams/sessions/1/submit
# SAMPLE OUTPUT (shortened):
#   {"earned": 5.0, "max_points": 10.0,
#    "feedback": "Partial credit: 2/3 correct, 1 wrong"}
def grade_objective_question(question: QuestionBankItem, student_answer: Any) -> tuple[float, str]:
    correct = json.loads(question.correct_answer_json or "null")
    max_pts = float(question.max_points)
    # MCQ: strip() removes outer spaces and lower() ignores capitals. Match = full marks;
    # otherwise 0 with the right answer shown.
    if question.question_type == "mcq":
        if student_answer is not None and str(student_answer).strip().lower() == str(correct).strip().lower():
            return max_pts, "Exact MCQ match"
        return 0.0, f"Incorrect MCQ (expected '{correct}')"
    # Turns the key and the student's choices into sets (unordered, no duplicates). If the
    # answer is not a list, it counts as nothing selected.
    if question.question_type == "multi_select":
        expected = {str(x).strip().lower() for x in (correct or [])}
        given = ({str(x).strip().lower() for x in (student_answer or [])}
                 if isinstance(student_answer, list) else set())
        # Protects against dividing by zero.
        if not expected:
            return 0.0, "No answer key configured"
        # & is intersection: correct choices picked (true positives). - is difference: wrong
        # choices picked (false positives).
        tp = len(expected & given)
        fp = len(given - expected)
        # Each wrong pick costs half a correct one, which discourages ticking everything.
        # Never below 0; rounded to 2 decimals.
        ratio = max(0.0, (tp - 0.5 * fp) / len(expected))
        return round(ratio * max_pts, 2), f"Partial credit: {tp}/{len(expected)} correct, {fp} wrong"
    # Safety fallback for other question types.
    return 0.0, "Non-objective question"


# Endpoint that closes an attempt and grades it.
# =============================================================================
# SUBMIT - runs #25 (objective) and #26 (written answers) together
#   POST /api/exams/sessions/{session_id}/submit
#   GET  /api/exams/sessions
# =============================================================================
@router.post("/sessions/{session_id}/submit", summary="#25/#26 Submit and auto-grade")
def submit_exam(session_id: int, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    # Only the owner or faculty may submit, and only once. There is no time-limit check here
    # either.
    session = db.get(ExamSession, session_id)
    if not session or (session.student_id != user.id and user.role != "faculty"):
        raise HTTPException(404, "Exam session not found")
    if session.status == "graded":
        raise HTTPException(400, "Session already graded")
    # Loads the question ids, the auto-saved answers and the questions. Submit takes no
    # answers itself, so the app must auto-save the last answers first.
    q_ids = json.loads(session.question_order_json or "[]")
    answers = json.loads(session.answers_json or "{}")
    q_map = {q.id: q for q in db.query(QuestionBankItem).filter(QuestionBankItem.id.in_(q_ids)).all()}
    # Starts three running totals at zero and an empty per-question report.
    obj_total = subj_total = max_total = 0.0
    breakdown: dict[str, Any] = {}
    # For each question: skip if deleted, add its marks to the maximum, and find the answer.
    # str(qid) is needed because JSON keys are always text.
    for qid in q_ids:
        q = q_map.get(qid)
        if not q:
            continue
        max_total += float(q.max_points)
        ans = answers.get(str(qid))
        # Sends the question to the right grader and adds to the matching total. "code"
        # questions also go to the text scorer; the code is never run.
        if q.question_type in ("mcq", "multi_select"):
            earned, feedback = grade_objective_question(q, ans)       # feature 25
            obj_total += earned
            meta = {"feedback": feedback}
        else:
            earned, meta = evaluate_subjective_answer(q, ans)         # feature 26
            subj_total += earned
        # Stores this question's result. **meta unpacks the feedback fields into the same
        # dictionary.
        breakdown[str(qid)] = {
            "question_id": q.id, "question_type": q.question_type, "topic": q.topic,
            "learning_outcome": q.learning_outcome, "difficulty": q.difficulty,
            "earned": earned, "max_points": q.max_points, **meta}
    # Saves the totals. Final = objective + subjective + any manual adjustment.
    session.objective_score = round(obj_total, 2)
    session.subjective_score = round(subj_total, 2)
    session.max_score = round(max_total, 2)
    session.final_score = round(obj_total + subj_total + session.instructor_override_delta, 2)
    # Saves the report, records the time, locks the attempt and commits.
    session.grading_breakdown_json = json.dumps(breakdown)
    session.submitted_at = utcnow()
    session.status = "graded"
    db.commit()
    # Returns the result with a percentage; the "if" avoids dividing by zero.
    return {
        "session_id": session.id, "objective_score": session.objective_score,
        "subjective_score": session.subjective_score, "final_score": session.final_score,
        "max_score": session.max_score,
        "percentage": round(session.final_score / session.max_score * 100.0, 1) if session.max_score else 0.0,
        "breakdown": breakdown}


# Lists attempts, newest first. Students see only their own; faculty see all.
@router.get("/sessions", summary="List exam sessions and scores")
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(ExamSession).order_by(ExamSession.id.desc())
    if user.role != "faculty":
        q = q.filter(ExamSession.student_id == user.id)
    return [{"id": s.id, "exam_id": s.exam_id, "student_id": s.student_id, "status": s.status,
             "objective_score": s.objective_score, "subjective_score": s.subjective_score,
             "final_score": s.final_score, "max_score": s.max_score} for s in q.all()]


if __name__ == "__main__":
    from feature23_autosave import router as save_router
    from feature24_resume import router as start_router
    run(start_router, save_router, router)
