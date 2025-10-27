from __future__ import annotations

import os
from collections import defaultdict
from datetime import date
from functools import lru_cache
from typing import Dict, Iterable, List, Mapping, Tuple

from dotenv import find_dotenv, load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .exam import generate_practices_for_subject
from .models import Answer, Criterion, Practice, Student, Subject


# Ensure environment variables from .env are loaded for modules that import this file directly.
load_dotenv(find_dotenv(usecwd=True) or "", override=False)


_DEFAULT_GROUP_KEY = "__legacy__"


@lru_cache(maxsize=1)
def _get_engine() -> Engine:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    return create_engine(url)


def _fetch_practice_rows() -> List[Mapping[str, object]]:
    statement = text(
        """
        WITH latest_answers AS (
            SELECT
                a.practice_id,
                a.score,
                a.date_recorded,
                ROW_NUMBER() OVER (
                    PARTITION BY a.practice_id
                    ORDER BY a.date_recorded DESC, a.id DESC
                ) AS rn
            FROM answers AS a
        )
        SELECT
            c.id AS criterion_id,
            c.subject_id,
            c.criterion_code,
            c.title AS criterion_title,
            c.description AS criterion_description,
            c.max_level,
            c.date_created,
            s.name AS subject_name,
            p.id AS practice_id,
            p.practice_name,
            p.description AS practice_description,
            p.generation_group,
            p.generation_label,
            la.score AS last_score,
            la.date_recorded AS last_recorded_on
        FROM criteria AS c
        JOIN subjects AS s ON s.id = c.subject_id
        LEFT JOIN practices AS p ON p.criterion_id = c.id
        LEFT JOIN latest_answers AS la
            ON la.practice_id = p.id AND la.rn = 1
        ORDER BY
            s.name ASC,
            c.criterion_code ASC,
            CASE WHEN p.id IS NULL THEN 1 ELSE 0 END,
            p.id ASC
        """
    )

    engine = _get_engine()
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
    return rows


def _build_guidance_text(
    *,
    subject_name: str,
    practice_name: str | None,
    practice_description: str,
    criterion_code: str | None,
    criterion_title: str | None,
    criterion_description: str,
) -> str:
    guidance_parts: List[str] = []

    if practice_name:
        guidance_parts.append(
            f"Prepare to complete the {subject_name} practice \"{practice_name}\" today."
        )
        if practice_description:
            guidance_parts.append(practice_description)
    else:
        guidance_parts.append(
            f"What evidence can you collect today for {subject_name} criterion {criterion_code or 'performance'}?"
        )

    if criterion_code and criterion_title:
        guidance_parts.append(
            f"Focus on criterion {criterion_code} \"{criterion_title}\"."
        )

    if criterion_description:
        guidance_parts.append(f"Hint: {criterion_description}")

    return " ".join(part for part in guidance_parts if part)


def _format_group_display_label(index: int) -> str:
    return "Latest set" if index == 0 else f"Set {index + 1}"


