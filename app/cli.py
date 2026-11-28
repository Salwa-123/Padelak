"""Small admin commands.

    python -m app.cli make-admin someone@example.com
    python -m app.cli sync-page-media
    python -m app.cli seed-demo
"""

import argparse
import sys

from app.db import SessionLocal
from app.models.user import Role
from app.services import page_media
from app.services.users import get_by_email


def make_admin(email: str) -> int:
    with SessionLocal() as db:
        user = get_by_email(db, email)
        if user is None:
            print(f"No user with email {email}. Register first via POST /auth/register.")
            return 1
        user.role = Role.admin
        db.commit()
        print(f"{user.email} is now an admin.")
        return 0


def sync_page_media() -> int:
    with SessionLocal() as db:
        report = page_media.sync_from_folders(db)
    for url in report.added:
        print(f"added    {url}")
    for url in report.removed:
        print(f"removed  {url} (file no longer exists)")
    for note in report.skipped:
        print(f"skipped  {note}")
    if not (report.added or report.removed or report.skipped):
        print("Page media already up to date.")
    return 0


DEMO_OWNER_EMAIL = "owner@padelak.dev"
DEMO_PASSWORD = "demo12345"


def seed_demo() -> int:
    """Creates demo clubs/courts and shop products, for development only. Safe to re-run."""
    from app.core.config import settings

    if settings.environment == "production":
        print("Refusing to create demo data in production.")
        return 1
    _seed_clubs()
    _seed_products()
    _seed_coaches()
    _seed_players()
    _seed_tournaments()
    return 0


def _seed_tournaments() -> None:
    """An upcoming cup three weeks from today, and one that finished three weeks ago (for the
    "Last winners" podium). Dates are relative to today so the demo never looks stale."""
    from datetime import datetime, time, timedelta
    from zoneinfo import ZoneInfo

    from sqlalchemy import select

    from app.core import clock
    from app.core.config import settings
    from app.models.club import Club
    from app.models.tournament import (
        TeamStatus,
        Tournament,
        TournamentCategory,
        TournamentEntryPlayer,
        TournamentStatus,
        TournamentTeam,
    )
    from app.models.user import User

    with SessionLocal() as db:
        if db.scalar(select(Tournament.id).limit(1)):
            print("Demo tournaments already exist.")
            return
        cairo = ZoneInfo(settings.default_timezone)
        today = clock.now().astimezone(cairo).date()
        upcoming_day, past_day = today + timedelta(days=21), today - timedelta(days=21)

        def at(day, hour):
            return datetime.combine(day, time(hour, 0), tzinfo=cairo)

        upcoming_name, past_name = f"{upcoming_day:%B} Cup", f"{past_day:%B} Open"
        club = db.scalar(select(Club).where(Club.name == "Padelak Downtown"))
        deposit = settings.tournament_deposit_per_player_piasters
        db.add(
            Tournament(
                name=upcoming_name, category=TournamentCategory.open, status=TournamentStatus.upcoming,
                club_id=club.id if club else None,
                starts_at=at(upcoming_day, 10),
                registration_closes_at=at(upcoming_day - timedelta(days=2), 23),
                balance_due_at=at(upcoming_day - timedelta(days=1), 23),
                max_teams=16, deposit_per_player_piasters=deposit, price_per_player_piasters=50000,
                prize_description="Prize pool + trophies", prize_pool_piasters=1000000,
            )
        )
        players = {u.email: u for u in db.scalars(select(User).where(User.email.like("player%@padelak.dev")))}
        if len(players) >= 4:
            autumn = Tournament(
                name=past_name, category=TournamentCategory.open, status=TournamentStatus.finished,
                club_id=club.id if club else None,
                starts_at=at(past_day, 10),
                registration_closes_at=at(past_day - timedelta(days=2), 23),
                balance_due_at=at(past_day - timedelta(days=1), 23),
                max_teams=8, teams_count=2, deposit_per_player_piasters=deposit,
                price_per_player_piasters=40000, prize_description="Trophies",
            )
            db.add(autumn)
            db.flush()
            for place, (cap, mate) in enumerate(
                [("player2@padelak.dev", "player1@padelak.dev"), ("player4@padelak.dev", "player3@padelak.dev")],
                start=1,
            ):
                a, b = players[cap], players[mate]
                db.add(
                    TournamentTeam(
                        tournament_id=autumn.id, captain_id=a.id, partner_id=b.id,
                        status=TeamStatus.fully_paid, place=place,
                        entries=[
                            TournamentEntryPlayer(tournament_id=autumn.id, user_id=a.id),
                            TournamentEntryPlayer(tournament_id=autumn.id, user_id=b.id),
                        ],
                    )
                )
        db.commit()
    print(f"Created demo tournaments: {upcoming_name} (open) and {past_name} (finished, with winners).")


