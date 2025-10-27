from __future__ import annotations

import json
import logging
import random
import re
from textwrap import dedent
from typing import Any, Dict, Iterable, List, Mapping, Sequence
from uuid import uuid4

from dotenv import find_dotenv, load_dotenv

from app.models import Practice
from app.wikisource import (
    gather_wikisource_materials, 
    normalize_reading_materials, 
    fetch_wikisource_page,
    extract_article_links,
    is_wikisource_article_url,
    is_wikisource_search_url,
)

logger = logging.getLogger('uvicorn.error')

# Load variables from a local .env if present, but allow environment values to win.
load_dotenv(find_dotenv(usecwd=True) or "", override=False)

try:
    from openai import OpenAI

    from app.settings import settings

    _openai_client = (
        OpenAI(api_key=settings.openai_api_key)
        if getattr(settings, "openai_api_key", None)
        else None
    )
    _openai_model = getattr(settings, "openai_model", "gpt-4o-mini")
except Exception:  # pragma: no cover - guard against optional dependency failures
    _openai_client = None
    _openai_model = "gpt-4o-mini"


def _call_chat_completion(
    messages: List[Dict[str, str]],
    *,
    temperature: float,
    error_message: str,
) -> str:
    if _openai_client is None:
        raise RuntimeError("OpenAI client is not configured.")

    try:
        response = _openai_client.chat.completions.create(
            model=_openai_model,
            messages=messages,
            temperature=temperature,
        )
    except Exception as exc:  # pragma: no cover - surface API issues at call site
        raise RuntimeError(error_message) from exc

    if not response.choices:
        raise RuntimeError(error_message)

    content = response.choices[0].message.content or ""
    content = content.strip()
    if not content:
        raise RuntimeError(error_message)

    return content


