"""#26 Short-answer and essay evaluation"""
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

# Splits text into lowercase words. The pattern means "one or more letters, digits or
# underscores", so punctuation is dropped. The leading _ in the name means "internal
# helper".
# =============================================================================
# FEATURE #26 - Short-Answer & Essay Evaluation (rule-based NLP, no LLM)
#   score = (0.50*keyword_coverage + 0.35*cosine_similarity + 0.15*depth) * max_points
# =============================================================================
# HOW IT WORKS
#   - Runs on submit for short-answer, essay and code questions.
#   - Score = 50% keywords found + 35% word similarity with the model answer + 15% length,
#     times the marks.
#   - It compares words only; it does not understand meaning.
# SAMPLE REQUEST: POST /api/exams/sessions/1/submit
# SAMPLE OUTPUT (shortened):
#   {"earned": 8.27, "max_points": 10.0,
#    "feedback": "Matched 3/3 rubric concepts; ..."}
def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9_]+", (text or "").lower())


# Measures how alike two word lists are (0 = nothing shared, 1 = same proportions). Empty
# text gives 0.
def _cosine_similarity(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    # Counts words in each text, then multiplies the counts of shared words and adds them
    # (the dot product).
    ca, cb = Counter(a), Counter(b)
    dot = sum(ca[t] * cb[t] for t in set(ca) & set(cb))
    # Calculates each text's "length" as a vector, then divides. This stops long answers
    # winning just because they have more words. It compares words, not meaning, despite the
    # name "semantic" used later.
    mag_a = math.sqrt(sum(v * v for v in ca.values()))
    mag_b = math.sqrt(sum(v * v for v in cb.values()))
    return dot / (mag_a * mag_b) if mag_a and mag_b else 0.0


# Scores a written answer, returning marks and details. None becomes "". A blank answer gets
# 0 immediately.
def evaluate_subjective_answer(question: QuestionBankItem, student_answer: Any) -> tuple[float, dict[str, Any]]:
    max_pts = float(question.max_points)
    answer_text = str(student_answer or "").strip()
    if not answer_text:
        return 0.0, {"feedback": "No response submitted.", "keyword_coverage": 0.0,
                     "semantic_similarity": 0.0}
    # Loads lowercase keywords and the model answer, splits the student's answer into words,
    # and makes a set for quick lookup.
    keywords = [k.lower() for k in json.loads(question.rubric_keywords_json or "[]")]
    reference = str(json.loads(question.correct_answer_json or '""') or "")
    ans_tokens = _tokenize(answer_text)
    token_set = set(ans_tokens)
    # A keyword counts if it appears anywhere in the text (so "one instance" works; "access"
    # also matches "inaccessible"). Ratio = found / total. With no keywords, a default of
    # 0.7 is assumed.
    matched = [kw for kw in keywords if kw in answer_text.lower() or kw in token_set]
    kw_ratio = (len(matched) / len(keywords)) if keywords else 0.7
    # Compares with the model answer; if there is none, reuses the keyword ratio.
    ref_tokens = _tokenize(reference)
    sim = _cosine_similarity(ans_tokens, ref_tokens) if ref_tokens else kw_ratio
    # "Depth" is just length: essays need 12 words and short answers 5 for full credit.
    # min() caps it at 1.
    min_words = 12 if question.question_type == "essay" else 5
    depth = min(1.0, len(ans_tokens) / max(1, min_words))
    # Combines 50% keywords, 35% similarity and 15% length, then multiplies by max marks and
    # keeps the result between 0 and the maximum.
    weighted = 0.50 * kw_ratio + 0.35 * sim + 0.15 * depth
    score = round(min(max_pts, max(0.0, weighted * max_pts)), 2)
    # Lists keywords not found and writes a feedback sentence, naming at most five missing
    # ones.
    missing = [kw for kw in keywords if kw not in matched]
    feedback = (f"Matched {len(matched)}/{len(keywords)} rubric concepts; "
                f"semantic alignment {round(sim * 100, 1)}%."
                + (f" Missing concepts: {', '.join(missing[:5])}." if missing
                   else " All key concepts covered."))
    # Returns the score with details (as percentages) so the student can see why they got
    # it.
    return score, {"feedback": feedback, "matched_keywords": matched,
                   "missing_keywords": missing, "keyword_coverage": round(kw_ratio * 100, 1),
                   "semantic_similarity": round(sim * 100, 1)}


if __name__ == "__main__":
    from feature23_autosave import router as save_router
    from feature24_resume import router as start_router
    from feature25_auto_grading import router as submit_router
    run(start_router, save_router, submit_router)
