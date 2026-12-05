import asyncio
import json
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional

import streamlit as st
from fastapi import HTTPException
from sqlalchemy import func, select, update

# Ensure backend directory is importable regardless of launch directory
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


def _sync_streamlit_secrets_to_env() -> None:
    """Propagates Streamlit Cloud secrets into os.environ before importing app.config."""
    try:
        for key in (
            "DATABASE_URL",
            "JWT_SECRET",
            "JWT_ALGORITHM",
            "ACCESS_TTL_MIN",
            "REFRESH_TTL_DAYS",
            "LLM_API_KEY",
            "LLM_MODEL",
            "LLM_BASE_URL",
            "ENVIRONMENT",
            "LOG_LEVEL",
        ):
            if key in st.secrets and not os.environ.get(key):
                os.environ[key] = str(st.secrets[key])
    except Exception:
        # No secrets.toml locally; app.config will fall back to .env or defaults.
        pass


_sync_streamlit_secrets_to_env()

from app.concierge.voting import VoteSession  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.destinations import (  # noqa: E402
    COUNTRY_DIRECTORY,
    generate_local_places_for_destination,
    resolve_country_and_currency,
)
from app.models import (  # noqa: E402
    ChatMessage,
    ItineraryItem,
    Trip,
    TripMember,
    User,
    VenueDietaryTag,
    VenueMetadata,
)
from app.realtime.board import BoardItem  # noqa: E402
from app.realtime.handlers import (  # noqa: E402
    build_room_snapshot,
    log_event,
    resolve_vote,
    sanitize_text,
    start_batched_persistence,
)
from app.realtime.manager import manager  # noqa: E402
from app.reco.serve import recommender_service  # noqa: E402
from app.reco.train import train_and_evaluate  # noqa: E402
from app.routers import admin as admin_router  # noqa: E402
from app.routers import ai as ai_router  # noqa: E402
from app.routers import auth as auth_router  # noqa: E402
from app.routers import dashboard as dashboard_router  # noqa: E402
from app.routers import expenses as expenses_router  # noqa: E402
from app.routers import trips as trips_router  # noqa: E402
from app.routers import venues as venues_router  # noqa: E402
from app.schemas import (  # noqa: E402
    AIAskRequest,
    EstimateBudgetRequest,
    ExpenseCreateRequest,
    ForgotPasswordRequest,
    ItemCommentCreateRequest,
    ResetPasswordRequest,
    TripCreateRequest,
    TripJoinRequest,
    UserLoginRequest,
    UserRegisterRequest,
    UserUpdateRequest,
)
from app.security import get_room_role, hash_password  # noqa: E402
from scripts.gen_interactions import generate_synthetic_data  # noqa: E402
from scripts.seed_venues import seed_venues  # noqa: E402


class WarRoomRuntime:
    """
    Singleton runtime shared across all Streamlit browser sessions via @st.cache_resource.
    Runs a dedicated background asyncio event loop so SQLAlchemy async pools,
    in-memory collaborative boards, and vote timers share one consistent loop.
    """

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="warroom-async-loop")
        self.thread.start()
        self.run(self._bootstrap())

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro: Any, timeout: float = 30.0) -> Any:
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        try:
            return future.result(timeout=timeout)
        except HTTPException as exc:
            detail = exc.detail
            if isinstance(detail, dict):
                raise ValueError(json.dumps(detail)) from exc
            raise ValueError(str(detail)) from exc

    async def _bootstrap(self) -> None:
        await init_db()

        # Seed venues if empty
        async with SessionLocal() as db:
            venue_count = (await db.execute(select(func.count(VenueMetadata.id)))).scalar() or 0
            if venue_count == 0:
                await seed_venues()

        # Seed demo users idempotently
        async with SessionLocal() as db:
            demo_accounts = [
                ("leader@warroom.local", "Password123!", "Trip Leader", "leader", 200, ["vegetarian"]),
                ("planner@warroom.local", "Password123!", "Trip Planner", "planner", 150, ["vegetarian", "gluten-free"]),
                ("viewer@warroom.local", "Password123!", "Trip Viewer", "viewer", 100, []),
                ("admin@warroom.local", "Password123!", "System Admin", "admin", 300, []),
            ]
            for d_email, d_pwd, d_name, d_role, d_ceiling, d_tags in demo_accounts:
                stmt = select(User).where(func.lower(User.email) == d_email.lower())
                if not (await db.execute(stmt)).scalar_one_or_none():
                    db.add(
                        User(
                            email=d_email,
                            password_hash=hash_password(d_pwd),
                            display_name=d_name,
                            role=d_role,
                            budget_ceiling=d_ceiling,
                            dietary_tags=d_tags,
                        )
                    )
            await db.commit()

        # Initialize hybrid recommender artifacts if needed
        venues_path = os.path.join(ROOT_DIR, "data", "lisbon_venues.json")
        inter_path = os.path.join(ROOT_DIR, "data", "synthetic_interactions.json")
        if not os.path.exists(inter_path):
            generate_synthetic_data()
        if os.path.exists(venues_path) and os.path.exists(inter_path):
            with open(venues_path, "r", encoding="utf-8") as f:
                v_data = json.load(f)
            with open(inter_path, "r", encoding="utf-8") as f:
                i_data = json.load(f)
            train_and_evaluate(i_data, v_data)
            recommender_service.load_artifacts()

        # Ensure background batched persistence task is running
        if not manager.persistence_task or manager.persistence_task.done():
            manager.persistence_task = asyncio.create_task(start_batched_persistence())