def load_practice_view(
    selected_groups: Mapping[int, str] | None = None,
) -> Tuple[List[Practice], Dict[int, List[Dict[str, object]]], Dict[int, str]]:
    rows = _fetch_practice_rows()

    group_practices: Dict[int, Dict[str, List[Practice]]] = defaultdict(lambda: defaultdict(list))
    group_meta: Dict[int, Dict[str, Dict[str, object]]] = defaultdict(lambda: defaultdict(dict))

    for row in rows:
        practice_id = row["practice_id"]
        subject_id = int(row["subject_id"])
        criterion_id = int(row["criterion_id"])
        subject_name = row["subject_name"] or "General Studies"

        group_key = row["generation_group"] or _DEFAULT_GROUP_KEY
        group_label = (row["generation_label"] or "").strip()

        practice_description = (row["practice_description"] or "").strip()
        guidance_text = _build_guidance_text(
            subject_name=subject_name,
            practice_name=row["practice_name"] if practice_id is not None else None,
            practice_description=practice_description,
            criterion_code=row["criterion_code"],
            criterion_title=row["criterion_title"],
            criterion_description=row["criterion_description"] or "",
        )

        fallback_name = row["practice_name"]
        if not fallback_name:
            criterion_title = row["criterion_title"] or "Practice"
            fallback_name = f"{criterion_title} task"

        practice = Practice(
            subject_id=subject_id,
            criterion_id=criterion_id,
            practice_name=fallback_name,
            description=practice_description or None,
        )
        practice.id = practice_id
        practice.subject_name = subject_name
        practice.criterion_code = row["criterion_code"]
        practice.criterion_title = row["criterion_title"]
        practice.criterion_description = (row["criterion_description"] or "").strip()
        practice.max_level = row["max_level"]
        practice.date_created = row["date_created"]
        practice.last_score = row["last_score"]
        practice.last_recorded_on = row["last_recorded_on"]
        practice.practice_description = practice_description
        practice.guidance_text = guidance_text
        if practice_id is not None:
            practice.expected_answer = (
                str(row["last_score"]) if row["last_score"] is not None else "Pending assessment"
            )
            points_source = row["max_level"]
            try:
                practice.points = int(points_source) if points_source is not None else 10
            except (TypeError, ValueError):
                practice.points = 10
            practice.practice_id = practice_id
            practice.has_practice = True
            practice.response_key = f"practice-{practice_id}"
        else:
            practice.expected_answer = None
            practice.points = 0
            practice.practice_id = None
            practice.has_practice = False
            practice.response_key = f"criterion-{criterion_id}"
        practice.generation_group = row["generation_group"]
        practice.generation_label = None

        group_practices[subject_id][group_key].append(practice)
        meta = group_meta[subject_id][group_key]
        meta.setdefault("group_key", group_key)
        if not meta.get("label"):
            meta["label"] = group_label
        if practice_id is not None:
            meta["freshness"] = max(meta.get("freshness", 0), int(practice_id))

    selected_practices: List[Practice] = []
    resolved_selection: Dict[int, str] = {}
    group_catalog: Dict[int, List[Dict[str, object]]] = {}

    for subject_id, groups in group_practices.items():
        compiled_groups: List[Dict[str, object]] = []
        for group_key, practices_by_group in groups.items():
            meta = group_meta[subject_id][group_key]
            sorted_practices = sorted(
                practices_by_group,
                key=lambda practice: (
                    (practice.criterion_code or ""),
                    practice.id or practice.practice_id or 0,
                ),
            )
            compiled_groups.append(
                {
                    "group_key": group_key,
                    "label": meta.get("label") or "Practice set",
                    "freshness": meta.get("freshness", 0),
                    "practices": sorted_practices,
                }
            )

        if not compiled_groups:
            continue

        ordered_groups = sorted(
            compiled_groups,
            key=lambda info: info.get("freshness", 0),
            reverse=True,
        )
        for index, entry in enumerate(ordered_groups):
            entry["display_label"] = _format_group_display_label(index)

        requested_key = selected_groups.get(subject_id) if selected_groups else None
        if requested_key and any(g["group_key"] == requested_key for g in ordered_groups):
            active_group_key = requested_key
        else:
            active_group_key = ordered_groups[0]["group_key"]

        resolved_selection[subject_id] = active_group_key
        active_group = next(
            group for group in ordered_groups if group["group_key"] == active_group_key
        )
        selected_practices.extend(active_group["practices"])

        group_catalog[subject_id] = ordered_groups

    return selected_practices, group_catalog, resolved_selection


def get_daily_questions(
    selected_groups: Mapping[int, str] | None = None,
) -> Tuple[List[Practice], Dict[int, List[Dict[str, object]]], Dict[int, str]]:
    """
    Return the practice questions for the requested group selections alongside
    the catalog of available practice groups per subject.
    """

    return load_practice_view(selected_groups)


def group_questions_by_subject(practices: Iterable[Practice]) -> Dict[str, List[Practice]]:
    grouped: Dict[str, List[Practice]] = {}
    for practice in practices:
        grouped.setdefault(practice.subject_name, []).append(practice)
    return grouped


def _get_default_student_id(session: Session) -> int:
    student = session.query(Student.id).order_by(Student.id).first()
    if not student:
        raise RuntimeError("No students are available to record answers.")
    return int(student[0])


