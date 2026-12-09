"""User progress endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from uuid import UUID
from datetime import datetime, timezone

from app.db.session import get_db
from app.db.models import UserProgress, Lesson, User, UserRole
from app.schemas import ProgressUpdate, ProgressResponse, PaginatedResponse, PageParams
from app.api.v1.auth import get_current_user_dependency
from app.core.licensing import get_license_manager
from app.core.gamification import get_gamification_service

router = APIRouter(prefix="/progress", tags=["progress"])

LESSON_COMPLETION_XP = 50


async def get_accessible_lesson(
    db: AsyncSession, lesson_id: UUID, current_user: User
) -> Lesson:
    """Load a lesson and enforce publication + tier access rules.

    Mirrors the access control in ``lessons.py`` so that progress cannot be
    manipulated for lessons the user is not allowed to see (e.g. unpublished
    or Pro-tier lessons) via the progress endpoints.
    """
    result = await db.execute(select(Lesson).where(Lesson.id == lesson_id))
    lesson = result.scalar_one_or_none()

    if not lesson:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lesson not found",
        )

    if not lesson.is_published and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lesson not found",
        )

    license_manager = get_license_manager()
    user_tier = UserRole.FREE
    for license_obj in current_user.licenses:
        valid, _ = license_manager.validate_license(license_obj)
        if valid:
            user_tier = license_obj.tier
            break

    accessible_tiers = [UserRole.FREE]
    if user_tier == UserRole.PRO:
        accessible_tiers.append(UserRole.PRO)
    elif user_tier == UserRole.INSTITUTIONAL:
        accessible_tiers.extend([UserRole.PRO, UserRole.INSTITUTIONAL])

    if lesson.required_tier not in accessible_tiers:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Lesson requires higher tier",
        )

    return lesson


async def award_completion_rewards(current_user: User, score: float | None) -> None:
    """Award XP, counters and challenge progress when a lesson completes."""
    service = get_gamification_service()
    await service.award_xp(
        current_user.id,
        LESSON_COMPLETION_XP,
        "lesson",
        f"Completed lesson (score: {score if score is not None else 'n/a'})",
    )
    await service.record_lesson_completion(current_user.id)


@router.get("", response_model=PaginatedResponse[ProgressResponse])
async def list_progress(
    params: PageParams = Depends(),
    status_filter: str | None = None,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> PaginatedResponse[ProgressResponse]:
    """List current user's lesson progress."""
    query = select(UserProgress).where(UserProgress.user_id == current_user.id)

    if status_filter:
        query = query.where(UserProgress.status == status_filter)

    query = query.order_by(UserProgress.updated_at.desc())

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)

    # Paginate
    query = query.offset((params.page - 1) * params.page_size).limit(params.page_size)
    result = await db.execute(query)
    progress_list = result.scalars().all()

    return PaginatedResponse.create(
        items=[ProgressResponse.model_validate(p) for p in progress_list],
        total=total,
        params=params,
    )


@router.get("/lesson/{lesson_id}", response_model=ProgressResponse | None)
async def get_lesson_progress(
    lesson_id: UUID,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> ProgressResponse | None:
    """Get progress for a specific lesson."""
    result = await db.execute(
        select(UserProgress).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.lesson_id == lesson_id)
        )
    )
    progress = result.scalar_one_or_none()

    if not progress:
        return None

    return ProgressResponse.model_validate(progress)


@router.post("/lesson/{lesson_id}/start", response_model=ProgressResponse)
async def start_lesson(
    lesson_id: UUID,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> ProgressResponse:
    """Start a lesson (mark as in_progress)."""
    # Verify lesson exists and the user may access it
    await get_accessible_lesson(db, lesson_id, current_user)

    # Get or create progress
    result = await db.execute(
        select(UserProgress).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.lesson_id == lesson_id)
        )
    )
    progress = result.scalar_one_or_none()

    if not progress:
        progress = UserProgress(
            user_id=current_user.id,
            lesson_id=lesson_id,
            status="in_progress",
        )
        db.add(progress)
    elif progress.status == "not_started":
        progress.status = "in_progress"

    progress.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(progress)

    return ProgressResponse.model_validate(progress)


@router.patch("/lesson/{lesson_id}", response_model=ProgressResponse)
async def update_progress(
    lesson_id: UUID,
    progress_update: ProgressUpdate,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> ProgressResponse:
    """Update lesson progress."""
    # Enforce lesson access (publication + tier) before any mutation
    await get_accessible_lesson(db, lesson_id, current_user)

    result = await db.execute(
        select(UserProgress).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.lesson_id == lesson_id)
        )
    )
    progress = result.scalar_one_or_none()

    if not progress:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Progress not found. Start the lesson first.",
        )

    update_data = progress_update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(progress, field, value)

    # Auto-complete if score >= 70% for quiz
    was_completed = progress.status == "completed"
    if progress_update.score is not None and progress_update.score >= 70:
        progress.status = "completed"
        progress.completed_at = datetime.now(timezone.utc)

    progress.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(progress)

    if progress.status == "completed" and not was_completed:
        await award_completion_rewards(current_user, progress_update.score)

    return ProgressResponse.model_validate(progress)


@router.post("/lesson/{lesson_id}/complete", response_model=ProgressResponse)
async def complete_lesson(
    lesson_id: UUID,
    score: float | None = None,
    time_spent: int = 0,
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> ProgressResponse:
    """Mark lesson as completed."""
    # Verify lesson exists and the user may access it
    await get_accessible_lesson(db, lesson_id, current_user)

    result = await db.execute(
        select(UserProgress).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.lesson_id == lesson_id)
        )
    )
    progress = result.scalar_one_or_none()

    if not progress:
        progress = UserProgress(
            user_id=current_user.id,
            lesson_id=lesson_id,
        )
        db.add(progress)

    was_completed = progress.status == "completed"
    progress.status = "completed"
    progress.completed_at = datetime.now(timezone.utc)
    if score is not None:
        progress.score = score
    progress.time_spent_seconds += time_spent
    progress.updated_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(progress)

    if not was_completed:
        await award_completion_rewards(current_user, score)

    return ProgressResponse.model_validate(progress)


@router.get("/stats/summary")
async def get_progress_summary(
    current_user: User = Depends(get_current_user_dependency),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Get user's progress summary."""
    from app.db.models import Module

    # Total modules/lessons
    total_modules = await db.scalar(select(func.count(Module.id)).where(Module.is_published == True))
    total_lessons = await db.scalar(select(func.count(Lesson.id)).where(Lesson.is_published == True))

    # Completed lessons
    completed_lessons = await db.scalar(
        select(func.count(UserProgress.id)).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.status == "completed")
        )
    )

    # In progress
    in_progress_lessons = await db.scalar(
        select(func.count(UserProgress.id)).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.status == "in_progress")
        )
    )

    # Total time spent
    total_time = await db.scalar(
        select(func.sum(UserProgress.time_spent_seconds)).where(
            UserProgress.user_id == current_user.id
        )
    ) or 0

    # Average score
    avg_score = await db.scalar(
        select(func.avg(UserProgress.score)).where(
            (UserProgress.user_id == current_user.id) &
            (UserProgress.score.isnot(None))
        )
    )

    return {
        "totalModules": total_modules or 0,
        "totalLessons": total_lessons or 0,
        "completedLessons": completed_lessons or 0,
        "inProgressLessons": in_progress_lessons or 0,
        "completionRate": (completed_lessons / total_lessons * 100) if total_lessons else 0,
        "totalTimeHours": round(total_time / 3600, 2),
        "averageScore": round(avg_score, 2) if avg_score else 0,
    }