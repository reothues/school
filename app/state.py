from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import Dict, Iterable, List, Optional

from .data import group_questions_by_subject
from .models import Practice


@dataclass(frozen=True)
class AnswerRecord:
    question_id: str
    subject: str
    submitted_answer: str
    correct: bool
    points_awarded: int
    points_possible: int
    raw_score: int | None = None
    raw_max_score: int | None = None
    evaluation_explanation: str | None = None
    evaluation_faults: tuple[str, ...] = field(default_factory=tuple)
    improvement_tip: str | None = None

    @property
    def status_label(self) -> str:
        return "Correct" if self.correct else "Try again"


class StudentState:
    """
    Minimal in-memory store for the anonymous student using the portal.
    """

    def __init__(self) -> None:
        self._answers: Dict[str, AnswerRecord] = {}
        self._lock = Lock()

    def submit_answer(self, question: Practice, answer: str) -> AnswerRecord:
        normalized_submission = answer.strip()
        expected = getattr(question, "expected_answer", "").strip().lower()
        correct = normalized_submission.lower() == expected
        points_possible = getattr(question, "points", 0)
        points_awarded = points_possible if correct else 0
        question_key = getattr(question, "response_key", str(question.id))
        record = AnswerRecord(
            question_id=question_key,
            subject=question.subject_name,
            submitted_answer=normalized_submission,
            correct=correct,
            points_awarded=points_awarded,
            points_possible=points_possible,
        )
        with self._lock:
            self._answers[question_key] = record
        return record

    def record_evaluation(
        self,
        question: Practice,
        answer: str,
        evaluation: Dict[str, object],
    ) -> AnswerRecord:
        normalized_submission = answer.strip()
        max_score = evaluation.get("max_score")
        try:
            raw_max_score = int(max_score) if max_score is not None else None
        except (TypeError, ValueError):
            raw_max_score = None

        raw_score_value = evaluation.get("score")
        try:
            raw_score = int(raw_score_value) if raw_score_value is not None else 0
        except (TypeError, ValueError):
            raw_score = 0

        raw_score = max(0, raw_score)
        raw_max_score = raw_max_score if (raw_max_score or raw_max_score == 0) else None
        if raw_max_score is not None and raw_max_score > 0:
            ratio = min(max(raw_score / raw_max_score, 0.0), 1.0)
        else:
            ratio = 0.0

        points_possible = getattr(question, "points", None)
        if points_possible in (None, 0):
            points_possible = raw_max_score or 0

        try:
            points_possible_int = int(points_possible)
        except (TypeError, ValueError):
            points_possible_int = 0

        points_awarded = int(round(points_possible_int * ratio)) if points_possible_int else 0
        points_awarded = max(0, min(points_awarded, points_possible_int))
        correct = ratio >= 0.75 if raw_max_score else False

        question_key = getattr(question, "response_key", str(question.id))
        explanation = str(evaluation.get("explanation", "") or "").strip()
        faults_raw = evaluation.get("faults") or []
        faults: tuple[str, ...] = tuple(
            str(item).strip() for item in faults_raw if str(item).strip()
        )
        improvement = str(evaluation.get("improvement", "") or "").strip()

        record = AnswerRecord(
            question_id=question_key,
            subject=question.subject_name,
            submitted_answer=normalized_submission,
            correct=correct,
            points_awarded=points_awarded,
            points_possible=points_possible_int,
            raw_score=raw_score,
            raw_max_score=raw_max_score,
            evaluation_explanation=explanation,
            evaluation_faults=faults,
            improvement_tip=improvement,
        )

        with self._lock:
            self._answers[question_key] = record

        return record

    def get_answer(self, question_id: str) -> Optional[AnswerRecord]:
        with self._lock:
            return self._answers.get(question_id)

    def _build_history_record(self, question: Practice) -> AnswerRecord | None:
        last_score_raw = getattr(question, "last_score", None)
        if last_score_raw is None:
            return None

        practice_id = getattr(question, "practice_id", None)
        if practice_id is None:
            return None

        key = getattr(question, "response_key", str(getattr(question, "id", "")))
        if not key:
            return None

        try:
            raw_score = int(last_score_raw)
        except (TypeError, ValueError):
            return None

        max_candidates = (
            getattr(question, "points", None),
            getattr(question, "max_level", None),
        )

        raw_max_score = 0
        for candidate in max_candidates:
            if candidate is None:
                continue
            try:
                candidate_value = int(candidate)
            except (TypeError, ValueError):
                continue
            if candidate_value > raw_max_score:
                raw_max_score = candidate_value

        if raw_max_score <= 0:
            raw_max_score = max(raw_score, 0)

        points_possible = max(raw_max_score, 0)
        points_awarded = max(min(raw_score, points_possible), 0)
        ratio = (points_awarded / points_possible) if points_possible else 0.0
        correct = ratio >= 0.75 if points_possible else False

        return AnswerRecord(
            question_id=key,
            subject=question.subject_name,
            submitted_answer="",
            correct=correct,
            points_awarded=points_awarded,
            points_possible=points_possible,
            raw_score=points_awarded,
            raw_max_score=points_possible or None,
            evaluation_explanation=None,
            improvement_tip=None,
        )

    def answers_for_questions(self, questions: Iterable[Practice]) -> Dict[str, AnswerRecord]:
        question_list = list(questions)
        with self._lock:
            stored_answers = dict(self._answers)

        combined: Dict[str, AnswerRecord] = dict(stored_answers)
        for question in question_list:
            key = getattr(question, "response_key", str(getattr(question, "id", "")))
            if not key or key in combined:
                continue
            record = self._build_history_record(question)
            if record is not None:
                combined[key] = record

        return combined

    def summary(self, questions: Iterable[Practice]) -> Dict[str, object]:
        question_list = list(questions)
        grouped = group_questions_by_subject(question_list)
        answers = self.answers_for_questions(question_list)

        subject_rows: List[Dict[str, object]] = []
        overall_possible = 0
        overall_scored = 0
        overall_completed = 0
        overall_total = 0

        for subject, subject_questions in grouped.items():
            actual_questions = [
                question
                for question in subject_questions
                if getattr(question, "practice_id", None) is not None
            ]
            possible = sum(getattr(question, "points", 0) for question in actual_questions)
            scored = sum(
                answers[getattr(question, "response_key", str(question.id))].points_awarded
                for question in actual_questions
                if getattr(question, "response_key", str(question.id)) in answers
            )
            completed = sum(
                1
                for question in actual_questions
                if getattr(question, "response_key", str(question.id)) in answers
            )
            correct = sum(
                1
                for question in actual_questions
                if getattr(question, "response_key", str(question.id)) in answers
                and answers[getattr(question, "response_key", str(question.id))].correct
            )
            percentage = (scored / possible * 100) if possible else 0.0

            subject_rows.append(
                {
                    "name": subject,
                    "completed": completed,
                    "correct": correct,
                    "total": len(actual_questions),
                    "score": scored,
                    "possible": possible,
                    "percentage": round(percentage, 1),
                }
            )

            overall_possible += possible
            overall_scored += scored
            overall_completed += completed
            overall_total += len(actual_questions)

        overall_percentage = (
            round(overall_scored / overall_possible * 100, 1)
            if overall_possible
            else 0.0
        )

        return {
            "subjects": subject_rows,
            "overall": {
                "completed": overall_completed,
                "total": overall_total,
                "score": overall_scored,
                "possible": overall_possible,
                "percentage": overall_percentage,
            },
            "answers": answers,
        }
