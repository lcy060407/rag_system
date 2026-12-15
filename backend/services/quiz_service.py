from __future__ import annotations

import json
import logging
import os
import re
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any

from fastapi import HTTPException

from backend.config import as_bool
from backend.core.ids import safe_document_id
from backend.core.text import response_content_to_text
from backend.schemas import (
    ConversationMessage,
    ImageAssetPublic,
    QuizChoice,
    QuizGenerateRequest,
    QuizQuestion,
    QuizQuestionResult,
    QuizSession,
    QuizSubmitAnswer,
    QuizSubmitRequest,
    QuizSubmitResponse,
    WrongQuestion,
)
from backend.services.conversation_service import (
    list_conversations,
    list_messages,
    read_conversation,
)
from backend.services.profile_service import get_profile
from backend.storage.sqlite import metadata_connection
from backend.prompts.templates import (
    SUBJECTIVE_GRADING_PROMPT,
    VALID_QUIZ_TYPES,
    build_quiz_prompt,
)


logger = logging.getLogger("api_server.quiz")

CHOICE_IDS = ("A", "B", "C", "D")
MESSAGE_ID_PATTERN = re.compile(r"\bmsg_[A-Za-z0-9._:-]+\b")
QUIZ_MEMORY_TYPES = {
    "knowledge_gap",
    "learning_gap",
    "concept_gap",
    "mistake",
    "wrong_question",
}
META_STUDY_TERMS = (
    "用户明确要求",
    "用户要求",
    "生成 quiz",
    "生成quiz",
    "quizs",
    "题目数量",
    "自定义设置",
    "answer-depth",
    "memory type",
    "记忆类型",
    "用户行为",
    "操作习惯",
    "界面设置",
    "候选记忆",
    "审核记忆",
    "证据消息",
    "来源对话",
)
STRONG_META_STUDY_TERMS = (
    "用户明确要求",
    "用户指令",
    "用户行为",
    "自定义设置",
    "answer-depth",
    "memory id",
    "记忆类型",
    "workflow_preference",
    "custom_depth",
    "重复出现",
    "题目数量",
)


@dataclass(frozen=True)
class QuizSource:
    id: str
    role: str
    content: str
    status: str = "sent"
    related_images: tuple[ImageAssetPublic, ...] = ()


