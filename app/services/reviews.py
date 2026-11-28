"""Star ratings (1-5) for coaches and courts. One review per player per target;
reviewing again updates it. Callers check the player is allowed to review first."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.review import Review, ReviewTarget
from app.models.user import User
from app.schemas.review import ReviewIn, ReviewRead


def upsert(
    db: Session, user: User, target: ReviewTarget, target_id: int, data: ReviewIn
) -> tuple[Review, float | None, int]:
    """Saves the review (no commit). Returns (review, new average, number of reviews)."""
    r = db.scalar(
        select(Review).where(
            Review.user_id == user.id, Review.target_type == target, Review.target_id == target_id
        )
    )
    if r is None:
        r = Review(user_id=user.id, target_type=target, target_id=target_id)
        db.add(r)
    r.stars = data.stars
    r.comment = data.comment
    db.flush()
    avg, count = db.execute(
        select(func.avg(Review.stars), func.count()).where(
            Review.target_type == target, Review.target_id == target_id
        )
    ).one()
    return r, (float(avg) if count else None), count


def list_for(db: Session, target: ReviewTarget, target_id: int, limit: int = 20, offset: int = 0) -> list[Review]:
    return list(
        db.scalars(
            select(Review)
            .where(Review.target_type == target, Review.target_id == target_id)
            .order_by(Review.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


def read(r: Review) -> ReviewRead:
    return ReviewRead(id=r.id, stars=r.stars, comment=r.comment, author_name=r.user.name, created_at=r.created_at)
