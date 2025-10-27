from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Mapping
from urllib.parse import urlencode

from fastapi import FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.exc import SQLAlchemyError
from markdown import markdown as markdown_render
from markupsafe import Markup

from app.models import Practice

from .data import (
    create_practices_for_subject,
    get_daily_questions,
    get_subject_evaluation_context,
    log_practice_answer,
)
from .exam import evaluate_answer
from .state import AnswerRecord, StudentState


BASE_DIR = Path(__file__).parent

app = FastAPI(
    title="Student Practice Portal",
    description="Simple daily practice portal for a single student.",
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _markdown_filter(value: str | None) -> Markup:
    if not value:
        return Markup("")
    html = markdown_render(
        value,
        extensions=["extra", "sane_lists", "tables", "nl2br"],
        output_format="html5",
    )
    return Markup(html)


templates.env.filters["markdown"] = _markdown_filter

student_state = StudentState()
logger = logging.getLogger(__name__)


def _question_lookup(questions: list[Practice]) -> Dict[str, Practice]:
    return {question.response_key: question for question in questions}


def _parse_group_selection(raw: str | None) -> Dict[int, str]:
    selection: Dict[int, str] = {}
    if not raw:
        return selection
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        if ":" not in token:
            continue
        subject_part, group_part = token.split(":", 1)
        if not group_part:
            continue
        try:
            subject_id = int(subject_part)
        except ValueError:
            continue
        selection[subject_id] = group_part
    return selection


def _serialize_group_selection(selection: Mapping[int, str]) -> str:
    if not selection:
        return ""
    items = [f"{subject_id}:{selection[subject_id]}" for subject_id in sorted(selection)]
    return ",".join(items)


def _request_wants_json(request: Request) -> bool:
    headers = {key.lower(): value for key, value in request.headers.items()}
    accept_header = headers.get("accept", "")
    requested_with = headers.get("x-requested-with", "")
    return (
        "application/json" in accept_header
        or "json" in accept_header
        or requested_with.lower() == "xmlhttprequest"
    )


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception for %s %s", request.method, request.url)
    payload = {
        "error": exc.__class__.__name__,
        "detail": str(exc) or "Internal server error.",
        "path": str(request.url),
    }
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    if _request_wants_json(request):
        return JSONResponse(payload, status_code=status_code)
    return JSONResponse(payload, status_code=status_code)


def _build_group_options(
    group_catalog: Dict[int, List[Dict[str, Any]]],
    resolved_selection: Mapping[int, str],
    answers_by_question: Mapping[str, AnswerRecord] | None = None,
) -> tuple[Dict[int, List[Dict[str, Any]]], Dict[int, Dict[str, Any]]]:
    answer_lookup = answers_by_question or {}
    options_by_subject: Dict[int, List[Dict[str, Any]]] = {}
    active_by_subject: Dict[int, Dict[str, Any]] = {}

    for subject_id, groups in group_catalog.items():
        option_list: List[Dict[str, Any]] = []
        for entry in groups:
            practices = entry.get("practices") or []
            active_practices = [
                practice for practice in practices if getattr(practice, "practice_id", None) is not None
            ]
            total = len(active_practices)
            answered = 0
            awarded_points = 0
            total_points = 0
            for practice in active_practices:
                record = answer_lookup.get(getattr(practice, "response_key", ""))
                if record:
                    answered += 1
                    awarded_points += record.points_awarded
                    total_points += record.points_possible or 0
                else:
                    total_points += getattr(practice, "points", 0) or 0

            if total > 0 and answered == total:
                progress_text = f"{awarded_points} pts"
            elif total == 0:
                progress_text = "No questions yet" if practices else "No questions"
            else:
                remaining = max(total - answered, 0)
                progress_text = f"{remaining} to go"

            label = entry.get("display_label") or entry.get("label") or "Practice set"
            option = {
                "group_key": entry["group_key"],
                "label": label,
                "progress_text": progress_text,
                "freshness": entry.get("freshness", 0),
            }
            option_list.append(option)

            if entry["group_key"] == resolved_selection.get(subject_id):
                active_by_subject[subject_id] = option

        options_by_subject[subject_id] = option_list

    return options_by_subject, active_by_subject


def _compose_subject_context_text(context: Dict[str, Any]) -> str:
    lines: List[str] = []

    criteria = context.get("criteria") or []
    if criteria:
        lines.append("#### Criteria")
        for item in criteria:
            code = item.get("criterion_code") or "?"
            title = item.get("title") or "Untitled"
            description = (item.get("description") or "").strip()
            entry = f"- {code}: {title}"
            if description:
                entry += f" — {description}"
            lines.append(entry)

    practices = context.get("practices") or []
    if practices:
        lines.append("#### Practices")
        for item in practices:
            name = item.get("practice_name") or "Practice"
            description = (item.get("description") or "").strip()
            if description and len(description) > 180:
                description = description[:177].rstrip() + "…"
            criterion_id = item.get("criterion_id")
            if description:
                lines.append(f"- {name} (Criterion {criterion_id}): {description}")
            else:
                lines.append(f"- {name} (Criterion {criterion_id})")

    answers = (context.get("answers") or [])[:10]
    if answers:
        lines.append("#### Recent Scores")
        for item in answers:
            recorded = item.get("date_recorded")
            if recorded is None:
                recorded_text = "Unknown date"
            else:
                recorded_text = recorded.isoformat() if hasattr(recorded, "isoformat") else str(recorded)
            practice_name = item.get("practice_name") or "Practice"
            score = item.get("score")
            lines.append(f"- {recorded_text}: {practice_name} → {score}")

    return "\n".join(lines).strip()


@app.get("/", response_class=HTMLResponse)
async def index(
    request: Request,
    message: str | None = None,
    focus_question_id: str | None = None,
) -> HTMLResponse:
    group_param = request.query_params.get("groups")
    requested_selection = _parse_group_selection(group_param)

    questions, group_catalog, resolved_selection = get_daily_questions(requested_selection)
    summary = student_state.summary(questions)
    answers_by_question = summary["answers"]
    group_options, active_group_details = _build_group_options(
        group_catalog, resolved_selection, answers_by_question
    )
    group_selection_param = _serialize_group_selection(resolved_selection)

    subject_stats = {row["name"]: row for row in summary["subjects"]}
    context = {
        "request": request,
        "questions": questions,
        "question_lookup": _question_lookup(questions),
        "summary": summary,
        "subject_stats": subject_stats,
        "message": message,
        "focus_question_id": focus_question_id,
        "group_options": group_options,
        "active_group_details": active_group_details,
        "resolved_group_selection": resolved_selection,
        "group_selection_param": group_selection_param,
    }
    return templates.TemplateResponse("index.html", context)

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    message: str | None = None,
    focus_question_id: str | None = None,
) -> HTMLResponse:
    group_param = request.query_params.get("groups")
    requested_selection = _parse_group_selection(group_param)

    questions, group_catalog, resolved_selection = get_daily_questions(requested_selection)
    summary = student_state.summary(questions)
    answers_by_question = summary["answers"]
    group_options, active_group_details = _build_group_options(
        group_catalog, resolved_selection, answers_by_question
    )
    group_selection_param = _serialize_group_selection(resolved_selection)

    subject_stats = {row["name"]: row for row in summary["subjects"]}
    context = {
        "request": request,
        "questions": questions,
        "question_lookup": _question_lookup(questions),
        "summary": summary,
        "subject_stats": subject_stats,
        "message": message,
        "focus_question_id": focus_question_id,
        "group_options": group_options,
        "active_group_details": active_group_details,
        "resolved_group_selection": resolved_selection,
        "group_selection_param": group_selection_param,
    }
    return templates.TemplateResponse("dashboard.html", context)