async def generate_quiz(payload: QuizGenerateRequest) -> QuizSession:
    count = _quiz_count(payload.count)
    question_types = _normalize_question_types(payload.question_types)
    difficulty = _normalize_difficulty(payload.difficulty)
    if len(question_types) > count:
        raise HTTPException(status_code=422, detail="所选题型数不能超过题目数量。")
    sources, title, source_conversation_id = _resolve_quiz_sources(payload)
    if not sources:
        raise HTTPException(
            status_code=400,
            detail="还没有可用于出题的对话或记忆。请先完成问答，或在记忆审核中接受至少一条记忆。",
        )
    questions = await _generate_questions_with_llm(
        sources, count, question_types=question_types, difficulty=difficulty
    )
    questions = _attach_related_images_to_questions(questions, sources)
    questions = [_randomize_choices(question) for question in questions]
    profile_id = _profile_id()
    now = _utc_now()
    session = QuizSession(
        id=_new_id("quiz"),
        profile_id=profile_id,
        conversation_id=source_conversation_id,
        title=title,
        questions=questions,
        created_at=now,
    )
    with metadata_connection() as connection:
        connection.execute(
            """
            INSERT INTO quiz_sessions (
                id, profile_id, conversation_id, title, questions_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session.id,
                session.profile_id,
                session.conversation_id,
                session.title,
                _json_dumps([_model_dump(question) for question in session.questions]),
                session.created_at,
            ),
        )
    return session


async def submit_quiz(session_id: str, payload: QuizSubmitRequest) -> QuizSubmitResponse:
    session = read_quiz_session(session_id)
    answers_by_question = {
        answer.question_id: answer for answer in payload.answers
    }
    results: list[QuizQuestionResult] = []
    correct_count = 0
    subjective_score_sum = 0.0
    subjective_count = 0
    for question in session.questions:
        answer = answers_by_question.get(question.id)
        result = await _grade_answer(question, answer)
        results.append(result)
        if result.is_correct:
            correct_count += 1
        if result.score is not None:
            subjective_score_sum += result.score
            subjective_count += 1

    now = _utc_now()
    profile_id = _profile_id()
    with metadata_connection() as connection:
        connection.execute(
            """
            INSERT INTO quiz_attempts (
                id, quiz_session_id, profile_id, conversation_id, answers_json,
                correct_count, total_count, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_id("attempt"),
                session.id,
                profile_id,
                session.conversation_id,
                _json_dumps([_model_dump(answer) for answer in payload.answers]),
                correct_count,
                len(session.questions),
                now,
            ),
        )
        for result in results:
            if result.is_correct:
                continue
            if result.is_correct is None and (
                result.score is None or result.score >= 60
            ):
                continue  # 主观题 60 分以上不记入错题本
            question = result.question
            connection.execute(
                """
                INSERT INTO wrong_questions (
                    id, profile_id, quiz_session_id, conversation_id, question_id,
                    question_type, difficulty, knowledge_point,
                    prompt, choices_json, selected_choice_id, correct_choice_id,
                    text_answer, score, explanation, source_message_ids_json,
                    related_images_json, created_at, reviewed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    _new_id("wrong"),
                    profile_id,
                    session.id,
                    session.conversation_id,
                    question.id,
                    question.question_type,
                    question.difficulty,
                    question.knowledge_point,
                    question.prompt,
                    _json_dumps([_model_dump(choice) for choice in question.choices]),
                    result.selected_choice_id or "",
                    question.correct_choice_id,
                    result.text_answer or "",
                    result.score,
                    question.explanation,
                    _json_dumps(question.source_message_ids),
                    _json_dumps(
                        [
                            _model_dump(image, exclude_none=True)
                            for image in question.related_images
                        ]
                    ),
                    now,
                ),
            )

    return QuizSubmitResponse(
        session_id=session.id,
        correct_count=correct_count,
        total_count=len(session.questions),
        total_score=(
            round(subjective_score_sum / subjective_count, 1)
            if subjective_count
            else None
        ),
        results=results,
    )



def read_quiz_session(session_id: str) -> QuizSession:
    profile_id = _profile_id()
    with metadata_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM quiz_sessions
            WHERE id = ? AND profile_id = ?
            """,
            (_require_id(session_id, "Quiz session id"), profile_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="小测验不存在。")
    return _session_from_row(dict(row))


def list_wrong_questions(reviewed: bool | None = None) -> list[WrongQuestion]:
    profile_id = _profile_id()
    if reviewed is True:
        where = "profile_id = ? AND reviewed_at IS NOT NULL"
    elif reviewed is False:
        where = "profile_id = ? AND reviewed_at IS NULL"
    else:
        where = "profile_id = ?"
    with metadata_connection() as connection:
        rows = connection.execute(
            f"""
            SELECT * FROM wrong_questions
            WHERE {where}
            ORDER BY created_at DESC
            """,
            (profile_id,),
        ).fetchall()
    return [_wrong_question_from_row(dict(row)) for row in rows]


def mark_wrong_question_reviewed(wrong_question_id: str) -> WrongQuestion:
    wrong_question = read_wrong_question(wrong_question_id)
    with metadata_connection() as connection:
        connection.execute(
            """
            UPDATE wrong_questions
            SET reviewed_at = ?
            WHERE id = ? AND profile_id = ?
            """,
            (_utc_now(), wrong_question.id, wrong_question.profile_id),
        )
    return read_wrong_question(wrong_question.id)


def delete_wrong_question(wrong_question_id: str) -> None:
    wrong_question = read_wrong_question(wrong_question_id)
    with metadata_connection() as connection:
        connection.execute(
            """
            DELETE FROM wrong_questions
            WHERE id = ? AND profile_id = ?
            """,
            (wrong_question.id, wrong_question.profile_id),
        )


def read_wrong_question(wrong_question_id: str) -> WrongQuestion:
    profile_id = _profile_id()
    with metadata_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM wrong_questions
            WHERE id = ? AND profile_id = ?
            """,
            (_require_id(wrong_question_id, "Wrong question id"), profile_id),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="错题不存在。")
    return _wrong_question_from_row(dict(row))


def _resolve_quiz_sources(
    payload: QuizGenerateRequest,
) -> tuple[list[QuizSource], str, str]:
    conversation = None
    conversation_id = _optional_text(payload.conversation_id)
    document_ids = _normalize_document_ids(payload.document_ids)

    if conversation_id:
        try:
            conversation = read_conversation(conversation_id)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        if conversation:
            if not document_ids:
                document_ids = conversation.document_ids
            messages = _learning_answer_sources(list_messages(conversation.id))
            if messages:
                return (
                    messages,
                    f"{conversation.title} 的学习复习小测验",
                    conversation.id,
                )

    quiz_sources, quiz_conversation_id = _quiz_record_sources(
        document_ids=document_ids,
        conversation_id=conversation_id,
        limit=12,
    )
    recent_sources, recent_conversation_id = _recent_learning_sources(
        document_ids=document_ids,
        exclude_conversation_id=conversation.id if conversation else conversation_id,
        limit=12,
    )
    combined_history_sources = _dedupe_sources([*quiz_sources, *recent_sources])[:12]
    if combined_history_sources:
        return (
            combined_history_sources,
            "学习历史与小测记录复习",
            quiz_conversation_id
            or recent_conversation_id
            or conversation_id
            or "learning_history",
        )

    memory_sources = _memory_sources(
        document_ids=document_ids,
        conversation_id=conversation_id,
        limit=12,
    )
    if memory_sources:
        title = "记忆小测验"
        if conversation:
            title = f"{conversation.title} 的知识缺口小测验"
        return memory_sources, title, conversation_id or "memory"

    return [], "问题记忆小测验", conversation_id or "memory"


def _learning_answer_sources(
    messages: list[ConversationMessage],
    *,
    limit: int = 12,
) -> list[QuizSource]:
    sources: list[QuizSource] = []
    for message in messages:
        if message.status != "sent" or not message.content.strip():
            continue
        if message.role != "assistant":
            continue
        content = _study_content_from_assistant(message.content)
        if not content:
            continue
        sources.append(
            QuizSource(
                id=f"learn_{message.id}",
                role="assistant",
                content=f"历史学习记录：{content}",
                related_images=tuple(message.related_images),
            )
        )
    return sources[-max(1, limit) :]


def _quiz_record_sources(
    *,
    document_ids: list[str],
    conversation_id: str | None,
    limit: int,
) -> tuple[list[QuizSource], str | None]:
    profile_id = _profile_id()
    matching_conversation_ids = _matching_conversation_ids(document_ids)
    if conversation_id:
        matching_conversation_ids.add(conversation_id)
    where_parts = ["profile_id = ?"]
    params: list[Any] = [profile_id]
    if matching_conversation_ids:
        placeholders = ", ".join("?" for _item in matching_conversation_ids)
        where_parts.append(f"conversation_id IN ({placeholders})")
        params.extend(sorted(matching_conversation_ids))

    sources: list[tuple[str, QuizSource]] = []
    with metadata_connection() as connection:
        wrong_rows = connection.execute(
            f"""
            SELECT *
            FROM wrong_questions
            WHERE {" AND ".join(where_parts)}
            ORDER BY reviewed_at IS NOT NULL ASC, created_at DESC
            LIMIT 30
            """,
            params,
        ).fetchall()
        session_rows = connection.execute(
            f"""
            SELECT *
            FROM quiz_sessions
            WHERE {" AND ".join(where_parts)}
            ORDER BY created_at DESC
            LIMIT 20
            """,
            params,
        ).fetchall()

    first_conversation_id = None
    for row in wrong_rows:
        data = dict(row)
        content = _wrong_question_source_text(data)
        if not content:
            continue
        first_conversation_id = first_conversation_id or str(data["conversation_id"])
        sources.append(
            (
                str(data["created_at"]),
                QuizSource(
                    id=f"wrong_{data['id']}",
                    role="wrong_question",
                    content=content,
                    related_images=tuple(
                        _images_from_json(data.get("related_images_json"))
                    ),
                ),
            )
        )

    for row in session_rows:
        data = dict(row)
        created_at = str(data["created_at"])
        first_conversation_id = first_conversation_id or str(data["conversation_id"])
        for question in _questions_from_json(data.get("questions_json")):
            content = _quiz_question_source_text(question)
            if not content:
                continue
            sources.append(
                (
                    created_at,
                    QuizSource(
                        id=f"quiz_{data['id']}_{question.id}",
                        role="quiz_record",
                        content=content,
                        related_images=tuple(question.related_images),
                    ),
                )
            )

    sorted_sources = [
        source for _created_at, source in sorted(sources, key=lambda item: item[0], reverse=True)
    ]
    return sorted_sources[:limit], first_conversation_id


def _dedupe_sources(sources: list[QuizSource]) -> list[QuizSource]:
    result: list[QuizSource] = []
    seen_ids: set[str] = set()
    seen_content: set[str] = set()
    for source in sources:
        fingerprint = _clip(source.content, 160)
        if source.id in seen_ids or fingerprint in seen_content:
            continue
        seen_ids.add(source.id)
        seen_content.add(fingerprint)
        result.append(source)
    return result


def _recent_learning_sources(
    *,
    document_ids: list[str],
    exclude_conversation_id: str | None,
    limit: int,
) -> tuple[list[QuizSource], str | None]:
    excluded = _optional_text(exclude_conversation_id)
    sources: list[QuizSource] = []
    source_conversation_id = None
    for conversation in list_conversations()[:12]:
        if excluded and conversation.id == excluded:
            continue
        if document_ids and not _has_document_overlap(conversation.document_ids, document_ids):
            continue
        next_sources = _learning_answer_sources(list_messages(conversation.id), limit=limit)
        if not next_sources:
            continue
        if source_conversation_id is None:
            source_conversation_id = conversation.id
        sources.extend(next_sources)
        if len(sources) >= limit:
            break
    return sources[-limit:], source_conversation_id


def _matching_conversation_ids(document_ids: list[str]) -> set[str]:
    if not document_ids:
        return set()
    normalized_document_ids = {safe_document_id(str(item or "")) for item in document_ids}
    result: set[str] = set()
    for conversation in list_conversations():
        if _has_document_overlap(conversation.document_ids, list(normalized_document_ids)):
            result.add(conversation.id)
    return result


def _wrong_question_source_text(row: dict[str, Any]) -> str:
    prompt = _required_text(row.get("prompt"))
    if _is_template_question(prompt):
        return ""
    choices = _choices_from_json(row.get("choices_json"))
    correct_choice_id = _required_text(row.get("correct_choice_id"))
    selected_choice_id = _required_text(row.get("selected_choice_id"))
    explanation = _required_text(row.get("explanation"))
    correct_choice = next(
        (choice.text for choice in choices if choice.id == correct_choice_id),
        correct_choice_id,
    )
    selected_choice = next(
        (choice.text for choice in choices if choice.id == selected_choice_id),
        selected_choice_id,
    )
    text = (
        f"错题记录：{prompt}\n"
        f"用户错选：{selected_choice}\n"
        f"正确答案：{correct_choice}\n"
        f"解析：{explanation}"
    )
    if _is_meta_study_text(text):
        return ""
    return text


def _quiz_question_source_text(question: QuizQuestion) -> str:
    if _is_template_question(question.prompt):
        return ""
    correct_choice = next(
        (choice.text for choice in question.choices if choice.id == question.correct_choice_id),
        question.correct_choice_id,
    )
    text = (
        f"历史 quiz 记录：{question.prompt}\n"
        f"正确答案：{correct_choice}\n"
        f"解析：{question.explanation}"
    )
    if _is_meta_study_text(text):
        return ""
    return text


def _study_content_from_assistant(content: str) -> str:
    text = str(content or "").strip()
    if not text:
        return ""

    marker_positions = [
        position
        for position in (
            text.find("### 一"),
            text.find("## 一"),
            text.find("**Quiz 1"),
            text.find("Quiz 1"),
            text.find("**题目 1"),
            text.find("题目 1"),
        )
        if position >= 0
    ]
    for pattern in (
        r"(?m)^\s*#{1,4}\s*1[.、]",
        r"(?m)^\s*(?:\*\*)?Quiz\s*1",
        r"(?m)^\s*(?:\*\*)?题目\s*1",
        r"(?m)^\s*1[.、]\s*[^\d\s]",
    ):
        match = re.search(pattern, text)
        if match:
            marker_positions.append(match.start())
    if marker_positions:
        text = text[min(marker_positions) :]

    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _is_meta_line(stripped):
            continue
        lines.append(stripped)
    cleaned = "\n".join(lines)
    if len(re.findall(r"[\u4e00-\u9fff]", cleaned)) < 10:
        return ""
    if _is_meta_study_text(cleaned) and len(cleaned) < 260:
        return ""
    return cleaned


def _is_meta_line(line: str) -> bool:
    normalized = line.strip().lower()
    if normalized in {"---", "--"}:
        return True
    prefixes = (
        "根据用户",
        "用户要求",
        "严格遵循",
        "我们对",
        "以下是严格",
        "- 数量",
        "- 语言",
        "- 来源",
        "- 格式",
        "- 输出",
        "- 题目",
        "- 多文档",
        "- 每题",
        "- 每道题",
        "- 所有题",
        "- 图片",
        "- 不分类",
        "严格满足用户要求",
    )
    return any(line.startswith(prefix) for prefix in prefixes)


def _is_meta_study_text(text: str) -> bool:
    normalized = str(text or "").lower()
    if any(term.lower() in normalized for term in STRONG_META_STUDY_TERMS):
        return True
    hits = sum(1 for term in META_STUDY_TERMS if term.lower() in normalized)
    if hits >= 2:
        return True
    if "custom_depth" in normalized or "workflow_preference" in normalized:
        return True
    if "用户曾使用过" in normalized and "设置" in normalized:
        return True
    return False


def _has_document_overlap(left: list[str], right: list[str]) -> bool:
    left_ids = {safe_document_id(str(item or "")) for item in left}
    right_ids = {safe_document_id(str(item or "")) for item in right}
    return bool(left_ids & right_ids)


def _memory_sources(
    *,
    document_ids: list[str],
    conversation_id: str | None,
    limit: int,
) -> list[QuizSource]:
    profile_id = _profile_id()
    allowed_scopes = _allowed_scopes(document_ids, conversation_id)
    with metadata_connection() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM user_memories
            WHERE profile_id = ?
              AND status IN ('active', 'candidate')
              AND (expires_at IS NULL OR expires_at = '' OR expires_at > ?)
            ORDER BY
              CASE status WHEN 'active' THEN 0 ELSE 1 END,
              updated_at DESC
            LIMIT 50
            """,
            (profile_id, _utc_now()),
        ).fetchall()

    scored: list[tuple[int, str, QuizSource]] = []
    for row in rows:
        data = dict(row)
        memory_type = str(data.get("memory_type") or "")
        if memory_type not in QUIZ_MEMORY_TYPES:
            continue
        scope_type = str(data.get("scope_type") or "global")
        scope_id = str(data.get("scope_id") or "")
        scope = (scope_type, scope_id)
        status = str(data.get("status") or "candidate")
        is_scoped_match = scope in allowed_scopes
        is_global = scope_type == "global"
        if not is_scoped_match and not is_global:
            continue
        score = 0
        if status == "active":
            score += 20
        if is_scoped_match and not is_global:
            score += 12
        if is_global:
            score += 4
        if _string_list_from_json(data.get("evidence_message_ids_json")):
            score += 3
        source = QuizSource(
            id=f"mem_{data['id']}",
            role="memory",
            content=_memory_source_text(data),
        )
        scored.append((score, str(data.get("updated_at") or ""), source))

    return [source for _score, _updated_at, source in sorted(scored, reverse=True)[:limit]]