def _parse_json_blob(raw: str, *, error_message: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        lines = raw.strip().splitlines()
        if len(lines) >= 2 and lines[0].startswith("```") and lines[-1].startswith("```"):
            inner = "\n".join(lines[1:-1]).strip()
            try:
                return json.loads(inner)
            except json.JSONDecodeError as exc:
                raise RuntimeError(error_message) from exc

        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and start < end:
            snippet = raw[start : end + 1]
            try:
                return json.loads(snippet)
            except json.JSONDecodeError as exc:
                raise RuntimeError(error_message) from exc

        raise RuntimeError(error_message)


def _build_preparation_prompt(subject: Mapping[str, Any], criteria: Iterable[Mapping[str, Any]]) -> str:
    subject_name = subject.get("name") or "Subject"
    grade_level = subject.get("grade_level")
    subject_type = subject.get("type") or "MYP"

    criteria_lines: List[str] = []
    for item in criteria:
        code = item.get("criterion_code") or "Performance"
        title = item.get("title") or "Subject Skills"
        description = (item.get("description") or "").strip()
        identifier = item.get("id")
        if identifier is not None:
            criteria_lines.append(f"- {identifier}: {code} — {title}")
        else:
            criteria_lines.append(f"- {code} — {title}")
        if description:
            criteria_lines.append(f"  Summary: {description}")

    criteria_block = "\n".join(criteria_lines) if criteria_lines else "- Performance — Subject Skills"

    prompt = dedent(
        f"""
        You are an IB teacher planning a cohesive short practice sequence.
        First, prepare the questions and list any reading materials you will need.
        Reading materials must come from Wikisource search results only (English or Chinese portals).
        Search for esteemed titles that align with the subject and criteria.
        Detect language from the subject type (e.g., Chinese for 'MYP Chinese Language and Literature').

        Provide strict JSON (no code fences, no commentary) shaped as:
        {{
            "questions_topic": "<central theme for the practice set>",
            "rationale": "<why this topic fits the subject>",
            "task_sketches": [
                {{
                    "criterion_id": <integer id from the list below>,
                    "criterion_code": "<criterion code>",
                    "focus": "<what the student will do, in subjct-language",
                    "needs_reading": <true | false>,
                    "notes": "<extra planning details>"
                }}
            ],
            "reading_materials": [
                {{
                    "label": "<short descriptor>",
                    "search_uri": "https://<language>.wikisource.org/w/index.php?search=intitle%3A<title of work>",
                    "language": "<language code such as en or zh-hans>"
                }}
            ]
        }}
        Rules:
        - Only include search URIs that belong to Wikisource.
        - Search for specific works that best match the subject and criteria by its title.
        - Use the language implied by the subject type (e.g., Chinese for 'MYP Chinese Language and Literature').
        - Keep arrays concise (<= 4 entries each) and omit reading_materials if none are needed.

        # Subject Profile
        Name: {subject_name}
        Programme: {subject_type}
        Grade Level: {grade_level if grade_level is not None else 'MYP'}

        # Criteria to cover
        {criteria_block}
        """
    ).strip()

    return prompt


def _build_generation_prompt(
    subject: Mapping[str, Any],
    criteria: Iterable[Mapping[str, Any]],
    planning_summary: Mapping[str, Any],
    material_bundle: Sequence[Mapping[str, Any]],
) -> str:
    subject_name = subject.get("name") or "Subject"
    grade_level = subject.get("grade_level")
    subject_type = subject.get("type") or "MYP"

    criteria_lines: List[str] = []
    for item in criteria:
        code = item.get("criterion_code") or "Performance"
        title = item.get("title") or "Subject Skills"
        description = (item.get("description") or "").strip()
        criteria_lines.append(f"- {item['id']}: {code} — {title}")
        if description:
            criteria_lines.append(f"  Summary: {description}")

    criteria_block = "\n".join(criteria_lines) if criteria_lines else "- Performance — Subject Skills"
    research_context = {
        "plan": planning_summary,
        "materials": material_bundle,
    }
    research_json = json.dumps(research_context, indent=2, ensure_ascii=False)

    prompt = dedent(
        f"""
        You have planned the practice sequence and retrieved Wikisource source material. Use everything collected below to craft questions that cover each criterion.

        # Research Snapshot
        {research_json}

        # Subject Context
        Name: {subject_name}
        Programme: {subject_type}
        Grade Level: {grade_level if grade_level is not None else 'MYP'}

        # Criteria identifiers
        {criteria_block}

        Create a sequence where each criterion builds on the evidence gathered in earlier tasks so the student works through a coherent mini-project. Every task must stand alone: include a short reading or data excerpt so the student never needs to source material independently. The work should be completable in 20 minutes or less and must avoid any request for drawings, diagrams, or other images.
        Do not include reading material unless explicitly requested in the task.
        - If the material bundle mismatches the planned reading_materials, return an error message.

        Otherwise, Return STRICT JSON with this shape:
        {{
          "subject_brief": "<short narrative that links the full set of tasks>",
          "practices": [
            {{
              "criterion_id": <integer id from the list above>,
              "criterion_code": "<criterion code>",
              "practice_name": "<short motivating title>",
              "task_description": "<detailed task description excluding reading material>",
              "reading_material": {{
                "content": "<empty or the full text of the material the task asks the student to reference>",
                "content_uri": "<empty or the Wikisource URL of the material>",
                "title": "<empty or the title of the material>",
                "metadata": <empty or {{
                    "language": "<language code>", 
                    "search_uri": "<Wikisource search URI used to find the material>"
                }}>
              }}
              "practice_prompt": "<concise task description referencing the task description and reading material>",
              "guidelines": ["<brief guideline or reminder>", "..."],
              "time_goal_minutes": 20,
              "expected_response": "<what a strong response should demonstrate>"
            }}
          ]
        }}

        Requirements:
        - Maintain the order of criteria so the tasks naturally cascade.
        - Do not include reading material unless the task explicitly requires it.
        - `reading_material` must contain sanitized text pulled directly from the Wikisource content pages provided in the materials bundle.
        - Be specific and avoid generic tasks; avoid 'some', 'a', or 'any' but clear 'what', 'which', or 'who'.
        - Keep language crisp (CEFR B2) and limit each prompt to the essentials.
        - Offer up to three short guidelines that help the student focus without revealing the full answer.
        - Never request drawings, sketches, diagrams, or other visual artefacts.
        - Avoid spoilers or full model answers; focus on skills to demonstrate.
        """
    ).strip()

    return prompt

class NormalizedMaterial(Mapping[str, str]):
    uri: str
    label: str
    title: str
    display_uri: str

class MaterialBundleEntry(Mapping[str, Any]):
    title: str
    label: str
    uri: str
    sanitized_text: str

def _compose_practice_description(entry: Mapping[str, Any]) -> str:
    """
    entry metadata schema:
    {
        "uri": article_url,
        "label": label or title,
        "results": [
            {
                "title": title,
                "root_title": root_title,
                "content_url": article_url,
                "sanitized_text": sanitized_text,
            }
        ],
    }
    """
    sections: List[str] = []

    task_description = str(entry.get("task_description", "") or "").strip()

    reading_material = entry.get("reading_material", "") or {}
    if reading_material.get("content"):
        sections.append(f"### Reading Material / {reading_material.get('title', '')}\n")
        sections.append(f"{reading_material.get('content', '').strip()}")
        sections.append(f"\n> source: [{reading_material.get('title', '')}]({reading_material.get('content_uri', '').strip()})")
        
        sections.append("\n---\n")
    if task_description:
        sections.append(f"### Instructions\n{task_description}")

    prompt_body = str(entry.get("practice_prompt", "") or "").strip()
    if prompt_body:
        sections.append(f"### Task\n{prompt_body}")

    guidelines_raw = entry.get("guidelines")
    guidelines: List[str] = []
    if isinstance(guidelines_raw, (list, tuple)):
        guidelines = [
            str(item).strip()
            for item in guidelines_raw
            if str(item).strip()
        ][:3]
    if guidelines:
        tips = "\n".join(f"- {tip}" for tip in guidelines)
        sections.append(f"### Keep In Mind\n{tips}")

    expected_response = str(entry.get("expected_response", "") or "").strip()
    if expected_response:
        sections.append(f"### Show This\n{expected_response}")

    description = "\n\n".join(section for section in sections if section).strip()
    return description or prompt_body

def _build_spider_prompt(
    norm_url: str,
    norm_label: str,
    norm_title: str,
    rawhtml: str,
    links: List[str],
    planning_payload: Dict | None = None,
    bread_crumbs: List[str] = [],
) -> str:
    prompt: str = f"""
        You are an IB school teacher looking for content of {norm_title} for {norm_label} from Wikisource pages.
        Which will be used to create a practice set for this planning context:
        {planning_payload if planning_payload is not None else ''}
    """

    if is_wikisource_search_url(norm_url) and len(links) == 0:
        raise RuntimeError("Wikisource search URL returned no article links.")
    

    if (len(links) >= 5 or is_wikisource_search_url(norm_url)):
        logger.info("Wikisource page appears to be a collection (more than 5 links).")

        prompt += dedent(
            f"""
            Given the collection, indecate which links to follow to reach the main article.
            Return STRICT JSON shaped as:
            {{
                "traverse": {{
                    "uri": "<URL to follow to reach the main article>",
                    "title": "<title of the target article>",
                    "label": "<descriptor of the search target>"
                }}
            }}

            Rules:
            - target audiance is students aged 11-16.
            - do not attempt to extract text; instead, provide the link to the main article.
            - do not make up any links, use what is in the list strictly.
            - choose the most relevant one based on the label provided.
            - always prefer sublinks that start with the URL of the current page.

            # Wikisource Page links collected
            {links}

            # Traverse History
            {', '.join(bread_crumbs) if bread_crumbs else 'No prior traversals.'}

            """
        ).strip()
    else:
        prompt += dedent(
            f"""
            Given the search URI, locate and extract the main article text content.

            Return STRICT JSON shaped as:
            {{
            "result": 
                {{
                "title": "<title of the work>",
                "label": "<root title if part of a collection>",
                "uri": "<direct Wikisource URL of the article>",
                "sanitized_text": "<cleaned text content of the article>"
                }},
            }} 

            Rules:
            - target audiance is students aged 11-16.
            - sanitize the text to remove any wiki markup, navigation elements, or unrelated content.
            - focus on the main body of the article only.

            # Wikisource Page HTML
            {rawhtml}
            """
        ).strip()
    return prompt

def _generate_crawled_content(
    normalize_reading_material: Mapping[str, Any],
    planning_payload: Dict | None = None,
    bread_crumbs: List[str] = [],
) -> Mapping[str, Any]:
    logger.info("Crawling Wikisource content for: %s", normalize_reading_material.get("uri", ""))
    logger.info("[#]Crawl depth: %d", len(bread_crumbs) if bread_crumbs is not None else 0)

    if bread_crumbs and len(bread_crumbs) > 8:
        raise RuntimeError("Exceeded maximum crawl depth for Wikisource content.")

    norm_label = normalize_reading_material.get("label", "").strip()
    norm_url = normalize_reading_material.get("uri", "").strip()
    norm_title = normalize_reading_material.get("title", "").strip()
    
    rawhtml = fetch_wikisource_page(norm_url)
    links = extract_article_links(rawhtml, norm_url)

    # break the loop by excluding any links already traversed
    links_sanitized = [link for link in links if link != norm_url and link not in bread_crumbs]
    logger.info("Wikisource links extracted: %d / %d", len(links_sanitized), len(links))
    links_excluded = [link for link in links if link == norm_url or link in bread_crumbs]
    if len(links_excluded) > 0:
        logger.warning("excluded links: %s", links_excluded)
    links = links_sanitized

    # if any links start with norm_url, norm_url must be a collection page and the main article is linked within it
    sublinks = [link for link in links if link.startswith(norm_url) and link != norm_url]
    if len(sublinks) > 0:
        logger.info("Wikisource sublinks detected: %d", len(sublinks))
        links = sublinks # focus on the sub links
    
    # if links list to large, sample it
    if (len(links) > 19):
        links = random.sample(links, 6)

    prompt = _build_spider_prompt(norm_url, norm_label, norm_title, rawhtml, links, planning_payload=planning_payload)
    response = _call_chat_completion(
        [
            {
                "role": "system",
                "content": "You are a precise web spider extracting Wikisource article content. Respond only with JSON using the requested schema.",
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
        error_message="Unable to crawl Wikisource page with OpenAI.",
    )
    parsed = _parse_json_blob(
        response,
        error_message="Unable to parse crawled Wikisource content from OpenAI.",
    )


    if not isinstance(parsed, Mapping):
        raise RuntimeError("OpenAI did not return valid crawled content data.")

    if parsed.get("result") and isinstance(parsed.get("result"), Mapping):
        return parsed["result"]
    elif parsed.get("traverse") and isinstance(parsed.get("traverse"), Mapping):
        traverse = parsed["traverse"]
        next_url = traverse.get("uri", "").strip()
        if next_url not in links:
            logger.error("Provided links: %s", links)
            raise RuntimeError("Piece of shit OpenAI made it up again: %s" % next_url)
        if next_url in bread_crumbs:
            logger.error("Provided links: %s", links)
            logger.error("Detected crawl loop: %s", bread_crumbs + [next_url])
            raise RuntimeError("Detected crawl loop in Wikisource content.")
        bread_crumbs.append(next_url)
        return _generate_crawled_content(traverse, planning_payload=planning_payload, bread_crumbs=bread_crumbs)
    else:
        raise RuntimeError("OpenAI did not return valid crawled content data.")
    

def generate_practices_for_subject(
    subject: Mapping[str, Any],
    criteria: List[Mapping[str, Any]],
) -> Dict[int, Dict[str, Any]]:
    if not criteria:
        raise ValueError("At least one criterion is required to generate practices.")

    ordered_criteria = sorted(
        criteria,
        key=lambda item: ((item.get("criterion_code") or "").upper(), item["id"]),
    )

    group_id = f"{subject.get('id')}-{uuid4().hex}"

    preparation_prompt = _build_preparation_prompt(subject, ordered_criteria)
    preparation_response = _call_chat_completion(
        [
            {
                "role": "system",
                "content": "You are a meticulous IB educator planning question sequences with Wikisource support. Respond only with JSON when instructed.",
            },
            {"role": "user", "content": preparation_prompt},
        ],
        temperature=0.1,
        error_message="Unable to prepare practice plan with OpenAI.",
    )
    preparation_summary = _parse_json_blob(
        preparation_response,
        error_message="Unable to parse practice plan from OpenAI.",
    )

    if isinstance(preparation_summary, Mapping):
        planning_payload: Dict[str, Any] = dict(preparation_summary)
    else:
        planning_payload = {"notes": preparation_summary}

    normalized_materials: List[NormalizedMaterial] = normalize_reading_materials(
        planning_payload.get("reading_materials")
        if isinstance(planning_payload, Mapping)
        else None
    )
    logger.info(normalized_materials)
    planning_payload["normalized_reading_materials"] = normalized_materials

    # material_bundle = gather_wikisource_materials(normalized_materials)
    material_bundle: List[MaterialBundleEntry] = []
    for norm in normalized_materials or []:
        try:
            crawled = _generate_crawled_content(norm)
            material_bundle.append(crawled)
        except Exception as exc:
            logger.warning("Failed to crawl Wikisource content for %s: %s", norm.get("uri", ""), exc)

    if (len(material_bundle) == 0) and planning_payload.get("reading_materials"):
        raise RuntimeError("Unable to retrieve any reading materials from Wikisource. %s" % normalized_materials)

    generation_prompt = _build_generation_prompt(
        subject,
        ordered_criteria,
        planning_payload,
        material_bundle,
    )
    generation_response = _call_chat_completion(
        [
            {
                "role": "system",
                "content": "You are an IB teacher crafting cohesive, research-backed practice sequences. Respond only with JSON using the requested schema.",
            },
            {"role": "user", "content": generation_prompt},
        ],
        temperature=0.35,
        error_message="Unable to generate practice set with OpenAI.",
    )
    generated_payload = _parse_json_blob(
        generation_response,
        error_message="Unable to parse generated practice set from OpenAI.",
    )

    practices_payload = generated_payload.get("practices") if isinstance(generated_payload, dict) else None
    if not isinstance(practices_payload, list):
        raise RuntimeError("OpenAI practice set did not include any practices. %s" % generation_response)

    criteria_by_id = {item["id"]: item for item in ordered_criteria}
    criteria_by_code = {
        str(item.get("criterion_code", "") or "").strip().upper(): item
        for item in ordered_criteria
    }

    practices: Dict[int, Dict[str, Any]] = {}
    for entry in practices_payload:
        if not isinstance(entry, Mapping):
            continue

        raw_id = entry.get("criterion_id")
        target: Mapping[str, Any] | None = None
        if isinstance(raw_id, int):
            target = criteria_by_id.get(raw_id)

        if target is None:
            raw_code = str(entry.get("criterion_code", "") or "").strip().upper()
            if raw_code:
                target = criteria_by_code.get(raw_code)

        if target is None:
            continue

        practice_name = str(entry.get("practice_name", "") or "").strip()
        if not practice_name:
            code = target.get("criterion_code") or "Performance"
            practice_name = f"{subject.get('name', 'Subject')} Criterion {code} practice"

        description = _compose_practice_description(entry)

        description += ("\n\n---\n\n")

        if len(material_bundle) > 0:
            for result in material_bundle:
                result_title = result.get("title", "").strip()
                result_url = result.get("uri", "").strip()
                description += (f"[related]({result_url}) - {result_title} / {result.get('label', '').strip()}")
        else:
            description += ('[no material_bundle available]')
        if isinstance(normalized_materials, list):
            description += ("\n - Normalized Materials")
            for norm in normalized_materials:
                description += (f"\n    - {norm.get('display_uri', '').strip()}")
                norm_label = norm.get("label", "").strip()
                norm_url = norm.get("uri", "").strip()
                if norm_label and norm_url:
                    description += (f"[normalized search]({norm_url}) - {norm_label}")
        else:
            description += ('[no normalized_materials available]')
        practices[target["id"]] = {
            "subject_id": subject.get("id"),
            "criterion_id": target.get("id"),
            "practice_name": practice_name,
            "description": description or None,
            "generation_group": group_id,
            "generation_label": None,
        }

    if not practices:
        raise RuntimeError("OpenAI did not return any usable practices for the subject.")

    return practices


def evaluate_answer(
    practice: Practice,
    student_answer: str,
    *,
    max_score: int,
) -> Dict[str, Any]:
    if _openai_client is None:
        raise RuntimeError("OpenAI client is not configured.")

    trimmed_answer = student_answer.strip() or "[No answer provided]"
    prompt_body = getattr(practice, "practice_description", None) or getattr(
        practice, "description", None
    )
    practice_prompt = (prompt_body or "No practice description available.").strip()
    subject_name = getattr(practice, "subject_name", None) or "Subject"
    criterion_code = getattr(practice, "criterion_code", None) or ""
    criterion_title = getattr(practice, "criterion_title", None) or ""

    system_message = dedent(
        """
        You are an IB school teacher who evaluates student responses. Grade fairly, explain succinctly, and never supply copyable full answers or solutions.
        Always respond with pure JSON and no code fences.
        """
    ).strip()

    user_prompt = dedent(
        f"""
        Assess the student's response to the practice question.

        # Context
        Subject: {subject_name}
        Criterion: {criterion_code} {criterion_title}
        Maximum score: {max_score}

        # Practice prompt
        {practice_prompt}

        # Student answer
        {trimmed_answer}

        Respond with strict JSON using this schema:
        {{
          "score": <integer between 0 and {max_score}>,
          "explanation": "<1-2 sentences explaining the score in high-level terms>",
          "faults": ["<concise issue>", ...],
          "improvement": "<one actionable improvement tip that avoids revealing the full answer or copyable wording>"
        }}

        Keep guidance high-level. Do not provide direct solutions, full example responses, or detailed wording that the student could reuse verbatim.
        """
    ).strip()

    try:
        response = _openai_client.chat.completions.create(
            model=_openai_model,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
        )
    except Exception as exc:  # pragma: no cover - surface API issues at call site
        raise RuntimeError("Unable to evaluate answer with OpenAI.") from exc

    if not response.choices:
        raise RuntimeError("OpenAI response did not include evaluation content.")

    message_content = response.choices[0].message.content or ""
    message_content = message_content.strip()

    if not message_content:
        raise RuntimeError("OpenAI response did not include evaluation content.")

    parsed: Dict[str, Any]
    try:
        parsed = json.loads(message_content)
    except json.JSONDecodeError:
        fenced = message_content.splitlines()
        if fenced and fenced[0].startswith("```") and fenced[-1].startswith("```"):
            inner = "\n".join(fenced[1:-1]).strip()
            parsed = json.loads(inner)
        else:
            raise RuntimeError("OpenAI evaluation response was not valid JSON.")

    faults_raw: List[Any] = list(parsed.get("faults") or [])
    faults: List[str] = [str(item).strip() for item in faults_raw if str(item).strip()]

    try:
        score = int(parsed.get("score", 0))
    except (TypeError, ValueError):
        score = 0

    score = max(0, min(score, max_score))
    explanation = str(parsed.get("explanation", "")).strip()
    improvement = str(parsed.get("improvement", "")).strip()

    return {
        "score": score,
        "max_score": max_score,
        "explanation": explanation,
        "faults": faults,
        "improvement": improvement,
    }
