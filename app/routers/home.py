from typing import Annotated

from fastapi import APIRouter, Query

from app.deps import CurrentUser, DbSession
from app.schemas.home import Home, SearchResults
from app.services import home

router = APIRouter(tags=["home"])


@router.get("/home", response_model=Home)
def home_screen(
    user: CurrentUser,
    db: DbSession,
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
):
    """Everything the Home screen needs in one call: greeting, next match ("Sat 7 PM, Court A,
    2 km away"), what needs attention, the featured tournament, and the home photos/videos."""
    return home.home(db, user, lat, lng)


@router.get("/search", response_model=SearchResults)
def search(
    db: DbSession,
    q: Annotated[str, Query(min_length=2, max_length=60)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
):
    """The "Search..." box: up to 5 courts/clubs, coaches, products and tournaments each."""
    point = (lat, lng) if lat is not None and lng is not None else None
    return home.search(db, q, point)