def _in_two_days_at_7pm(now):
    from datetime import datetime, time, timedelta
    from zoneinfo import ZoneInfo

    from app.core.config import settings

    tz = ZoneInfo(settings.default_timezone)
    day = now.astimezone(tz).date() + timedelta(days=2)
    return datetime.combine(day, time(19, 0), tzinfo=tz)


def _seed_players() -> None:
    """Players open to play around Cairo, and one mixed game that "needs 1 more"."""
    from datetime import timedelta

    from sqlalchemy import select

    from app.core import clock
    from app.core.security import hash_password
    from app.models.club import Club
    from app.models.partners import GameMode, GameStatus, MatchPost, MatchPostPlayer, PartnerCategory
    from app.models.user import Gender, User

    with SessionLocal() as db:
        if get_by_email(db, "player1@padelak.dev"):
            print("Demo players already exist.")
            return
        demo = [
            ("player1@padelak.dev", "Mona", Gender.female, 4.2, 30.0600, 31.2500),
            ("player2@padelak.dev", "Ali", Gender.male, 4.6, 30.0450, 31.2350),
            ("player3@padelak.dev", "Laila", Gender.female, 3.8, 30.1000, 31.3000),
            ("player4@padelak.dev", "Karim", Gender.male, 5.1, 30.0300, 31.4600),
        ]
        users = []
        for email, name, gender, rating, lat, lng in demo:
            u = User(
                email=email, password_hash=hash_password(DEMO_PASSWORD), name=name, gender=gender,
                rating=rating, city="Cairo", latitude=lat, longitude=lng, open_to_play=True,
            )
            db.add(u)
            users.append(u)
        db.flush()

        club = db.scalar(select(Club).where(Club.name == "Padelak Downtown"))
        in_game = users[:3]  # Mona, Ali, Laila -> needs 1 more (a man)
        game = MatchPost(
            creator_id=users[0].id, category=PartnerCategory.mixed, mode=GameMode.casual,
            status=GameStatus.open, club_id=club.id if club else None,
            starts_at=_in_two_days_at_7pm(clock.now()), spots_total=4, players_count=len(in_game),
            note="Friendly mixed doubles", latitude=club.latitude if club else 30.0444,
            longitude=club.longitude if club else 31.2357,
            players=[MatchPostPlayer(user_id=u.id) for u in in_game],
        )
        db.add(game)
        db.commit()
    print(f"Created 4 demo players (player1-4@padelak.dev / {DEMO_PASSWORD}) and an open mixed game.")


def _seed_coaches() -> None:
    from datetime import time

    from sqlalchemy import select

    from app.core.security import hash_password
    from app.models.club import Club
    from app.models.coach import CoachAvailability, CoachProfile
    from app.models.user import User

    with SessionLocal() as db:
        if db.scalar(select(CoachProfile.id).limit(1)):
            print("Demo coaches already exist.")
            return
        clubs = {c.name: c for c in db.scalars(select(Club))}
        downtown, new_cairo = clubs.get("Padelak Downtown"), clubs.get("Padelak New Cairo")
        if not downtown or not new_cairo:
            print("Demo clubs missing; skipping coaches.")
            return
        demo = [
            ("coach1@padelak.dev", "Coach Omar", 8, 50000, [downtown, new_cairo],
             [(1, downtown, 16, 21), (3, downtown, 16, 21), (5, new_cairo, 10, 14)]),
            ("coach2@padelak.dev", "Coach Nour", 5, 40000, [downtown],
             [(0, downtown, 17, 22), (2, downtown, 17, 22), (6, downtown, 9, 13)]),
        ]
        for email, name, years, price, coach_clubs, windows in demo:
            user = User(email=email, password_hash=hash_password(DEMO_PASSWORD), name=name, role=Role.coach)
            db.add(user)
            db.flush()
            db.add(
                CoachProfile(
                    user_id=user.id, years_experience=years, price_per_hour_piasters=price,
                    bio=f"{name} - {years} years of coaching.", clubs=coach_clubs,
                    availability=[
                        CoachAvailability(club_id=club.id, weekday=day, starts_at=time(start), ends_at=time(end))
                        for day, club, start, end in windows
                    ],
                )
            )
        db.commit()
    print(f"Created 2 demo coaches (coach1@padelak.dev, coach2@padelak.dev / {DEMO_PASSWORD}).")