@app.post("/generate-subject-practices")
async def generate_subject_practices(
    request: Request,
    subject_id: int = Form(...),
    groups: str = Form(""),
) -> RedirectResponse:
    try:
        focus_practice_id, _, group_key, group_label = create_practices_for_subject(subject_id)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(error)
        ) from error
    except SQLAlchemyError as error:
        logger.exception("Database error while generating practices for subject %s", subject_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "Unable to generate a practice set right now.",
                "error": str(error),
            },
        ) from error

    focus_question_id = (
        f"practice-{focus_practice_id}" if focus_practice_id is not None else None
    )
    message = "Subject practice set generated. Give it a try!"

    selection = _parse_group_selection(groups)
    if group_key:
        selection[subject_id] = group_key

    try:
        questions, _, resolved_selection = get_daily_questions(selection)
    except Exception:  # pragma: no cover - defensive guard for runtime load issues
        logger.exception("Unable to refresh practice list after generation")
        questions = []
        resolved_selection = selection

    serialized_groups = _serialize_group_selection(resolved_selection)

    if focus_question_id is None:
        for practice in questions:
            if getattr(practice, "subject_id", None) == subject_id:
                focus_question_id = practice.response_key
                break

    headers = {key.lower(): value for key, value in request.headers.items()}
    wants_json = "xmlhttprequest" in headers.get("x-requested-with", "").lower() or (
        "application/json" in headers.get("accept", "")
    )

    base_redirect = request.url_for("dashboard")
    query_params: dict[str, str] = {}
    if message:
        query_params["message"] = message
    if focus_question_id:
        query_params["focus_question_id"] = focus_question_id
    if serialized_groups:
        query_params["groups"] = serialized_groups

    redirect_url = (
        f"{base_redirect}?{urlencode(query_params)}" if query_params else base_redirect
    )

    if wants_json:
        return JSONResponse(
            {
                "message": message,
                "focus_question_id": focus_question_id,
                "focus_practice_id": focus_practice_id,
                "subject_id": subject_id,
                "redirect_url": redirect_url,
                "groups": serialized_groups,
                "group_label": group_label,
            }
        )

    return RedirectResponse(redirect_url, status_code=status.HTTP_303_SEE_OTHER)