@st.cache_resource(show_spinner="Initializing AI Trip War Room engine...")
def get_runtime() -> WarRoomRuntime:
    return WarRoomRuntime()


# ---------------- Helper serialization ----------------

def _user_to_dict(u: User) -> Dict[str, Any]:
    return {
        "id": u.id,
        "email": u.email,
        "display_name": u.display_name,
        "role": u.role,
        "budget_ceiling": u.budget_ceiling,
        "dietary_tags": list(u.dietary_tags or []),
        "created_at": u.created_at.isoformat() if u.created_at else "",
    }


def _trip_to_dict(t: Any) -> Dict[str, Any]:
    if isinstance(t, dict):
        return t
    return {
        "id": t.id,
        "title": t.title,
        "destination": t.destination,
        "country": getattr(t, "country", "Portugal") or "Portugal",
        "currency": getattr(t, "currency", "EUR") or "EUR",
        "currency_symbol": getattr(t, "currency_symbol", "€") or "€",
        "invite_code": t.invite_code,
        "max_participants": t.max_participants,
        "creator_id": t.creator_id,
        "created_at": t.created_at.isoformat() if t.created_at else "",
        "members_count": getattr(t, "members_count", 1),
    }


# ---------------- Track A: Auth & Profile ----------------

def login_user(email: str, password: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            tokens = await auth_router.login(UserLoginRequest(email=email, password=password), db=db)
            stmt = select(User).where(func.lower(User.email) == email.strip().lower())
            user = (await db.execute(stmt)).scalar_one()
            return {"tokens": tokens.model_dump(), "user": _user_to_dict(user)}

    return rt.run(_op())


def register_user(
    email: str,
    password: str,
    display_name: str,
    role: str = "planner",
    budget_ceiling: int = 150,
    dietary_tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            req = UserRegisterRequest(
                email=email,
                password=password,
                display_name=display_name,
                role=role,
                budget_ceiling=budget_ceiling,
                dietary_tags=dietary_tags or [],
            )
            tokens = await auth_router.register(req, db=db)
            stmt = select(User).where(func.lower(User.email) == req.email.lower())
            user = (await db.execute(stmt)).scalar_one()
            return {"tokens": tokens.model_dump(), "user": _user_to_dict(user)}

    return rt.run(_op())


def request_password_reset(email: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            return await auth_router.forgot_password(ForgotPasswordRequest(email=email), db=db)

    return rt.run(_op())


def complete_password_reset(email: str, reset_code: str, new_password: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            return await auth_router.reset_password(
                ResetPasswordRequest(email=email, reset_code=reset_code, new_password=new_password),
                db=db,
            )

    return rt.run(_op())


def update_user_profile(
    user_id: int,
    display_name: Optional[str],
    budget_ceiling: Optional[int],
    dietary_tags: Optional[List[str]],
    current_password: Optional[str] = None,
    new_password: Optional[str] = None,
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            if not user:
                raise HTTPException(status_code=404, detail="User not found")
            req = UserUpdateRequest(
                display_name=display_name,
                budget_ceiling=budget_ceiling,
                dietary_tags=dietary_tags,
                current_password=current_password or None,
                new_password=new_password or None,
            )
            updated = await auth_router.update_me(req, user=user, db=db)
            return _user_to_dict(updated)

    return rt.run(_op())


def fetch_user(user_id: int) -> Optional[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            u = await db.get(User, user_id)
            return _user_to_dict(u) if u else None

    return rt.run(_op())


# ---------------- Track B: Dashboard & Trips ----------------

def get_dashboard(user_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            if not user:
                raise HTTPException(status_code=404, detail="User not found")
            return await dashboard_router.get_user_dashboard(user=user, db=db)

    return rt.run(_op())


def list_my_trips(user_id: int) -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await trips_router.list_my_trips(user=user, db=db)
            return [_trip_to_dict(t) for t in res]

    return rt.run(_op())


def create_trip_room(
    user_id: int,
    title: str,
    country: str,
    destination: str,
    currency: Optional[str] = None,
    max_participants: int = 10,
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            req = TripCreateRequest(
                title=title,
                country=country,
                destination=destination,
                currency=currency,
                max_participants=max_participants,
            )
            trip = await trips_router.create_trip(req, user=user, db=db)
            return _trip_to_dict(trip)

    return rt.run(_op())


def join_trip_by_code(user_id: int, invite_code: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            trip = await trips_router.join_trip(TripJoinRequest(inviteCode=invite_code.strip()), user=user, db=db)
            return _trip_to_dict(trip)

    return rt.run(_op())


def get_trip_members(user_id: int, trip_id: int) -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            members = await trips_router.get_trip_members(trip_id, user=user, db=db)
            return [m.model_dump() for m in members]

    return rt.run(_op())


# ---------------- Track C: Global Destinations, Discovery & Wishlist ----------------

def list_countries() -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        return await venues_router.list_countries()

    return rt.run(_op())


def get_destination_venues(
    destination: str,
    country: Optional[str] = None,
    near: Optional[str] = None,
    radius_km: Optional[float] = None,
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            res = await venues_router.get_destination_venues(
                destination=destination,
                country=country,
                near=near,
                radiusKm=radius_km,
                category=category if category and category != "all" else None,
                db=db,
            )
            return [v.model_dump() for v in res]

    return rt.run(_op())


def save_venue(user_id: int, venue_id: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await venues_router.toggle_save_venue(venue_id, user=user, db=db)
            return res.model_dump()

    return rt.run(_op())


def unsave_venue(user_id: int, venue_id: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            return await venues_router.unsave_venue(venue_id, user=user, db=db)

    return rt.run(_op())


def list_saved_venues(user_id: int) -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await venues_router.list_saved_venues(user=user, db=db)
            return [r.model_dump() for r in res]

    return rt.run(_op())


def get_recommendations(user_id: int, top_k: int = 6) -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            rec_ids = recommender_service.recommend(user_id=user_id, top_k=top_k)
            if not rec_ids:
                stmt = select(VenueMetadata).limit(top_k)
                rows = (await db.execute(stmt)).scalars().all()
            else:
                stmt = select(VenueMetadata).where(VenueMetadata.id.in_(rec_ids))
                rows = (await db.execute(stmt)).scalars().all()
            return [
                {
                    "venueId": v.id,
                    "name": v.name,
                    "category": v.category,
                    "destination": v.destination,
                    "country": v.country,
                    "currency": v.currency,
                    "pricePerPerson": v.price_per_person,
                    "rating": v.rating,
                    "description": v.description or "",
                }
                for v in rows
            ]

    return rt.run(_op())


# ---------------- Track D: Live Collaborative Board, Threads, Polls, AI Concierge ----------------

async def _ensure_board_loaded(trip_id: int) -> None:
    if trip_id in manager.boards:
        return
    async with SessionLocal() as db:
        items_stmt = (
            select(ItineraryItem, VenueMetadata)
            .join(VenueMetadata, ItineraryItem.venue_id == VenueMetadata.id)
            .where(
                ItineraryItem.trip_id == trip_id,
                ItineraryItem.lifecycle_stage.in_(["drafting", "voting", "locked"]),
            )
        )
        res = await db.execute(items_stmt)
        board_items = []
        for it, v in res.all():
            tags_res = await db.execute(select(VenueDietaryTag.tag).where(VenueDietaryTag.venue_id == v.id))
            d_tags = list(tags_res.scalars().all())
            board_items.append(
                BoardItem(
                    id=it.id,
                    trip_id=trip_id,
                    venue_id=v.id,
                    venue_name=v.name,
                    category=v.category,
                    day_index=it.day_index,
                    start_time=it.start_time,
                    end_time=it.end_time,
                    lifecycle_stage=it.lifecycle_stage,
                    pinned_by_user_id=it.pinned_by_user_id,
                    position_version=it.position_version,
                    price_per_person=v.price_per_person,
                    dietary_tags=d_tags,
                    lat=v.lat,
                    lng=v.lng,
                )
            )
        manager.get_or_create_board(trip_id, board_items)
        trip_obj = await db.get(Trip, trip_id)
        if trip_obj:
            manager.trip_leaders[trip_id] = trip_obj.creator_id


def get_room_snapshot(user_id: int, trip_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            room_role = await get_room_role(user, trip_id, db)
        await _ensure_board_loaded(trip_id)
        snap = await build_room_snapshot(trip_id)
        snap["userRole"] = room_role
        return snap

    return rt.run(_op())


def pin_venue_to_board(
    user_id: int,
    trip_id: int,
    venue_id: str,
    day_index: int,
    start_time: str,
    end_time: str,
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        await _ensure_board_loaded(trip_id)
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)
            if role == "viewer":
                raise ValueError("Viewers cannot modify the itinerary canvas.")

            venue = await db.get(VenueMetadata, venue_id)
            if not venue:
                raise ValueError(f"Venue '{venue_id}' not found in catalog.")

            tags_res = await db.execute(select(VenueDietaryTag.tag).where(VenueDietaryTag.venue_id == venue.id))
            dietary_tags = list(tags_res.scalars().all())

            s_min = int(start_time.split(":")[0]) * 60 + int(start_time.split(":")[1])
            e_min = int(end_time.split(":")[0]) * 60 + int(end_time.split(":")[1])
            if e_min <= s_min:
                raise ValueError("End time must be strictly after start time.")

            db_item = ItineraryItem(
                trip_id=trip_id,
                venue_id=venue.id,
                day_index=day_index,
                start_time=start_time,
                end_time=end_time,
                start_min=s_min,
                end_min=e_min,
                lifecycle_stage="drafting",
                pinned_by_user_id=user.id,
                position_version=1,
            )
            db.add(db_item)
            await db.commit()
            await db.refresh(db_item)

            board_item = BoardItem(
                id=db_item.id,
                trip_id=trip_id,
                venue_id=venue.id,
                venue_name=venue.name,
                category=venue.category,
                day_index=day_index,
                start_time=start_time,
                end_time=end_time,
                lifecycle_stage="drafting",
                pinned_by_user_id=user.id,
                position_version=1,
                price_per_person=venue.price_per_person,
                dietary_tags=dietary_tags,
                lat=venue.lat,
                lng=venue.lng,
            )

        board = manager.get_or_create_board(trip_id)
        st_code, reason, item = await board.pin(board_item, role)
        if st_code != "ok":
            raise ValueError(f"Pin rejected: {reason}")
        await log_event(trip_id, user_id, "board.item.pinned", item.to_dict())
        return item.to_dict()

    return rt.run(_op())


def move_board_item(
    user_id: int,
    trip_id: int,
    item_id: int,
    seen_version: int,
    day_index: int,
    start_time: str,
    end_time: str,
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        await _ensure_board_loaded(trip_id)
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)

        s_min = int(start_time.split(":")[0]) * 60 + int(start_time.split(":")[1])
        e_min = int(end_time.split(":")[0]) * 60 + int(end_time.split(":")[1])
        if e_min <= s_min:
            raise ValueError("End time must be strictly after start time.")

        board = manager.get_or_create_board(trip_id)
        st_code, reason, item = await board.move(
            item_id=item_id,
            seen_version=seen_version,
            day=day_index,
            start_time=start_time,
            end_time=end_time,
            actor_role=role,
        )
        if st_code == "conflict":
            await log_event(trip_id, user_id, "board.item.conflict", {"itemId": item_id, "seenVersion": seen_version})
            raise ValueError(f"Concurrency conflict (you saw v{seen_version}, server is v{item.position_version}). Board refreshed.")
        if st_code != "ok":
            raise ValueError(f"Move rejected: {reason}")

        async with SessionLocal() as db:
            await db.execute(
                update(ItineraryItem)
                .where(ItineraryItem.id == item_id)
                .values(
                    day_index=item.day_index,
                    start_time=item.start_time,
                    end_time=item.end_time,
                    start_min=item.start_min,
                    end_min=item.end_min,
                    position_version=item.position_version,
                )
            )
            await db.commit()
        await log_event(trip_id, user_id, "board.item.moved", item.to_dict())
        return item.to_dict()

    return rt.run(_op())


def transition_board_item(user_id: int, trip_id: int, item_id: int, target_stage: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        await _ensure_board_loaded(trip_id)
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)

        board = manager.get_or_create_board(trip_id)
        st_code, reason, item = await board.transition(item_id, target_stage, role)
        if st_code != "ok":
            raise ValueError(f"Action rejected: {reason} (current role: {role})")

        async with SessionLocal() as db:
            await db.execute(
                update(ItineraryItem)
                .where(ItineraryItem.id == item_id)
                .values(lifecycle_stage=target_stage, position_version=item.position_version)
            )
            await db.commit()
        await log_event(trip_id, user_id, f"board.item.{target_stage}", item.to_dict())
        return item.to_dict()

    return rt.run(_op())


def remove_board_item(user_id: int, trip_id: int, item_id: int) -> None:
    rt = get_runtime()

    async def _op():
        await _ensure_board_loaded(trip_id)
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)

        board = manager.get_or_create_board(trip_id)
        st_code, reason, _ = await board.remove(item_id, role)
        if st_code != "ok":
            raise ValueError(f"Remove rejected: {reason}")

        async with SessionLocal() as db:
            it = await db.get(ItineraryItem, item_id)
            if it:
                await db.delete(it)
                await db.commit()
        await log_event(trip_id, user_id, "board.item.removed", {"itemId": item_id})

    rt.run(_op())


def send_chat_message(user_id: int, trip_id: int, content: str) -> None:
    rt = get_runtime()

    async def _op():
        clean = sanitize_text(content)
        if not clean:
            return
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            await get_room_role(user, trip_id, db)
            msg = ChatMessage(
                trip_id=trip_id,
                user_id=user.id,
                user_name=user.display_name,
                message_type="chat",
                content=clean,
            )
            db.add(msg)
            await db.commit()
            await db.refresh(msg)
            await log_event(
                trip_id,
                user_id,
                "chat.message",
                {"id": msg.id, "userId": user.id, "userName": user.display_name, "content": clean},
            )

    rt.run(_op())


def get_item_comments(user_id: int, trip_id: int, item_id: int) -> List[Dict[str, Any]]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await trips_router.get_item_comments(trip_id, item_id, user=user, db=db)
            return [c.model_dump() if hasattr(c, "model_dump") else {
                "id": c.id, "item_id": c.item_id, "trip_id": c.trip_id,
                "user_id": c.user_id, "user_name": c.user_name,
                "content": c.content, "created_at": c.created_at
            } for c in res]

    return rt.run(_op())


def add_item_comment(user_id: int, trip_id: int, item_id: int, content: str) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            c = await trips_router.create_item_comment(
                trip_id, item_id, ItemCommentCreateRequest(content=content), user=user, db=db
            )
            return {
                "id": c.id,
                "item_id": c.item_id,
                "trip_id": c.trip_id,
                "user_id": c.user_id,
                "user_name": c.user_name,
                "content": c.content,
                "created_at": c.created_at,
            }

    return rt.run(_op())


def open_poll(user_id: int, trip_id: int, item_ids: List[int], duration_seconds: int = 60) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        await _ensure_board_loaded(trip_id)
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)
        if role == "viewer":
            raise ValueError("Viewers cannot open polls.")
        if len(item_ids) < 2:
            raise ValueError("Select at least 2 itinerary items to start a poll.")

        board = manager.get_or_create_board(trip_id)
        for iid in item_ids:
            await board.transition(iid, "voting", role)

        vote_id = f"vote_{trip_id}_{int(time.time())}"

        async def _cb(sess: VoteSession):
            await resolve_vote(trip_id, sess)

        sess = VoteSession(
            vote_id=vote_id,
            trip_id=trip_id,
            item_ids=item_ids,
            duration_seconds=duration_seconds,
            opened_by_user_id=user_id,
            on_resolve=_cb,
        )
        manager.active_votes[trip_id] = sess
        sess.start_timer()
        await log_event(trip_id, user_id, "vote.opened", sess.to_dict())
        return sess.to_dict()

    return rt.run(_op())


def cast_poll_vote(user_id: int, trip_id: int, item_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)
        sess = manager.active_votes.get(trip_id)
        if not sess or sess.resolved:
            raise ValueError("No active poll found.")
        if role == "viewer":
            raise ValueError("Viewers cannot vote.")
        sess.cast_vote(user_id, item_id, role, total_eligible_voters=0)
        await log_event(trip_id, user_id, "vote.cast", {"voteId": sess.vote_id, "itemId": item_id})
        return sess.to_dict()

    return rt.run(_op())


def resolve_poll_now(user_id: int, trip_id: int) -> None:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            role = await get_room_role(user, trip_id, db)
        if role not in ("planner", "leader", "admin"):
            raise ValueError("Insufficient role to resolve poll.")
        sess = manager.active_votes.get(trip_id)
        if not sess:
            raise ValueError("No active poll to resolve.")
        if sess.timer_task and not sess.timer_task.done():
            sess.timer_task.cancel()
        await resolve_vote(trip_id, sess)

    rt.run(_op())


def ask_ai_concierge(user_id: int, trip_id: int, question: str, anchor_venue_id: Optional[str] = None) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await ai_router.ask_ai_concierge(
                trip_id=trip_id,
                req=AIAskRequest(question=question, anchor_venue_id=anchor_venue_id),
                user=user,
                db=db,
            )
            return res.model_dump()

    return rt.run(_op())


# ---------------- Track E & G: Expenses, Settlement & Budget Estimator ----------------

def estimate_trip_budget(
    destination: str,
    country: str,
    duration_days: int,
    travelers_count: int,
    travel_style: str,
    currency: str,
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        res = await trips_router.estimate_budget(
            EstimateBudgetRequest(
                destination=destination,
                country=country,
                duration_days=duration_days,
                travelers_count=travelers_count,
                travel_style=travel_style,
                currency=currency,
            )
        )
        return res.model_dump()

    return rt.run(_op())


def record_expense(
    user_id: int,
    trip_id: int,
    title: str,
    amount: float,
    category: str,
    paid_by_user_id: int,
    split_user_ids: List[int],
) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await expenses_router.create_expense(
                trip_id=trip_id,
                req=ExpenseCreateRequest(
                    title=title,
                    amount=amount,
                    category=category,
                    paid_by_user_id=paid_by_user_id,
                    split_user_ids=split_user_ids,
                ),
                user=user,
                db=db,
            )
            return res.model_dump()

    return rt.run(_op())


def get_trip_expenses(user_id: int, trip_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await expenses_router.get_trip_expenses(trip_id=trip_id, user=user, db=db)
            return res.model_dump()

    return rt.run(_op())


def settle_trip_expenses(user_id: int, trip_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            return await expenses_router.settle_trip_expenses(trip_id=trip_id, user=user, db=db)

    return rt.run(_op())


# ---------------- Track F: Analytics & Admin ----------------

def get_trip_analytics(user_id: int, trip_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            res = await dashboard_router.get_trip_analytics(trip_id=trip_id, user=user, db=db)
            return res.model_dump()

    return rt.run(_op())


def admin_upload_venues(user_id: int, destination: str, raw_venues: List[Dict[str, Any]]) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            if user.role != "admin":
                raise HTTPException(status_code=403, detail="Admin role required to upload venue catalogs.")
            return await admin_router.upload_venues_dataset(
                destination=destination,
                raw_venues=raw_venues,
                admin_user=user,
                db=db,
            )

    return rt.run(_op())


def admin_retrain_recommender(user_id: int) -> Dict[str, Any]:
    rt = get_runtime()

    async def _op():
        async with SessionLocal() as db:
            user = await db.get(User, user_id)
            if user.role != "admin":
                raise HTTPException(status_code=403, detail="Admin role required to retrain recommender.")
            return await admin_router.retrain_recommender(admin_user=user)

    return rt.run(_op())