def log_practice_answer(
    *,
    practice_id: int,
    subject_id: int,
    criterion_id: int,
    score: int,
    student_id: int | None = None,
    recorded_on: date | None = None,
) -> None:
    if practice_id is None:
        raise ValueError("practice_id is required to log an answer.")

    recorded_on = recorded_on or date.today()

    engine = _get_engine()
    with Session(engine) as session:
        resolved_student_id = student_id or _get_default_student_id(session)

        answer = Answer(
            student_id=resolved_student_id,
            subject_id=subject_id,
            criterion_id=criterion_id,
            practice_id=practice_id,
            score=score,
            date_recorded=recorded_on,
        )
        session.add(answer)
        session.commit()


def get_subject_evaluation_context(subject_id: int) -> Dict[str, List[Dict[str, object]]]:
    engine = _get_engine()
    with Session(engine) as session:
        criteria_rows = (
            session.query(Criterion)
            .filter(Criterion.subject_id == subject_id)
            .order_by(Criterion.criterion_code, Criterion.id)
            .all()
        )

        practices_rows = (
            session.query(Practice)
            .filter(Practice.subject_id == subject_id)
            .order_by(Practice.id)
            .all()
        )

        answer_rows = (
            session.query(Answer, Practice.practice_name)
            .join(Practice, Practice.id == Answer.practice_id)
            .filter(Answer.subject_id == subject_id)
            .order_by(Answer.date_recorded.desc(), Answer.id.desc())
            .all()
        )

    criteria_payload = [
        {
            "criterion_id": row.id,
            "criterion_code": row.criterion_code,
            "title": row.title,
            "description": (row.description or "").strip(),
            "max_level": row.max_level,
        }
        for row in criteria_rows
    ]

    practices_payload = [
        {
            "practice_id": row.id,
            "criterion_id": row.criterion_id,
            "practice_name": row.practice_name,
            "description": (row.description or "").strip(),
        }
        for row in practices_rows
    ]

    answers_payload: List[Dict[str, object]] = []
    for answer, practice_name in answer_rows:
        answers_payload.append(
            {
                "answer_id": answer.id,
                "practice_id": answer.practice_id,
                "practice_name": practice_name,
                "score": answer.score,
                "date_recorded": answer.date_recorded,
            }
        )

    return {
        "criteria": criteria_payload,
        "practices": practices_payload,
        "answers": answers_payload,
    }


def create_practices_for_subject(subject_id: int) -> tuple[int | None, int, str | None, str | None]:
    """
    Use the OpenAI-backed generator to craft and store a cohesive practice set for
    every criterion within the given subject.

    Returns a tuple of (focus_practice_id, subject_id, group_key, group_label) where
    focus_practice_id points to the first generated practice so the caller can
    highlight it. The focus value may be None when no practices were persisted.
    """

    engine = _get_engine()
    with Session(engine) as session:
        subject = session.get(Subject, subject_id)
        if subject is None:
            raise ValueError(f"Subject {subject_id} not found.")

        criteria = (
            session.query(Criterion)
            .filter(Criterion.subject_id == subject.id)
            .order_by(Criterion.criterion_code, Criterion.id)
            .all()
        )
        if not criteria:
            raise ValueError(f"Subject {subject_id} has no criteria to generate practices for.")

        subject_payload = {
            "id": subject.id,
            "name": subject.name,
            "grade_level": subject.grade_level,
            "type": subject.type,
        }
        criteria_payload = [
            {
                "id": criterion.id,
                "criterion_code": criterion.criterion_code,
                "title": criterion.title,
                "description": criterion.description,
                "max_level": criterion.max_level,
            }
            for criterion in criteria
        ]

        practice_payloads = generate_practices_for_subject(subject_payload, criteria_payload)

        created_practices: Dict[int, Practice] = {}
        for payload in practice_payloads.values():
            practice = Practice(
                subject_id=payload["subject_id"],
                criterion_id=payload["criterion_id"],
                practice_name=payload["practice_name"],
                description=payload.get("description"),
                generation_group=payload.get("generation_group"),
                generation_label=payload.get("generation_label"),
            )
            session.add(practice)
            created_practices[payload["criterion_id"]] = practice

        session.flush()

        focus_practice_id: int | None = None
        group_key: str | None = None
        group_label: str | None = None
        for criterion in criteria:
            practice = created_practices.get(criterion.id)
            if practice and getattr(practice, "id", None) is not None:
                focus_practice_id = practice.id
                group_key = getattr(practice, "generation_group", None)
                group_label = getattr(practice, "generation_label", None)
                break

        session.commit()

    return focus_practice_id, subject_id, group_key, group_label