def _memory_source_text(row: dict[str, Any]) -> str:
    parts = [
        f"知识缺口：{row.get('value') or ''}",
    ]
    evidence = _optional_text(row.get("evidence"))
    if evidence:
        parts.append(f"证据：{evidence}")
    return "\n".join(parts)


async def _generate_questions_with_llm(
    sources: list[QuizSource],
    count: int,
    *,
    question_types: list[str] | None = None,
    difficulty: str = "mixed",
) -> list[QuizQuestion]:
    if not as_bool(os.getenv("ENABLE_LLM_QUIZ"), True):
        raise HTTPException(status_code=503, detail="模型出题服务未开启，未生成小测验。")
    from backend.rag.factory import build_model_functions

    types = question_types or ["single"]
    request_id = _new_id("quizgen")
    targets = {kind: count // len(types) + (index < count % len(types)) for index, kind in enumerate(types)}
    accepted: list[QuizQuestion] = []
    feedback = ""
    for attempt in range(1, 4):
        missing = {kind: total - sum(q.question_type == kind for q in accepted) for kind, total in targets.items()}
        missing = {kind: total for kind, total in missing.items() if total}
        needed = sum(missing.values())
        prompt = _quiz_prompt(sources, needed, list(missing), difficulty)
        prompt += "\n本次必须生成的题型及数量：" + json.dumps(missing, ensure_ascii=False)
        if accepted:
            prompt += "\n以下题目已通过校验，请勿重复，只补充剩余题目：" + json.dumps(
                [q.prompt for q in accepted], ensure_ascii=False,
            )
        try:
            llm_func, _vision_func = build_model_functions()
            raw = await llm_func(
                prompt + feedback,
                system_prompt="你是严谨的中文助教，只能根据给定学习材料生成练习题。必须返回合法 JSON。",
                temperature=0.2,
                response_format=_quiz_response_format(list(missing), list(_quiz_source_passages(sources)), needed),
                max_tokens=min(12000, 600 + needed * 900),
            )
        except Exception as exc:
            logger.exception("Quiz model call failed request=%s attempt=%s", request_id, attempt)
            raise HTTPException(status_code=503, detail=f"本地模型出题失败，请稍后重试。排查编号：{request_id}") from exc
        errors: list[str] = []
        try:
            parsed = _decode_quiz_json(response_content_to_text(raw))
            candidates = parsed.get("questions") if isinstance(parsed, dict) else None
            if not isinstance(candidates, list) or not candidates:
                raise ValueError(f"必须返回 {needed} 道题目")
            for candidate in candidates:
                try:
                    kind = candidate.get("question_type") if isinstance(candidate, dict) else None
                    if kind not in missing or missing[kind] == 0:
                        raise ValueError("题型数量不符合本次要求")
                    question = _questions_from_llm_text(
                        json.dumps({"questions": [candidate]}, ensure_ascii=False), count=1,
                        sources=sources[-12:], question_types=[kind], difficulty=difficulty,
                    )[0]
                    if any(SequenceMatcher(None, _question_key(question.prompt), _question_key(q.prompt)).ratio() >= 0.88 for q in accepted):
                        raise ValueError("题干与已经通过的题目重复")
                    accepted.append(question)
                    missing[kind] -= 1
                except ValueError as exc:
                    errors.append(str(exc))
            if len(accepted) == count:
                logger.info("Quiz generated request=%s questions=%s attempts=%s types=%s", request_id, count, attempt, types)
                return accepted
            errors.append(f"仍缺少题型及数量：{ {kind: total for kind, total in missing.items() if total} }")
        except ValueError as exc:
            errors.append(str(exc))
        logger.warning("Quiz output rejected request=%s attempt=%s accepted=%s/%s reason=%s", request_id, attempt, len(accepted), count, "; ".join(errors))
        feedback = "\n上次输出的问题：" + "; ".join(errors) + "。只补充本次要求的题目。"
    raise HTTPException(status_code=502, detail=f"暂时未能生成完整、可靠的小测验，未保存不完整题目。请稍后重试。排查编号：{request_id}")


def _quiz_response_format(types: list[str], evidence_ids: list[str], count: int) -> dict[str, Any]:
    variants = []
    string = {"type": "string"}
    strings = {"type": "array", "items": string}
    for kind in types:
        props = {
            "question_type": {"type": "string", "enum": [kind]},
            "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
            "knowledge_point": string, "prompt": string, "explanation": string,
            "source_evidence_ids": {"type": "array", "minItems": 1, "maxItems": 4,
                                    "items": {"type": "string", "enum": evidence_ids}},
        }
        if kind in {"single", "multi", "judge"}:
            props["choices"] = {"type": "array", "minItems": 2 if kind == "judge" else 4,
                "maxItems": 2 if kind == "judge" else 5, "items": {"type": "object",
                "properties": {"id": {"type": "string", "enum": list("ABCDE")}, "text": string},
                "required": ["id", "text"], "additionalProperties": False}}
            if kind == "multi":
                props["correct_choice_ids"] = {"type": "array", "minItems": 2, "maxItems": 5,
                    "items": {"type": "string", "enum": list("ABCDE")}}
            else:
                props["correct_choice_id"] = {"type": "string", "enum": list("AB" if kind == "judge" else "ABCDE")}
        elif kind == "fill":
            props["standard_answers"] = {**strings, "minItems": 1, "maxItems": 6}
        else:
            props["reference_answer"] = string
            props["scoring_points"] = {**strings, "minItems": 1, "maxItems": 8}
        variants.append({"type": "object", "properties": props, "required": list(props), "additionalProperties": False})
    schema = {"type": "object", "properties": {"questions": {"type": "array", "minItems": count,
        "maxItems": count, "items": {"anyOf": variants}}}, "required": ["questions"], "additionalProperties": False}
    return {"type": "json_schema", "json_schema": {"name": "quiz", "strict": True, "schema": schema}}


def _decode_quiz_json(text: str) -> Any:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    # Repair only literal backslashes in JSON strings; never invent answers or complete truncated JSON.
    latex_commands = set("begin beta bar bmatrix big bigg boldsymbol boxed binom bf frac forall right rho rangle rceil rfloor rm theta tau times text textbf textit textrm tfrac tan tanh to top triangle tilde tbinom nu nabla neq neg not notin underline underbrace underset upsilon".split())
    def repair_string(match: re.Match) -> str:
        token = match.group(0)
        result = []
        index = 0
        while index < len(token):
            char = token[index]
            if char == "\\" and index + 1 < len(token):
                following = token[index + 1]
                command = re.match(r"[A-Za-z]+", token[index + 1:])
                if following not in '\\"/bfnrtu' or (command and command.group(0) in latex_commands):
                    result.append("\\\\")
                    index += 1
                    continue
                result.append(token[index:index + 2])
                index += 2
                continue
            result.append(char)
            index += 1
        return "".join(result)
    cleaned = re.sub(r'"(?:\\.|[^"\\])*"', repair_string, cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式错误：{exc.msg}，行 {exc.lineno} 列 {exc.colno}") from exc


def _quiz_prompt(
    sources: list[QuizSource],
    count: int,
    question_types: list[str] | None = None,
    difficulty: str = "mixed",
) -> str:
    selected = sources[-12:]
    passages = _quiz_source_passages(selected)
    material = "\n\n".join(
        f"[{source.id}][{source.role}]\n" + "\n".join(
            f"[{key}] {text}" for key, (source_id, text) in passages.items()
            if source_id == source.id
        )
        for source in selected
    )
    return build_quiz_prompt(material, count, question_types, difficulty)


def _quiz_source_passages(sources: list[QuizSource]) -> dict[str, tuple[str, str]]:
    selected = sources[-12:]
    budget = 12000 // max(1, len(selected))
    passages: dict[str, tuple[str, str]] = {}
    for source in selected:
        for line in source.content[:budget].splitlines():
            if line.strip():
                passages[f"E{len(passages) + 1}"] = (source.id, line.strip())
    return passages


def _evidence_text(text: str) -> str:
    # Markdown emphasis and internal citation markers are presentation, not evidence.
    text = re.sub(r"\[\[(?:doc|chunk)[^\]]+\]\]", "", text)
    text = re.sub(r"(?m)^\s*(?:[-*+]|\d+[.)、])\s+", "", text)
    return "".join(text.replace("**", "").replace("`", "").split())


def _question_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def _questions_from_llm_text(
    text: str,
    *,
    count: int,
    sources: list[QuizSource],
    question_types: list[str],
    difficulty: str = "mixed",
) -> list[QuizQuestion]:
    parsed = _decode_quiz_json(text)
    raw_questions = parsed.get("questions") if isinstance(parsed, dict) else None
    if not isinstance(raw_questions, list) or len(raw_questions) != count:
        raise ValueError(f"必须恰好返回 {count} 道题目")
    source_map = {source.id: source.content for source in sources}
    passages = _quiz_source_passages(sources)
    questions: list[QuizQuestion] = []
    for index, raw_question in enumerate(raw_questions, 1):
        if not isinstance(raw_question, dict):
            raise ValueError(f"第 {index} 题结构无效")
        evidence_ids = raw_question.get("source_evidence_ids")
        if evidence_ids is not None:
            if not isinstance(evidence_ids, list) or not 1 <= len(evidence_ids) <= 4 or any(
                not isinstance(key, str) or key not in passages for key in evidence_ids
            ):
                raise ValueError(f"第 {index} 题必须选择所引用材料中真实存在的 1 至 4 个依据编号")
            raw_question = {**raw_question, "source_message_ids": list(dict.fromkeys(passages[key][0] for key in evidence_ids))}
        question = _normalize_question(raw_question, set(source_map))
        if not question:
            raise ValueError(f"第 {index} 题缺少有效题干、选项或答案")
        if raw_question.get("question_type") not in question_types:
            raise ValueError(f"第 {index} 题不属于所选题型")
        if difficulty != "mixed" and raw_question.get("difficulty") != difficulty:
            raise ValueError(f"第 {index} 题难度不符合要求")
        if not question.knowledge_point or not question.explanation:
            raise ValueError(f"第 {index} 题缺少知识点或解析")
        # Inspect raw strings before whitespace normalization hides JSON's \t / \b escapes.
        rendered_parts = [raw_question.get(key) for key in ("prompt", "explanation", "reference_answer")]
        for key in ("standard_answers", "scoring_points"):
            if isinstance(raw_question.get(key), list):
                rendered_parts.extend(raw_question[key])
        if isinstance(raw_question.get("choices"), list):
            rendered_parts.extend(choice.get("text") for choice in raw_question["choices"] if isinstance(choice, dict))
        rendered_text = " ".join(part for part in rendered_parts if isinstance(part, str))
        if re.search(r"[\x00-\x09\x0b-\x1f]", rendered_text):
            raise ValueError(f"第 {index} 题包含异常控制字符，请正确转义 LaTeX 反斜杠")
        # Passage identifiers belong to provenance, not the displayed question or analysis.
        for field in ("prompt", "explanation", "reference_answer"):
            setattr(question, field, re.sub(r"\s*\[E\d+\]|(?<=[料据源])\s*E\d+(?!\d)", "", getattr(question, field)))
        for choice in question.choices:
            choice.text = re.sub(r"\s*\[E\d+\]|(?<=[料据源])\s*E\d+(?!\d)", "", choice.text)
        refs = raw_question.get("source_message_ids")
        if not refs or not isinstance(refs, list) or any(str(ref) not in source_map for ref in refs):
            raise ValueError(f"第 {index} 题缺少有效来源 ID")
        if evidence_ids is not None:
            # Copy evidence on the server so the model cannot rewrite formulae or values.
            excerpt = "\n\n".join(passages[key][1] for key in dict.fromkeys(evidence_ids))
        else:
            excerpt = str(raw_question.get("source_excerpt") or "").strip()
        quotes = [_evidence_text(part) for part in re.split(r"(?:\.{3,}|…+)", excerpt) if part.strip()]
        if sum(map(len, quotes)) < 12 or (evidence_ids is None and any(
            len(quote) < 4 or not any(quote in _evidence_text(source_map[str(ref)]) for ref in refs)
            for quote in quotes
        )):
            raise ValueError(f"第 {index} 题的 source_excerpt 必须逐字摘录来源中的完整依据（至少 12 字）")
        question.source_excerpt = excerpt
        if _is_template_question(question.prompt + " " + " ".join(c.text for c in question.choices)):
            raise ValueError(f"第 {index} 题是无效的复习模板，需考查具体学科知识")
        key = _question_key(question.prompt)
        if any(SequenceMatcher(None, key, _question_key(q.prompt)).ratio() >= 0.88 for q in questions):
            raise ValueError(f"第 {index} 题与前面的题目重复")
        choices = question.choices
        if question.question_type in {"single", "multi"} and (
            len(choices) < 4 or len({c.id for c in choices}) != len(choices)
            or len({_evidence_text(c.text).casefold() for c in choices}) != len(choices)
        ):
            raise ValueError(f"第 {index} 题需要至少 4 个互不重复的选项")
        if question.question_type == "fill" and len(re.findall(r"【\d+】", question.prompt)) != len(question.standard_answers):
            raise ValueError(f"第 {index} 题空位与标准答案数量不一致")
        questions.append(question)
    if set(q.question_type for q in questions) != set(question_types):
        raise ValueError("每种所选题型必须至少生成一道题")
    return questions


def _is_template_question(text: str) -> bool:
    return any(term in text for term in (
        "哪一项最符合应掌握的核心结论", "应该优先记住哪一点", "哪一项最贴近材料内容",
        "应该脱离材料", "不需要理解条件和推理", "材料没有提供任何可复习的信息",
    ))


def _normalize_question(
    raw_question: dict[str, Any],
    valid_message_ids: set[str],
) -> QuizQuestion | None:
    prompt = _required_text(raw_question.get("prompt"))
    explanation = _required_text(raw_question.get("explanation"))
    if not prompt:
        return None

    question_type = str(raw_question.get("question_type") or "single").strip()
    if question_type not in VALID_QUIZ_TYPES:
        question_type = "single"
    difficulty = str(raw_question.get("difficulty") or "medium").strip()
    if difficulty not in {"easy", "medium", "hard"}:
        difficulty = "medium"
    knowledge_point = _required_text(raw_question.get("knowledge_point"))[:100]

    choices: list[QuizChoice] = []
    correct_choice_id = ""
    correct_choice_ids: list[str] = []
    standard_answers: list[str] = []
    reference_answer = ""
    scoring_points: list[str] = []

    if question_type in {"single", "multi", "judge"}:
        raw_choices = raw_question.get("choices")
        if not isinstance(raw_choices, list):
            return None
        for index, raw_choice in enumerate(raw_choices[:5]):
            if not isinstance(raw_choice, dict):
                continue
            choice_id = str(raw_choice.get("id") or "").strip().upper()
            text = _required_text(raw_choice.get("text"))
            if not text:
                continue
            if not re.fullmatch(r"[A-E]", choice_id):
                choice_id = "ABCDE"[len(choices)]
            choices.append(QuizChoice(id=choice_id, text=text[:400]))
        if question_type == "judge":
            choices = [
                QuizChoice(id="A", text="正确"),
                QuizChoice(id="B", text="错误"),
            ]
        if len(choices) < 2:
            return None
        valid_ids = {choice.id for choice in choices}
        if question_type == "multi":
            raw_ids = raw_question.get("correct_choice_ids")
            if not isinstance(raw_ids, list):
                return None
            correct_choice_ids = sorted(
                {str(item).strip().upper() for item in raw_ids} & valid_ids
            )
            if len(correct_choice_ids) < 2:
                return None
            correct_choice_id = correct_choice_ids[0]
        else:
            correct_choice_id = str(
                raw_question.get("correct_choice_id") or ""
            ).strip().upper()
            if correct_choice_id not in valid_ids:
                return None
    elif question_type == "fill":
        raw_answers = raw_question.get("standard_answers")
        if not isinstance(raw_answers, list):
            return None
        standard_answers = [
            _required_text(item) for item in raw_answers if _required_text(item)
        ][:6]
        if not standard_answers:
            return None
    else:  # calc / short / essay 主观题
        reference_answer = _required_text(raw_question.get("reference_answer"))
        raw_points = raw_question.get("scoring_points")
        if isinstance(raw_points, list):
            scoring_points = [
                _required_text(item) for item in raw_points if _required_text(item)
            ][:8]
        if not reference_answer or not scoring_points:
            return None

    source_ids = []
    raw_source_ids = raw_question.get("source_message_ids")
    if isinstance(raw_source_ids, list):
        source_ids = [
            str(message_id)
            for message_id in raw_source_ids
            if str(message_id) in valid_message_ids
        ][:4]

    return QuizQuestion(
        id=_new_id("qq"),
        question_type=question_type,
        difficulty=difficulty,
        knowledge_point=knowledge_point,
        prompt=prompt[:500],
        choices=choices,
        correct_choice_id=correct_choice_id,
        correct_choice_ids=correct_choice_ids,
        standard_answers=standard_answers,
        reference_answer=reference_answer[:2000],
        scoring_points=scoring_points,
        explanation=explanation[:800],
        source_message_ids=source_ids,
    )

def _normalize_question_types(value: Any) -> list[str]:
    if not isinstance(value, list):
        return ["single"]
    result: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text in VALID_QUIZ_TYPES and text not in result:
            result.append(text)
    return result or ["single"]

def _normalize_difficulty(value: Any) -> str:
    text = str(value or "mixed").strip()
    return text if text in {"easy", "medium", "hard", "mixed"} else "mixed"

def _randomize_choices(question: QuizQuestion) -> QuizQuestion:
    if question.question_type not in {"single", "multi"} or len(question.choices) < 3:
        return question
    # Keep labels stable when the question or explanation refers to an option letter.
    labeled_text = " ".join([question.prompt, question.explanation, *(c.text for c in question.choices)])
    if re.search(r"(?<![A-Za-z])[A-E](?![A-Za-z])", labeled_text):
        return question
    shuffled = list(question.choices)
    random.shuffle(shuffled)
    new_ids = "ABCDE"
    id_map: dict[str, str] = {}
    new_choices: list[QuizChoice] = []
    for index, choice in enumerate(shuffled):
        new_id = new_ids[index]
        id_map[choice.id] = new_id
        new_choices.append(QuizChoice(id=new_id, text=choice.text))
    data = _model_dump(question)
    data["choices"] = [_model_dump(choice) for choice in new_choices]
    data["correct_choice_id"] = id_map.get(
        question.correct_choice_id, question.correct_choice_id
    )
    data["correct_choice_ids"] = [
        id_map.get(item, item) for item in question.correct_choice_ids
    ]
    return QuizQuestion(**data)

async def _grade_answer(
    question: QuizQuestion,
    answer: QuizSubmitAnswer | None,
) -> QuizQuestionResult:
    selected_choice_id = answer.selected_choice_id if answer else None
    selected_choice_ids = list(answer.selected_choice_ids) if answer else []
    text_answer = answer.text_answer if answer else None

    if question.question_type == "multi":
        is_correct = bool(selected_choice_ids) and set(selected_choice_ids) == set(
            question.correct_choice_ids
        )
        return QuizQuestionResult(
            question=question,
            selected_choice_ids=selected_choice_ids,
            is_correct=is_correct,
            correct_choice_id=question.correct_choice_id,
            explanation=question.explanation,
        )
    if question.question_type in {"single", "judge"}:
        is_correct = (
            bool(selected_choice_id)
            and selected_choice_id == question.correct_choice_id
        )
        return QuizQuestionResult(
            question=question,
            selected_choice_id=selected_choice_id,
            is_correct=is_correct,
            correct_choice_id=question.correct_choice_id,
            explanation=question.explanation,
        )
    if question.question_type == "fill":
        is_correct = _fill_answer_matches(text_answer, question.standard_answers)
        return QuizQuestionResult(
            question=question,
            text_answer=text_answer,
            is_correct=is_correct,
            explanation=question.explanation,
        )
    grading = await _grade_subjective(question, text_answer or "")
    return QuizQuestionResult(
        question=question,
        text_answer=text_answer,
        is_correct=None,
        score=grading.get("score"),
        explanation=question.explanation,
        grading_feedback=grading,
    )

def _normalize_fill_text(text: str) -> str:
    text = str(text or "").strip().lower()
    for old, new in (("（", "("), ("）", ")"), ("，", ","), ("。", ".")):
        text = text.replace(old, new)
    return "".join(text.split())

def _fill_answer_matches(
    text_answer: str | None,
    standard_answers: list[str],
) -> bool:
    if not text_answer:
        return False
    parts = [p for p in re.split(r"[;；\n]+", text_answer) if p.strip()]
    if len(parts) < len(standard_answers):
        parts = [text_answer]
    normalized_parts = [_normalize_fill_text(part) for part in parts]
    for index, standard in enumerate(standard_answers):
        accepted = [
            _normalize_fill_text(item)
            for item in str(standard).split("|")
            if item.strip()
        ]
        student = normalized_parts[index] if index < len(normalized_parts) else ""
        if student not in accepted:
            return False
    return True

async def _grade_subjective(
    question: QuizQuestion,
    student_answer: str,
) -> dict[str, Any]:
    fallback: dict[str, Any] = {
        "score": None,
        "matched_points": [],
        "missed_points": [],
        "error_analysis": "",
        "suggestion": "",
        "grading_error": True,
    }
    if not student_answer.strip():
        return {
            **fallback,
            "score": 0,
            "error_analysis": "未作答。",
            "grading_error": False,
        }
    if not as_bool(os.getenv("ENABLE_LLM_QUIZ"), True):
        return fallback
    try:
        from backend.rag.factory import build_model_functions

        llm_func, _vision_func = build_model_functions()
        raw = await llm_func(
            SUBJECTIVE_GRADING_PROMPT.format(
                prompt=question.prompt,
                reference_answer=question.reference_answer,
                scoring_points="；".join(question.scoring_points),
                student_answer=student_answer,
            ),
            system_prompt=(
                "你是严格但公正的中文助教。必须返回合法 JSON，不要输出 Markdown。"
            ),
            temperature=0,
        )
        parsed = _parse_json_object(response_content_to_text(raw))
        score = parsed.get("score")
        try:
            score = max(0, min(100, int(score)))
        except (TypeError, ValueError):
            score = None
        return {
            "score": score,
            "matched_points": [
                str(item) for item in parsed.get("matched_points") or []
            ][:8],
            "missed_points": [
                str(item) for item in parsed.get("missed_points") or []
            ][:8],
            "error_analysis": str(parsed.get("error_analysis") or ""),
            "suggestion": str(parsed.get("suggestion") or ""),
        }
    except Exception:
        return fallback



def _attach_related_images_to_questions(
    questions: list[QuizQuestion],
    sources: list[QuizSource],
) -> list[QuizQuestion]:
    images_by_source_id = {
        source.id: source.related_images for source in sources if source.related_images
    }
    if not images_by_source_id:
        return questions

    attached_questions: list[QuizQuestion] = []
    for question in questions:
        related_images = _related_images_for_source_ids(
            question.source_message_ids,
            images_by_source_id,
        )
        if not related_images:
            attached_questions.append(question)
            continue
        data = _model_dump(question)
        data["related_images"] = [
            _model_dump(image, exclude_none=True) for image in related_images
        ]
        attached_questions.append(QuizQuestion(**data))
    return attached_questions


def _related_images_for_source_ids(
    source_ids: list[str],
    images_by_source_id: dict[str, tuple[ImageAssetPublic, ...]],
) -> list[ImageAssetPublic]:
    related_images: list[ImageAssetPublic] = []
    seen: set[tuple[str, str]] = set()
    for source_id in source_ids:
        source_images = images_by_source_id.get(source_id)
        if source_images is None and source_id.startswith("msg_"):
            source_images = images_by_source_id.get(f"learn_{source_id}")
        for image in source_images or ():
            key = (image.document_id, image.image_id)
            if key in seen:
                continue
            seen.add(key)
            related_images.append(image)
            if len(related_images) >= 6:
                return related_images
    return related_images


def _parse_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", stripped, flags=re.DOTALL)
    if not match:
        return {}
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _session_from_row(row: dict[str, Any]) -> QuizSession:
    return QuizSession(
        id=str(row["id"]),
        profile_id=str(row["profile_id"]),
        conversation_id=str(row["conversation_id"]),
        title=str(row["title"]),
        questions=_questions_from_json(row.get("questions_json")),
        created_at=str(row["created_at"]),
    )


def _wrong_question_from_row(row: dict[str, Any]) -> WrongQuestion:
    source_message_ids = _string_list_from_json(row.get("source_message_ids_json"))
    related_images = _images_from_json(row.get("related_images_json"))
    if not related_images:
        related_images = _related_images_from_wrong_question_row(
            row,
            source_message_ids,
        )
    return WrongQuestion(
        id=str(row["id"]),
        profile_id=str(row["profile_id"]),
        quiz_session_id=str(row["quiz_session_id"]),
        conversation_id=str(row["conversation_id"]),
        question_id=str(row["question_id"]),
        question_type=str(row.get("question_type") or "single"),
        difficulty=str(row.get("difficulty") or "medium"),
        knowledge_point=str(row.get("knowledge_point") or ""),
        prompt=str(row["prompt"]),
        choices=_choices_from_json(row.get("choices_json")),
        selected_choice_id=str(row.get("selected_choice_id") or ""),
        correct_choice_id=str(row.get("correct_choice_id") or ""),
        text_answer=row.get("text_answer"),
        score=row.get("score"),
        explanation=str(row.get("explanation") or ""),
        source_message_ids=source_message_ids,
        related_images=related_images,
        created_at=str(row["created_at"]),
        reviewed_at=row.get("reviewed_at"),
    )




def _related_images_from_wrong_question_row(
    row: dict[str, Any],
    source_message_ids: list[str],
) -> list[ImageAssetPublic]:
    conversation_id = _optional_text(row.get("conversation_id"))
    if not conversation_id:
        return []
    message_ids = _message_ids_from_source_refs(
        source_message_ids,
        [
            row.get("prompt"),
            row.get("explanation"),
        ],
    )
    if not message_ids:
        return []
    try:
        messages = list_messages(conversation_id)
    except Exception:
        return []
    related_images: list[ImageAssetPublic] = []
    seen: set[tuple[str, str]] = set()
    for message in messages:
        if message.id not in message_ids:
            continue
        for image in message.related_images:
            key = (image.document_id, image.image_id)
            if key in seen:
                continue
            seen.add(key)
            related_images.append(image)
            if len(related_images) >= 6:
                return related_images
    return related_images


def _message_ids_from_source_refs(
    source_ids: list[str],
    text_values: list[Any],
) -> set[str]:
    message_ids: set[str] = set()
    for source_id in source_ids:
        text = str(source_id or "").strip()
        if text.startswith("learn_"):
            text = text.removeprefix("learn_")
        if text.startswith("msg_"):
            message_ids.add(text)
    for value in text_values:
        message_ids.update(MESSAGE_ID_PATTERN.findall(str(value or "")))
    return message_ids


def _questions_from_json(value: Any) -> list[QuizQuestion]:
    records = _records_from_json(value)
    questions: list[QuizQuestion] = []
    for record in records:
        try:
            questions.append(QuizQuestion(**record))
        except Exception:
            continue
    return questions


def _choices_from_json(value: Any) -> list[QuizChoice]:
    choices: list[QuizChoice] = []
    for record in _records_from_json(value):
        try:
            choices.append(QuizChoice(**record))
        except Exception:
            continue
    return choices


def _images_from_json(value: Any) -> list[ImageAssetPublic]:
    images: list[ImageAssetPublic] = []
    for record in _records_from_json(value):
        try:
            images.append(ImageAssetPublic(**record))
        except Exception:
            continue
    return images


def _records_from_json(value: Any) -> list[dict[str, Any]]:
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def _string_list_from_json(value: Any) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if str(item).strip()][:8]


def _allowed_scopes(
    document_ids: list[str],
    conversation_id: str | None,
) -> set[tuple[str, str]]:
    scopes: set[tuple[str, str]] = {("global", "")}
    for document_id in document_ids:
        scopes.add(("document", document_id))
    if conversation_id:
        scopes.add(("conversation", conversation_id))
    for course in _course_scope_ids(document_ids):
        scopes.add(("course", course))
    return scopes


def _course_scope_ids(document_ids: list[str]) -> list[str]:
    if not document_ids:
        return []
    placeholders = ", ".join("?" for _item in document_ids)
    with metadata_connection() as connection:
        rows = connection.execute(
            f"""
            SELECT DISTINCT course FROM managed_files
            WHERE profile_id = ? AND document_id IN ({placeholders})
              AND course IS NOT NULL AND TRIM(course) != ''
            """,
            (_profile_id(), *document_ids),
        ).fetchall()
    return [str(row["course"]) for row in rows]


def _normalize_document_ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        document_id = safe_document_id(str(item or ""))
        if document_id and document_id not in seen:
            result.append(document_id)
            seen.add(document_id)
    return result


def _clip(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1]}..."


def _required_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _quiz_count(value: int) -> int:
    return max(1, min(int(value or 3), 15))


def _require_id(value: str, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail=f"{label} is required.")
    return text


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _profile_id() -> str:
    return get_profile().id


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _model_dump(model: Any, **kwargs: Any) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump(**kwargs)
    return model.dict(**kwargs)