@app.post("/switch-group")
async def switch_group(
    request: Request,
    subject_id: int = Form(...),
    group_key: str = Form(...),
    groups: str = Form(""),
) -> RedirectResponse:
    selection = _parse_group_selection(groups)
    if group_key:
        selection[subject_id] = group_key
    else:
        selection.pop(subject_id, None)
    try:
        questions, _, resolved_selection = get_daily_questions(selection)
    except Exception:  # pragma: no cover - defensive guard
        logger.exception("Unable to switch practice group")
        questions = []
        resolved_selection = selection
    serialized_groups = _serialize_group_selection(resolved_selection)

    focus_question_id = None
    for practice in questions:
        if getattr(practice, "subject_id", None) == subject_id:
            focus_question_id = practice.response_key
            break

    base_redirect = request.url_for("dashboard")
    query_params: dict[str, str] = {}
    if serialized_groups:
        query_params["groups"] = serialized_groups
    if focus_question_id:
        query_params["focus_question_id"] = focus_question_id

    redirect_url = (
        f"{base_redirect}?{urlencode(query_params)}" if query_params else base_redirect
    )

    return RedirectResponse(redirect_url, status_code=status.HTTP_303_SEE_OTHER)


@app.post("/submit")
async def submit_answer(
    request: Request,
    question_id: str = Form(...),
    answer: str = Form(""),
    groups: str = Form(""),
) -> RedirectResponse:
    selection = _parse_group_selection(groups)
    questions, _, resolved_selection = get_daily_questions(selection)
    question_lookup = _question_lookup(questions)
    question = question_lookup.get(question_id)
    if not question:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")

    record = student_state.submit_answer(question, answer)

    message = "Great job! That's correct." if record.correct else "Not yet. Review the concept and try again."
    base_redirect = request.url_for("dashboard")
    query_params: dict[str, str] = {
        "message": message,
        "focus_question_id": question_id,
    }
    serialized_groups = _serialize_group_selection(resolved_selection)
    if serialized_groups:
        query_params["groups"] = serialized_groups

    redirect_url = f"{base_redirect}?{urlencode(query_params)}"
    return RedirectResponse(redirect_url, status_code=status.HTTP_303_SEE_OTHER)