def _seed_products() -> None:
    from sqlalchemy import select

    from app.models.shop import Product, ProductCategory, ProductVariant

    with SessionLocal() as db:
        if db.scalar(select(Product.id).limit(1)):
            print("Shop products already exist.")
            return
        demo = [
            (ProductCategory.rackets, "Bullpadel Vertex 04", "Bullpadel", 450000, {"Standard": 5}),
            (ProductCategory.rackets, "Head Delta Pro", "Head", 380000, {"Standard": 3}),
            (ProductCategory.wear, "Padelak Training Tee", "Padelak", 65000, {"S": 10, "M": 10, "L": 8}),
            (ProductCategory.shoes, "Asics Gel Padel Pro", "Asics", 280000, {"40": 2, "41": 3, "42": 3, "43": 2}),
        ]
        for category, name, brand, price, sizes in demo:
            db.add(
                Product(
                    category=category, name=name, brand=brand, price_piasters=price,
                    variants=[ProductVariant(label=label, stock=stock) for label, stock in sizes.items()],
                )
            )
        db.commit()
    print("Created 4 demo shop products (add photos via POST /admin/shop/products/{id}/images).")


def _seed_clubs() -> None:
    from datetime import time

    from app.core.security import hash_password
    from app.models.club import Club, Court
    from app.models.user import User

    with SessionLocal() as db:
        if get_by_email(db, DEMO_OWNER_EMAIL):
            print("Demo clubs already exist.")
            return
        owner = User(
            email=DEMO_OWNER_EMAIL,
            password_hash=hash_password(DEMO_PASSWORD),
            name="Demo Owner",
            role=Role.court_owner,
        )
        db.add(owner)
        db.flush()
        clubs = [
            Club(
                owner_id=owner.id, name="Padelak Downtown", city="Cairo",
                address="Tahrir, Cairo", latitude=30.0444, longitude=31.2357,
                opens_at=time(8, 0), closes_at=time(2, 0),
                courts=[
                    Court(name="Court A", price_per_hour_piasters=60000),
                    Court(name="Court B", price_per_hour_piasters=80000, is_indoor=True),
                ],
            ),
            Club(
                owner_id=owner.id, name="Padelak New Cairo", city="Cairo",
                address="5th Settlement, New Cairo", latitude=30.0300, longitude=31.4700,
                opens_at=time(7, 0), closes_at=time(23, 0),
                courts=[Court(name="Court 1", price_per_hour_piasters=50000)],
            ),
        ]
        db.add_all(clubs)
        db.commit()
    print(f"Created 2 demo clubs with 3 courts. Owner login: {DEMO_OWNER_EMAIL} / {DEMO_PASSWORD}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("make-admin", help="Give an existing user the admin role")
    p.add_argument("email")
    sub.add_parser(
        "sync-page-media", help="Register files in media/pages/<page>/ as page photos/videos"
    )
    sub.add_parser("seed-demo", help="Create demo clubs and courts (development only)")
    args = parser.parse_args()

    if args.command == "seed-demo":
        return seed_demo()
    if args.command == "make-admin":
        return make_admin(args.email)
    if args.command == "sync-page-media":
        return sync_page_media()
    return 1


if __name__ == "__main__":
    sys.exit(main())
