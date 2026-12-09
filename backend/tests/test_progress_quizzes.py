"""Quiz and progress tests: answer checking, tier gating, XP rewards."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db.models import Lesson, LessonType, Module, QuizQuestion, UserRole
from app.db.session import async_session_maker


async def _seed_lesson(*, slug: str, required_tier: UserRole = UserRole.FREE, published: bool = True):
    module_id = uuid4()
    async with async_session_maker() as session:
        session.add(
            Module(
                id=module_id,
                slug=f"mod-{slug}",
                title=f"Module {slug}",
                description="d",
                order=1,
                required_tier=UserRole.FREE,
                is_published=published,
            )
        )
        lesson_id = uuid4()
        session.add(
            Lesson(
                id=lesson_id,
                module_id=module_id,
                slug=slug,
                title=f"Lesson {slug}",
                description="d",
                lesson_type=LessonType.THEORY,
                content={},
                order=1,
                estimated_minutes=10,
                required_tier=required_tier,
                is_published=published,
            )
        )
        await session.commit()
    return lesson_id


async def _seed_question(lesson_id, *, correct_option: str = "a") -> str:
    question_id = uuid4()
    async with async_session_maker() as session:
        session.add(
            QuizQuestion(
                id=question_id,
                lesson_id=lesson_id,
                question_text={"en": "What is 2+2?", "fa": "۲+۲ چند است؟", "de": "Was ist 2+2?"},
                question_type="single_choice",
                options=[
                    {"option_id": "a", "text": {"en": "4"}},
                    {"option_id": "b", "text": {"en": "5"}},
                ],
                correct_answer={"option_id": correct_option},
                explanation={"en": "Basic arithmetic."},
                difficulty=1,
                order=1,
            )
        )
        await session.commit()
    return str(question_id)


async def test_quiz_attempt_camelcase_payload_and_grading(auth_client):
    lesson_id = await _seed_lesson(slug="quiz-basics")
    question_id = await _seed_question(lesson_id)

    # Correct answer — camelCase request body (frontend contract)
    resp = await auth_client.post(
        "/api/v1/quizzes/attempt",
        json={
            "questionId": question_id,
            "userAnswer": {"option_id": "a"},
            "timeSpentSeconds": 12,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["isCorrect"] is True  # camelCase response
    assert body["questionId"] == question_id

    # Wrong answer
    resp = await auth_client.post(
        "/api/v1/quizzes/attempt",
        json={
            "questionId": question_id,
            "userAnswer": {"option_id": "b"},
            "timeSpentSeconds": 5,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["isCorrect"] is False


async def test_quiz_results_camelcase(auth_client):
    lesson_id = await _seed_lesson(slug="quiz-results")
    question_id = await _seed_question(lesson_id)
    await auth_client.post(
        "/api/v1/quizzes/attempt",
        json={"questionId": question_id, "userAnswer": {"option_id": "a"}},
    )

    resp = await auth_client.get(f"/api/v1/quizzes/lesson/{lesson_id}/results")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1 and body["correct"] == 1
    attempt = body["attempts"][0]
    assert "questionId" in attempt and "questionText" in attempt and "isCorrect" in attempt


async def test_progress_flow_awards_xp(auth_client):
    lesson_id = await _seed_lesson(slug="progress-flow")

    # Start
    resp = await auth_client.post(f"/api/v1/progress/lesson/{lesson_id}/start")
    assert resp.status_code == 200, resp.text

    # Complete with a passing score
    resp = await auth_client.post(
        f"/api/v1/progress/lesson/{lesson_id}/complete",
        params={"score": 85, "time_spent": 300},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "completed"

    # XP history must show the lesson reward
    resp = await auth_client.get("/api/v1/gamification/xp/history")
    assert resp.status_code == 200
    history = resp.json()
    assert any(entry["source"] == "lesson" for entry in history)

    # Summary endpoint is camelCase
    resp = await auth_client.get("/api/v1/progress/stats/summary")
    assert resp.status_code == 200
    summary = resp.json()
    assert set(summary) >= {
        "totalModules", "totalLessons", "completedLessons",
        "inProgressLessons", "completionRate", "totalTimeHours", "averageScore",
    }
    assert summary["completedLessons"] == 1


async def test_free_user_cannot_complete_pro_lesson(auth_client):
    lesson_id = await _seed_lesson(slug="pro-lesson", required_tier=UserRole.PRO)

    resp = await auth_client.post(f"/api/v1/progress/lesson/{lesson_id}/start")
    assert resp.status_code == 403

    resp = await auth_client.post(f"/api/v1/progress/lesson/{lesson_id}/complete")
    assert resp.status_code == 403


async def test_unpublished_lesson_not_found(auth_client):
    lesson_id = await _seed_lesson(slug="hidden-lesson", published=False)

    resp = await auth_client.post(f"/api/v1/progress/lesson/{lesson_id}/start")
    assert resp.status_code == 404


async def test_complete_nonexistent_lesson_404(auth_client):
    resp = await auth_client.post(f"/api/v1/progress/lesson/{uuid4()}/complete")
    assert resp.status_code == 404