@app.post("/check-answer")
async def check_answer(
    question_id: str = Form(...),
    answer: str = Form(""),
    groups: str = Form(""),
) -> JSONResponse:
    selection = _parse_group_selection(groups)
    questions, _, resolved_selection = get_daily_questions(selection)
    question_lookup = _question_lookup(questions)
    question = question_lookup.get(question_id)
    if not question:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")

    has_practice = getattr(question, "has_practice", False)
    if not has_practice:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Practice question is not available for this criterion.",
                "question_id": question_id,
            },
        )

    subject_id = getattr(question, "subject_id", None)
    context_text = ""
    if subject_id is not None:
        try:
            subject_context = get_subject_evaluation_context(subject_id)
            context_text = _compose_subject_context_text(subject_context)
        except Exception:  # pragma: no cover - defensive guard for context lookup
            logger.exception("Unable to assemble subject context for question %s", question_id)
            context_text = ""

    max_level_source = getattr(question, "max_level", None)
    points_source = getattr(question, "points", None)

    try:
        max_level = int(max_level_source) if max_level_source is not None else None
    except (TypeError, ValueError):
        max_level = None

    if max_level is None or max_level <= 0:
        try:
            max_level = int(points_source) if points_source is not None else None
        except (TypeError, ValueError):
            max_level = None

    if max_level is None or max_level <= 0:
        max_level = 8

    original_description = getattr(question, "practice_description", None)
    appended_description = None
    if context_text:
        base_description = original_description
        if base_description is None:
            base_description = getattr(question, "description", "") or ""
        appended_description = f"{base_description}\n\n### Subject Context\n{context_text}".strip()
        question.practice_description = appended_description

    try:
        evaluation = evaluate_answer(question, answer, max_score=max_level)
    except RuntimeError as error:
        logger.exception("Evaluation failed for question %s", question_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "message": "Unable to evaluate the answer right now.",
                "error": str(error),
            },
        ) from error
    finally:
        if appended_description is not None:
            if original_description is not None:
                question.practice_description = original_description
            else:
                try:
                    delattr(question, "practice_description")
                except AttributeError:
                    pass

    score_value = int(evaluation.get("score", 0) or 0)
    practice_db_id = getattr(question, "practice_id", None) or getattr(question, "id", None)
    criterion_id = getattr(question, "criterion_id", None)
    if practice_db_id is None or subject_id is None or criterion_id is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "Practice metadata is incomplete; cannot record evaluation.",
                "question_id": question_id,
            },
        )

    record_date = date.today()

    try:
        log_practice_answer(
            practice_id=practice_db_id,
            subject_id=subject_id,
            criterion_id=criterion_id,
            score=score_value,
            recorded_on=record_date,
        )
    except Exception as exc:  # pragma: no cover - defensive guard for persistence failures
        logger.exception("Failed to log answer for practice %s", practice_db_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "message": "Unable to record the answer right now.",
                "error": str(exc),
            },
        ) from exc

    question.last_score = score_value
    question.last_recorded_on = record_date

    record = student_state.record_evaluation(question, answer, evaluation)

    serialized_groups = _serialize_group_selection(resolved_selection)

    payload = {
        "record": {
            "question_id": record.question_id,
            "score": record.raw_score,
            "max_score": record.raw_max_score or max_level,
            "explanation": record.evaluation_explanation,
            "faults": list(record.evaluation_faults),
            "improvement": record.improvement_tip,
            "correct": record.correct,
            "status_label": record.status_label,
            "points_awarded": record.points_awarded,
            "points_possible": record.points_possible,
        },
        "groups": serialized_groups,
    }

    return JSONResponse(payload)
