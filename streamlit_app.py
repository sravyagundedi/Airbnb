import json
from typing import Any, Dict, List, Optional

import pandas as pd
import streamlit as st

import streamlit_service as svc

st.set_page_config(
    page_title="AI Trip War Room — Collaborative Travel Engine",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="expanded",
)

DIETARY_OPTIONS = ["vegetarian", "vegan", "halal", "gluten-free"]
TRAVEL_STYLES = {
    "budget": "🎒 Budget (Hostels, street food, transit)",
    "balanced": "🏖️ Balanced (Boutique stays, sit-down dining, highlights)",
    "luxury": "✨ Luxury (5-star stays, fine dining, private transfers)",
}

# Custom styling for polished War Room aesthetics
st.markdown(
    """
    <style>
    .warroom-hero {
        background: linear-gradient(135deg, #FF385C 0%, #E00B41 100%);
        color: #FFFFFF;
        padding: 28px 32px;
        border-radius: 16px;
        margin-bottom: 20px;
        box-shadow: 0 10px 25px rgba(255, 56, 92, 0.18);
    }
    .warroom-hero h1 { margin: 0 0 6px 0; font-size: 2rem; font-weight: 800; color: #FFFFFF; }
    .warroom-hero p { margin: 0; font-size: 1rem; opacity: 0.95; color: #FFFFFF; }
    .card-box {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 12px;
        padding: 14px 16px;
        margin-bottom: 12px;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
    }
    .badge {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 999px;
        font-size: 0.72rem;
        font-weight: 700;
        text-transform: uppercase;
        margin-right: 6px;
    }
    .badge-drafting { background: #FEF3C7; color: #92400E; }
    .badge-voting { background: #EDE9FE; color: #5B21B6; }
    .badge-locked { background: #DCFCE7; color: #166534; }
    .badge-role { background: #FFE4E6; color: #BE123C; }
    </style>
    """,
    unsafe_allow_html=True,
)


def fmt_money(amount: float, symbol: str = "€") -> str:
    if symbol in ("¥", "₩", "₹", "₫"):
        return f"{symbol}{round(amount):,}"
    return f"{symbol}{amount:,.2f}"


def init_session_state() -> None:
    defaults = {
        "user": None,
        "tokens": None,
        "active_trip_id": None,
        "auth_mode": "signin",
        "reset_code_sent": False,
        "reset_email": "",
        "generated_reset_code": "",
        "live_sync": False,
        "last_ai_response": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


init_session_state()
# Ensure runtime singleton is warm
svc.get_runtime()


# ==============================================================================
# TRACK A: SPLASH SCREEN, REAL SIGN-IN, REGISTRATION & PASSWORD RECOVERY
# ==============================================================================

def render_splash_highlights() -> None:
    st.markdown(
        """
        <div class="warroom-hero">
            <h1>🧭 AI Trip War Room</h1>
            <p>Collaborative Group Itinerary Canvas, Grounded AI Concierge & Real-Time Logistics Engine</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.info("**🌍 Worldwide & Multi-Currency**\n\nPlan in 20+ countries or any custom city with automatic currency calibration (EUR, JPY, USD, INR, GBP).")
    with c2:
        st.success("**⚡ Real-Time Group Canvas**\n\nAuthoritative board state with optimistic `position_version` concurrency, item threads & live polls.")
    with c3:
        st.warning("**🤖 Grounded AI Concierge**\n\nHard constraint matching (budget, dietary, hours, 2 km radius) with verified citations & honest hedges.")
    with c4:
        st.error("**💸 Hamilton-Hare Money**\n\nPre-trip budget forecaster + exact integer-cent expense splitting and minimal pairwise debt settlement.")


def render_auth_gate() -> None:
    render_splash_highlights()

    col_left, col_mid, col_right = st.columns([1, 2.2, 1])
    with col_mid:
        tab_signin, tab_register, tab_forgot = st.tabs(["🔑 Sign In", "✨ Create Account", "🔓 Reset Password"])

        # --- TAB 1: SIGN IN ---
        with tab_signin:
            st.markdown("#### Quick One-Click Demo Accounts")
            d1, d2, d3, d4 = st.columns(4)
            demo_creds = [
                ("👑 Leader", "leader@warroom.local", "Password123!"),
                ("📝 Planner", "planner@warroom.local", "Password123!"),
                ("👁️ Viewer", "viewer@warroom.local", "Password123!"),
                ("🛡️ Admin", "admin@warroom.local", "Password123!"),
            ]
            for btn_col, (label, d_email, d_pwd) in zip([d1, d2, d3, d4], demo_creds):
                if btn_col.button(label, use_container_width=True, key=f"demo_{label}"):
                    try:
                        res = svc.login_user(d_email, d_pwd)
                        st.session_state["user"] = res["user"]
                        st.session_state["tokens"] = res["tokens"]
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

            st.divider()
            with st.form("signin_form"):
                email = st.text_input("Email Address", placeholder="you@example.com or leader@warroom.local")
                password = st.text_input("Password", type="password", placeholder="Enter your password")
                submitted = st.form_submit_button("Sign In", type="primary", use_container_width=True)
                if submitted:
                    try:
                        res = svc.login_user(email, password)
                        st.session_state["user"] = res["user"]
                        st.session_state["tokens"] = res["tokens"]
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Sign in failed: {exc}")

        # --- TAB 2: REGISTER ---
        with tab_register:
            with st.form("register_form"):
                r_name = st.text_input("Full Name", placeholder="e.g. Alex Morgan")
                r_email = st.text_input("Email Address", placeholder="alex@example.com")
                r_pwd = st.text_input("Password (min 8 chars)", type="password")
                r_c1, r_c2 = st.columns(2)
                r_role = r_c1.selectbox("Role", ["planner", "leader", "viewer"], index=0)
                r_budget = r_c2.number_input("Daily Budget Ceiling", min_value=10, max_value=10000, value=150)
                r_diet = st.multiselect("Dietary Preferences", DIETARY_OPTIONS, default=[])
                reg_submit = st.form_submit_button("Create Account & Enter", type="primary", use_container_width=True)
                if reg_submit:
                    try:
                        res = svc.register_user(
                            email=r_email,
                            password=r_pwd,
                            display_name=r_name,
                            role=r_role,
                            budget_ceiling=int(r_budget),
                            dietary_tags=r_diet,
                        )
                        st.session_state["user"] = res["user"]
                        st.session_state["tokens"] = res["tokens"]
                        st.success("Account created! Welcome to AI Trip War Room.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Registration error: {exc}")

        # --- TAB 3: FORGOT / RESET PASSWORD ---
        with tab_forgot:
            st.caption("Generate a 6-digit reset verification code and set a new password.")
            with st.form("forgot_request_form"):
                f_email = st.text_input("Account Email", value=st.session_state.get("reset_email", ""))
                req_code = st.form_submit_button("Generate 6-Digit Reset Code")
                if req_code:
                    try:
                        resp = svc.request_password_reset(f_email)
                        st.session_state["reset_code_sent"] = True
                        st.session_state["reset_email"] = f_email
                        st.session_state["generated_reset_code"] = resp["reset_code"]
                        st.success(f"Reset code generated: **{resp['reset_code']}** (valid for 15 minutes).")
                    except Exception as exc:
                        st.error(str(exc))

            if st.session_state.get("reset_code_sent"):
                with st.form("reset_complete_form"):
                    code_input = st.text_input(
                        "6-Digit Reset Code",
                        value=st.session_state.get("generated_reset_code", ""),
                    )
                    new_pwd = st.text_input("New Password (min 8 chars)", type="password")
                    confirm_reset = st.form_submit_button("Save New Password", type="primary", use_container_width=True)
                    if confirm_reset:
                        try:
                            svc.complete_password_reset(
                                st.session_state["reset_email"],
                                code_input,
                                new_pwd,
                            )
                            st.session_state["reset_code_sent"] = False
                            st.session_state["generated_reset_code"] = ""
                            st.success("Password updated! Switch to the Sign In tab to log in.")
                        except Exception as exc:
                            st.error(str(exc))


# ==============================================================================
# TRACK B: LANDING, DASHBOARD, CREATE/JOIN TRIPS, MY TRIPS
# ==============================================================================

def render_landing_and_trips(user: Dict[str, Any], my_trips: List[Dict[str, Any]], countries: List[Dict[str, Any]]) -> None:
    render_splash_highlights()

    dash = svc.get_dashboard(user["id"])
    prefs = dash.get("preferences", {})

    # Personal travel persona metrics
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("My Trips", len(my_trips))
    m2.metric("Daily Ceiling", f"${user['budget_ceiling']} / unit")
    m3.metric("Top Interests", ", ".join(prefs.get("topCategories", ["dinner", "activity"])[:2]))
    m4.metric("Dietary Profile", ", ".join(user.get("dietary_tags") or ["None"]))

    st.divider()
    col_create, col_join = st.columns(2)

    with col_create:
        st.subheader("✈️ Create a New Trip War Room")
        country_names = [c["country"] for c in countries] or ["Portugal", "Japan", "United States"]
        default_c_idx = country_names.index("Portugal") if "Portugal" in country_names else 0
        sel_country = st.selectbox("Destination Country", country_names, index=default_c_idx, key="create_country")
        c_meta = next((c for c in countries if c["country"] == sel_country), {"cities": ["Lisbon"], "currency": "EUR", "symbol": "€"})

        city_options = list(c_meta.get("cities", [])) + ["Custom City..."]
        sel_city_choice = st.selectbox("City", city_options, key="create_city_choice")
        custom_city = ""
        if sel_city_choice == "Custom City...":
            custom_city = st.text_input("Enter any city in the world", placeholder="e.g. Kyoto, Bali, Reykjavik")
        final_city = custom_city.strip() if sel_city_choice == "Custom City..." else sel_city_choice

        currency_options = sorted({c["currency"] for c in countries} | {"EUR", "USD", "GBP", "JPY", "INR", "AUD", "CAD"})
        default_curr = c_meta.get("currency", "EUR")
        curr_idx = currency_options.index(default_curr) if default_curr in currency_options else 0

        with st.form("create_trip_form"):
            trip_title = st.text_input("Trip Title", value=f"{final_city or 'Global'} Group Adventure")
            fc1, fc2 = st.columns(2)
            sel_curr = fc1.selectbox("Trip Currency", currency_options, index=curr_idx)
            max_p = fc2.number_input("Max Participants", min_value=2, max_value=50, value=10)
            submitted = st.form_submit_button("Launch War Room", type="primary", use_container_width=True)
            if submitted:
                try:
                    new_trip = svc.create_trip_room(
                        user_id=user["id"],
                        title=trip_title,
                        country=sel_country,
                        destination=final_city or c_meta.get("defaultCity", "Lisbon"),
                        currency=sel_curr,
                        max_participants=int(max_p),
                    )
                    st.session_state["active_trip_id"] = new_trip["id"]
                    st.success(f"Created **{new_trip['title']}**! Invite Code: `{new_trip['invite_code']}`")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    with col_join:
        st.subheader("🎟️ Join an Existing War Room")
        with st.form("join_trip_form"):
            code_in = st.text_input("Invite Code", placeholder="e.g. AB-X9K2")
            join_btn = st.form_submit_button("Join Room with Invite Code", use_container_width=True)
            if join_btn:
                try:
                    joined = svc.join_trip_by_code(user["id"], code_in)
                    st.session_state["active_trip_id"] = joined["id"]
                    st.success(f"Joined **{joined['title']}** ({joined['destination']})!")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

        st.markdown("#### 🌟 ML Hybrid Picks For You")
        recs = svc.get_recommendations(user["id"], top_k=4)
        if recs:
            for r in recs:
                st.markdown(
                    f"**{r['name']}** · `{r['category']}` · ⭐ {r['rating']} · *{r['destination']}*"
                )

    st.divider()
    st.subheader("🗂️ My Collaborative Trips")
    if not my_trips:
        st.info("You haven't joined or created any trips yet. Use the forms above to start planning!")
    else:
        for t in my_trips:
            with st.container(border=True):
                tc1, tc2, tc3, tc4 = st.columns([3, 2, 1.5, 1.5])
                tc1.markdown(f"### {t['title']}\n📍 {t['destination']}, {t['country']}")
                tc2.markdown(f"**Invite Code:** `{t['invite_code']}`\n\n👥 {t.get('members_count', 1)} / {t['max_participants']} members")
                tc3.markdown(f"**Currency**\n\n{t['currency']} ({t['currency_symbol']})")
                is_active = st.session_state.get("active_trip_id") == t["id"]
                btn_label = "✅ Active Room" if is_active else "Open Canvas →"
                if tc4.button(btn_label, key=f"open_trip_{t['id']}", type="primary" if not is_active else "secondary", use_container_width=True):
                    st.session_state["active_trip_id"] = t["id"]
                    st.rerun()


# ==============================================================================
# TRACK C: DISCOVERY, GLOBAL VENUES, MAP & WISHLIST BOOKMARKS
# ==============================================================================

def render_discovery(user: Dict[str, Any], active_trip: Optional[Dict[str, Any]], countries: List[Dict[str, Any]]) -> None:
    st.subheader("🌍 Worldwide Venue Discovery & Wishlist")

    default_country = active_trip["country"] if active_trip else "Portugal"
    default_dest = active_trip["destination"] if active_trip else "Lisbon"

    country_names = [c["country"] for c in countries] or ["Portugal"]
    c_idx = country_names.index(default_country) if default_country in country_names else 0

    f1, f2, f3, f4 = st.columns([1.4, 1.4, 1.2, 1.5])
    sel_country = f1.selectbox("Country", country_names, index=c_idx, key="disc_country")
    c_meta = next((c for c in countries if c["country"] == sel_country), {"cities": [default_dest], "symbol": "€"})
    cities = c_meta.get("cities", [default_dest])
    city_idx = cities.index(default_dest) if default_dest in cities else 0
    sel_city = f2.selectbox("Destination City", cities + ["Custom..."], index=city_idx if default_dest in cities else 0, key="disc_city")
    if sel_city == "Custom...":
        sel_city = st.text_input("Custom Destination Name", value=default_dest, key="disc_custom_city")

    sel_cat = f3.selectbox("Category", ["all", "dinner", "lunch", "breakfast", "activity", "nightlife"], key="disc_cat")
    search_text = f4.text_input("Filter by Name / Dietary Tag", placeholder="e.g. vegetarian, seafood, tower", key="disc_search")

    venues = svc.get_destination_venues(destination=sel_city, country=sel_country, category=sel_cat)
    saved_list = svc.list_saved_venues(user["id"])
    saved_ids = {sv["venue_id"] for sv in saved_list}

    if search_text.strip():
        q = search_text.strip().lower()
        venues = [
            v for v in venues
            if q in v["name"].lower()
            or q in v.get("description", "").lower()
            or any(q in tag.lower() for tag in v.get("dietaryTags", []))
        ]

    tab_explore, tab_saved = st.tabs([f"🔎 Explore {sel_city} ({len(venues)})", f"❤️ Saved Wishlist ({len(saved_list)})"])

    with tab_explore:
        if venues:
            map_df = pd.DataFrame(
                [
                    {
                        "lat": v["coordinates"]["lat"],
                        "lon": v["coordinates"]["lng"],
                        "name": v["name"],
                    }
                    for v in venues
                ]
            )
            with st.expander("🗺️ Interactive Location Map", expanded=True):
                st.map(map_df, zoom=12)

            sym = c_meta.get("symbol", "€")
            for v in venues:
                vid = v["venueId"]
                is_saved = vid in saved_ids
                with st.container(border=True):
                    vc1, vc2, vc3 = st.columns([3.5, 1.2, 1.5])
                    tags_str = " ".join([f"`{t}`" for t in v.get("dietaryTags", [])])
                    vc1.markdown(
                        f"**{v['name']}** · `{v['category']}` · ⭐ {v['rating']}\n\n"
                        f"{v.get('description', '')}\n\n"
                        f"🕒 {v['hours']['open']}–{v['hours']['close']} {tags_str}"
                    )
                    vc2.metric("Per Person", fmt_money(v["pricePerPerson"], sym))
                    with vc3:
                        heart_label = "💔 Unsave" if is_saved else "❤️ Save"
                        if st.button(heart_label, key=f"save_btn_{vid}", use_container_width=True):
                            if is_saved:
                                svc.unsave_venue(user["id"], vid)
                            else:
                                svc.save_venue(user["id"], vid)
                            st.rerun()

                        if active_trip:
                            pin_day = st.selectbox("Day", [1, 2, 3], key=f"pin_day_{vid}", label_visibility="collapsed")
                            if st.button("📌 Pin to Trip", key=f"pin_btn_{vid}", type="primary", use_container_width=True):
                                slot_map = {
                                    "breakfast": ("09:00", "10:15"),
                                    "lunch": ("12:30", "14:00"),
                                    "dinner": ("19:30", "21:30"),
                                    "nightlife": ("22:00", "23:45"),
                                    "activity": ("10:30", "13:00"),
                                }
                                s_t, e_t = slot_map.get(v["category"], ("14:00", "15:30"))
                                try:
                                    svc.pin_venue_to_board(user["id"], active_trip["id"], vid, int(pin_day), s_t, e_t)
                                    st.success(f"Pinned {v['name']} to Day {pin_day}!")
                                except Exception as exc:
                                    st.error(str(exc))
        else:
            st.info("No venues match your current filters.")

    with tab_saved:
        if not saved_list:
            st.info("Your wishlist is empty. Click ❤️ Save on any venue while exploring!")
        else:
            for sv in saved_list:
                with st.container(border=True):
                    sc1, sc2, sc3 = st.columns([3.5, 1.2, 1.5])
                    sc1.markdown(f"**{sv['name']}** · `{sv['category']}` · ⭐ {sv['rating']}")
                    sc2.markdown(f"**{sv['price_per_person']:.2f}** / person")
                    if sc3.button("Remove", key=f"unsave_wish_{sv['venue_id']}", use_container_width=True):
                        svc.unsave_venue(user["id"], sv["venue_id"])
                        st.rerun()
                    if active_trip and sc3.button("📌 Pin to Day 1", key=f"pin_wish_{sv['venue_id']}", type="primary", use_container_width=True):
                        try:
                            svc.pin_venue_to_board(user["id"], active_trip["id"], sv["venue_id"], 1, "12:00", "13:30")
                            st.success(f"Pinned {sv['name']} to Day 1!")
                        except Exception as exc:
                            st.error(str(exc))


# ==============================================================================
# TRACK D: LIVE COLLABORATIVE WAR ROOM (BOARD, THREADS, POLLS, AI CONCIERGE)
# ==============================================================================

def render_war_room(user: Dict[str, Any], active_trip: Dict[str, Any]) -> None:
    trip_id = active_trip["id"]
    snap = svc.get_room_snapshot(user["id"], trip_id)
    sym = snap.get("currencySymbol", "€")
    user_role = snap.get("userRole", user["role"])
    is_leader = user_role in ("leader", "admin") or active_trip["creator_id"] == user["id"]

    # Header bar + live sync toggle
    hc1, hc2, hc3, hc4 = st.columns([3, 1.5, 1.5, 1.5])
    hc1.markdown(f"## 🗓️ {snap['title']} ({snap['destination']})")
    hc2.metric("Invite Code", active_trip["invite_code"])
    hc3.metric("Members", len(snap.get("members", [])))
    with hc4:
        live_on = st.toggle("🔄 Live Auto-Sync (3s)", value=st.session_state["live_sync"], key="live_sync_toggle")
        st.session_state["live_sync"] = live_on
        if st.button("Refresh Board", use_container_width=True):
            st.rerun()

    # Auto-refresh fragment when live_sync is enabled so 2 browser tabs stay synced
    if st.session_state["live_sync"]:
        @st.fragment(run_every=3)
        def _live_heartbeat():
            latest = svc.get_room_snapshot(user["id"], trip_id)
            st.caption(
                f"Live sync active · {len(latest.get('items', []))} board items · "
                f"{len(latest.get('messages', []))} messages · {len(latest.get('conflicts', []))} conflicts"
            )
            if len(latest.get("items", [])) != len(snap.get("items", [])) or len(latest.get("messages", [])) != len(snap.get("messages", [])):
                st.rerun(scope="app")

        _live_heartbeat()

    # Conflicts banner
    conflicts = snap.get("conflicts", [])
    if conflicts:
        for cf in conflicts:
            st.error(f"⚠️ **{cf.get('type', 'Conflict').upper()}**: {cf.get('message')}")

    # Budget Summary Row (Hamilton-Hare integer cents)
    budget_totals = snap.get("budgetTotals", {})
    if budget_totals:
        with st.expander("💳 Real-Time Integer-Cent Per-Person Itinerary Totals", expanded=False):
            cols = st.columns(max(1, len(snap.get("members", []))))
            for col, mem in zip(cols, snap.get("members", [])):
                uid = mem["userId"]
                cents = budget_totals.get(uid, budget_totals.get(str(uid), 0))
                col.metric(f"{mem['displayName']} ({mem['role']})", fmt_money(cents / 100.0, sym), f"Ceiling: {fmt_money(mem['budgetCeiling'], sym)}")

    # Main Split: Canvas Left (2.2) vs Concierge/Chat/Polls Right (1.1)
    canvas_col, side_col = st.columns([2.2, 1.1])

    with canvas_col:
        # Quick Pin Expander
        with st.expander(f"➕ Quick Pin Venue in {snap['destination']}", expanded=False):
            dest_venues = svc.get_destination_venues(snap["destination"], snap.get("country"))
            if dest_venues:
                v_map = {f"{v['name']} ({v['category']} · {fmt_money(v['pricePerPerson'], sym)})": v["venueId"] for v in dest_venues}
                with st.form("quick_pin_form"):
                    qp1, qp2, qp3, qp4 = st.columns([2.5, 1, 1, 1])
                    chosen_label = qp1.selectbox("Venue", list(v_map.keys()))
                    p_day = qp2.selectbox("Day", [1, 2, 3])
                    p_start = qp3.text_input("Start", value="12:30")
                    p_end = qp4.text_input("End", value="14:00")
                    if st.form_submit_button("Pin Venue to Board", type="primary"):
                        try:
                            svc.pin_venue_to_board(user["id"], trip_id, v_map[chosen_label], int(p_day), p_start, p_end)
                            st.success("Pinned venue!")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

        # 3-Day Canvas Columns
        day_cols = st.columns(3)
        items = snap.get("items", [])
        for day_idx, dcol in zip([1, 2, 3], day_cols):
            with dcol:
                st.markdown(f"### 📅 Day {day_idx}")
                day_items = sorted([i for i in items if int(i["dayIndex"]) == day_idx], key=lambda x: x.get("startMin", 0))
                if not day_items:
                    st.info(f"No activities on Day {day_idx} yet.")
                for it in day_items:
                    stage = it["lifecycleStage"]
                    badge_cls = f"badge-{stage}"
                    with st.container(border=True):
                        st.markdown(
                            f'<span class="badge {badge_cls}">{stage}</span> '
                            f'<span style="font-size:0.78rem;color:#64748B;">v{it["positionVersion"]} · {it["category"]}</span>',
                            unsafe_allow_html=True,
                        )
                        st.markdown(f"**{it['venueName']}**")
                        st.caption(f"🕒 {it['startTime']} – {it['endTime']}  |  💵 {fmt_money(it['pricePerPerson'], sym)}/pp")

                        if user_role != "viewer":
                            b1, b2, b3 = st.columns(3)
                            if stage != "locked" and is_leader:
                                if b1.button("🔒 Lock", key=f"lock_{it['id']}", use_container_width=True):
                                    try:
                                        svc.transition_board_item(user["id"], trip_id, it["id"], "locked")
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))
                            elif stage == "locked" and is_leader:
                                if b1.button("🔓 Unlock", key=f"unlock_{it['id']}", use_container_width=True):
                                    try:
                                        svc.transition_board_item(user["id"], trip_id, it["id"], "drafting")
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))

                            if stage != "locked" or is_leader:
                                if b2.button("🗑️ Remove", key=f"rem_{it['id']}", use_container_width=True):
                                    try:
                                        svc.remove_board_item(user["id"], trip_id, it["id"])
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))

                            with st.popover("↕️ Move"):
                                with st.form(f"move_form_{it['id']}"):
                                    new_d = st.selectbox("Day", [1, 2, 3], index=day_idx - 1)
                                    new_s = st.text_input("Start", value=it["startTime"])
                                    new_e = st.text_input("End", value=it["endTime"])
                                    if st.form_submit_button("Apply Move"):
                                        try:
                                            svc.move_board_item(
                                                user["id"],
                                                trip_id,
                                                it["id"],
                                                it["positionVersion"],
                                                int(new_d),
                                                new_s,
                                                new_e,
                                            )
                                            st.rerun()
                                        except Exception as exc:
                                            st.error(str(exc))

                        # Activity Discussion Thread (Track D)
                        comments = svc.get_item_comments(user["id"], trip_id, it["id"])
                        with st.expander(f"💬 Thread ({len(comments)})"):
                            for cm in comments:
                                st.markdown(f"**{cm['user_name']}**: {cm['content']}")
                            with st.form(f"comment_form_{it['id']}"):
                                c_txt = st.text_input("Reply", placeholder="Notes, booking link...", label_visibility="collapsed")
                                if st.form_submit_button("Post Note"):
                                    if c_txt.strip():
                                        try:
                                            svc.add_item_comment(user["id"], trip_id, it["id"], c_txt)
                                            st.rerun()
                                        except Exception as exc:
                                            st.error(str(exc))

    with side_col:
        tab_ai, tab_chat, tab_poll = st.tabs(["🤖 AI Concierge", "💬 Room Chat", "🗳️ Live Polls"])

        # --- AI Concierge ---
        with tab_ai:
            st.caption("Ask constraints-aware questions (budget, dietary, hours, 2 km radius).")
            with st.form("ai_ask_form"):
                q_text = st.text_area(
                    "Question",
                    placeholder=f"Where can we have a vegetarian dinner under 30 in {snap['destination']}?",
                    height=80,
                )
                if st.form_submit_button("Ask Grounded AI", type="primary", use_container_width=True):
                    if q_text.strip():
                        try:
                            ans = svc.ask_ai_concierge(user["id"], trip_id, q_text)
                            st.session_state["last_ai_response"] = ans
                        except Exception as exc:
                            st.error(str(exc))

            ai_res = st.session_state.get("last_ai_response")
            if ai_res:
                st.success(ai_res["answer"])
                if ai_res.get("sourceEvents"):
                    st.caption(f"Verified Sources: `{', '.join(ai_res['sourceEvents'])}` · Latency: {ai_res.get('latencyMs', 0)} ms")
                if ai_res.get("suggestedVenueId") and user_role != "viewer":
                    if st.button("📌 Pin Suggested Venue to Day 1", use_container_width=True, key="pin_ai_pick"):
                        try:
                            svc.pin_venue_to_board(user["id"], trip_id, ai_res["suggestedVenueId"], 1, "19:30", "21:30")
                            st.success("Pinned AI recommendation!")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

        # --- Room Chat ---
        with tab_chat:
            messages = snap.get("messages", [])
            chat_box = st.container(height=340)
            with chat_box:
                if not messages:
                    st.caption("No chat messages yet. Say hello to your group!")
                for m in messages:
                    prefix = "🤖 " if m["messageType"] == "ai_answer" else ""
                    st.markdown(f"**{prefix}{m['userName']}**: {m['content']}")
            with st.form("room_chat_form", clear_on_submit=True):
                msg_text = st.text_input("Message", placeholder="Message the war room...", label_visibility="collapsed")
                if st.form_submit_button("Send Message", use_container_width=True):
                    if msg_text.strip():
                        svc.send_chat_message(user["id"], trip_id, msg_text)
                        st.rerun()

        # --- Polls / Contested Slot Voting ---
        with tab_poll:
            active_vote = snap.get("activeVote")
            if active_vote and not active_vote.get("resolved"):
                st.info(f"**Active Poll** (`{active_vote['voteId']}`)")
                votes_dict = active_vote.get("votes", {})
                st.caption(f"Votes cast: {len(votes_dict)}")
                item_lookup = {it["id"]: it for it in items}
                for iid in active_vote.get("itemIds", []):
                    label = item_lookup.get(iid, {}).get("venueName", f"Item #{iid}")
                    count = sum(1 for chosen in votes_dict.values() if int(chosen) == int(iid))
                    pc1, pc2 = st.columns([2.5, 1])
                    pc1.markdown(f"**{label}** ({count} votes)")
                    if user_role != "viewer":
                        if pc2.button("Vote", key=f"vote_{iid}", use_container_width=True):
                            try:
                                svc.cast_poll_vote(user["id"], trip_id, int(iid))
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))
                if user_role in ("planner", "leader", "admin"):
                    if st.button("✅ Resolve Poll Winner Now", type="primary", use_container_width=True):
                        try:
                            svc.resolve_poll_now(user["id"], trip_id)
                            st.success("Poll resolved & winner locked!")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))
            else:
                st.caption("Start a live group vote on any 2+ itinerary items.")
                if len(items) >= 2 and user_role != "viewer":
                    item_options = {f"Day {i['dayIndex']}: {i['venueName']} (#{i['id']})": i["id"] for i in items}
                    with st.form("open_poll_form"):
                        picked = st.multiselect("Choose 2+ competing activities", list(item_options.keys()))
                        dur = st.slider("Timer (seconds)", 15, 180, 60)
                        if st.form_submit_button("Launch Live Poll", type="primary", use_container_width=True):
                            try:
                                svc.open_poll(user["id"], trip_id, [item_options[p] for p in picked], int(dur))
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))
                else:
                    st.info("Pin at least 2 items on the canvas to launch a poll.")


# ==============================================================================
# TRACKS E & G: MONEY (PRE-TRIP BUDGET ESTIMATOR + EXPENSE LEDGER & SETTLE UP)
# ==============================================================================

def render_money_hub(user: Dict[str, Any], active_trip: Optional[Dict[str, Any]], countries: List[Dict[str, Any]]) -> None:
    st.subheader("💰 Money Hub: Pre-Trip Estimator & Expense Settlement")

    tab_est, tab_exp = st.tabs(["🧮 Pre-Trip Budget Estimator (Track G)", "🧾 Expense Ledger & Settle Up (Track E)"])

    # --- PRE-TRIP BUDGET ESTIMATOR ---
    with tab_est:
        country_names = [c["country"] for c in countries] or ["Portugal", "Japan", "United States"]
        default_country = active_trip["country"] if active_trip and active_trip["country"] in country_names else country_names[0]
        c_idx = country_names.index(default_country)

        e1, e2, e3 = st.columns(3)
        est_country = e1.selectbox("Country", country_names, index=c_idx, key="est_country")
        c_meta = next((c for c in countries if c["country"] == est_country), {"cities": ["Lisbon"], "currency": "EUR", "symbol": "€"})
        est_city = e2.selectbox("City", c_meta.get("cities", ["Lisbon"]), key="est_city")
        currency_list = sorted({c["currency"] for c in countries} | {"EUR", "USD", "GBP", "JPY", "INR", "AUD", "CAD"})
        def_curr = c_meta.get("currency", "EUR")
        curr_idx = currency_list.index(def_curr) if def_curr in currency_list else 0
        est_currency = e3.selectbox("Display Currency", currency_list, index=curr_idx, key="est_currency")

        s1, s2, s3 = st.columns(3)
        est_days = s1.slider("Duration (Days)", 1, 30, 5, key="est_days")
        est_travelers = s2.slider("Number of Travelers", 1, 20, 3, key="est_travelers")
        est_style = s3.selectbox(
            "Travel Style",
            list(TRAVEL_STYLES.keys()),
            format_func=lambda k: TRAVEL_STYLES[k],
            index=1,
            key="est_style",
        )

        # Target user-entered budget ceiling comparison (Track G)
        target_budget = st.number_input(
            f"Your Target Group Budget ({est_currency}) — optional comparison",
            min_value=0.0,
            value=0.0,
            step=50.0,
        )

        est = svc.estimate_trip_budget(est_city, est_country, est_days, est_travelers, est_style, est_currency)
        sym = est["currency_symbol"]

        st.divider()
        m1, m2, m3 = st.columns(3)
        m1.metric("Projected Total Group Cost", fmt_money(est["total_trip_cost"], sym), est["currency"])
        m2.metric("Per-Person Total", fmt_money(est["per_person_total"], sym))
        m3.metric("Daily Per Person", fmt_money(est["per_person_total"] / max(1, est_days), sym))

        if target_budget > 0:
            diff = target_budget - est["total_trip_cost"]
            if diff >= 0:
                st.success(f"✅ Within your target budget by **{fmt_money(diff, sym)}**!")
            else:
                st.warning(f"⚠️ Exceeds your target budget by **{fmt_money(-diff, sym)}**. Consider 'budget' style or fewer days.")

        cat_df = pd.DataFrame(
            [{"Category": k.title(), f"Cost ({est_currency})": v} for k, v in est["category_totals"].items()]
        ).set_index("Category")
        st.bar_chart(cat_df)

        st.markdown("#### 💡 Local Logistics Tips")
        for tip in est.get("recommendations", []):
            st.markdown(f"- {tip}")

    # --- EXPENSE LEDGER & SETTLE UP ---
    with tab_exp:
        if not active_trip:
            st.info("Select or create a trip on the **Welcome & My Trips** tab to record shared expenses.")
            return

        trip_id = active_trip["id"]
        sym = active_trip.get("currency_symbol", "€")
        members = svc.get_trip_members(user["id"], trip_id)
        member_map = {m["user_id"]: m["display_name"] for m in members}

        col_rec, col_settle = st.columns([1.2, 1.3])
        with col_rec:
            st.markdown("#### ➕ Record Shared Expense")
            with st.form("expense_form", clear_on_submit=True):
                exp_title = st.text_input("Description", placeholder="e.g. Group Dinner at Taberna")
                ec1, ec2 = st.columns(2)
                exp_amt = ec1.number_input(f"Amount ({active_trip['currency']})", min_value=0.01, step=5.0, value=60.0)
                exp_cat = ec2.selectbox("Category", ["dining", "lodging", "activity", "transit", "other"])
                payer_options = list(member_map.keys()) or [user["id"]]
                payer_id = st.selectbox(
                    "Paid By",
                    payer_options,
                    format_func=lambda uid: member_map.get(uid, f"User {uid}"),
                )
                split_uids = st.multiselect(
                    "Split Equally Among",
                    payer_options,
                    default=payer_options,
                    format_func=lambda uid: member_map.get(uid, f"User {uid}"),
                )
                if st.form_submit_button("Save Expense (Hamilton-Hare Split)", type="primary", use_container_width=True):
                    if not exp_title.strip():
                        st.error("Please enter an expense description.")
                    elif not split_uids:
                        st.error("Select at least one traveler to split with.")
                    else:
                        try:
                            svc.record_expense(
                                user["id"], trip_id, exp_title, float(exp_amt), exp_cat, int(payer_id), [int(x) for x in split_uids]
                            )
                            st.success("Expense saved in exact integer cents!")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

        with col_settle:
            summary = svc.get_trip_expenses(user["id"], trip_id)
            st.metric("Total Group Expenses", fmt_money(summary["total_expenses"], sym), active_trip["currency"])

            st.markdown("#### 🤝 Pairwise Settlement Plan")
            plan = summary.get("settlement_plan", [])
            if not plan:
                st.success("All settled up! No outstanding balances.")
            else:
                for p in plan:
                    st.warning(f"**{p['from_user_name']}** pays **{p['to_user_name']}** → **{fmt_money(p['amount'], sym)}**")
                if st.button("✅ Mark All Debts as Settled", type="primary", use_container_width=True):
                    svc.settle_trip_expenses(user["id"], trip_id)
                    st.success("Marked all trip shares as settled!")
                    st.rerun()

            st.markdown("#### 📜 Expense History")
            expenses = summary.get("expenses", [])
            if not expenses:
                st.caption("No expenses recorded yet.")
            else:
                for ex in expenses:
                    st.markdown(
                        f"- **{ex['title']}** ({ex['category']}) — **{fmt_money(ex['amount'], sym)}** "
                        f"*paid by {ex['paid_by_name']}*"
                    )


# ==============================================================================
# TRACK F: PROFILE, ANALYTICS & ADMIN
# ==============================================================================

def render_profile_analytics_admin(user: Dict[str, Any], active_trip: Optional[Dict[str, Any]]) -> None:
    tab_prof, tab_ana, tab_admin = st.tabs(["👤 My Profile & Preferences", "📈 Trip Analytics", "🛡️ Admin & ML Release"])

    with tab_prof:
        st.subheader("Account & Travel Preferences")
        with st.form("profile_form"):
            p_name = st.text_input("Display Name", value=user["display_name"])
            p_ceiling = st.number_input("Daily Budget Ceiling", min_value=0, value=int(user["budget_ceiling"]))
            p_tags = st.multiselect("Dietary Requirements", DIETARY_OPTIONS, default=[t for t in user.get("dietary_tags", []) if t in DIETARY_OPTIONS])
            st.markdown("---")
            st.caption("Optional: Change Password")
            cur_pwd = st.text_input("Current Password", type="password")
            new_pwd = st.text_input("New Password (min 8 chars)", type="password")
            if st.form_submit_button("Save Profile Updates", type="primary"):
                try:
                    updated = svc.update_user_profile(
                        user_id=user["id"],
                        display_name=p_name,
                        budget_ceiling=int(p_ceiling),
                        dietary_tags=p_tags,
                        current_password=cur_pwd or None,
                        new_password=new_pwd or None,
                    )
                    st.session_state["user"] = updated
                    st.success("Profile updated successfully!")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    with tab_ana:
        st.subheader("Event-Log Reconciled Session Analytics")
        if not active_trip:
            st.info("Select an active trip room first to inspect its reconciled event analytics.")
        else:
            ana = svc.get_trip_analytics(user["id"], active_trip["id"])
            a1, a2, a3, a4 = st.columns(4)
            a1.metric("Planning Duration", f"{ana['planningDurationMinutes']} min")
            a2.metric("Peak Concurrent Planners", ana["peakConcurrentPlanners"])
            a3.metric("AI Questions Asked", ana["aiQuestionsCount"])
            a4.metric("Conflicts Flagged / Resolved", f"{ana['conflictsFlagged']} / {ana['conflictsResolved']}")

            breakdown = ana.get("perPersonBreakdown", {})
            if breakdown:
                st.markdown("#### Per-Person Estimated Share Breakdown")
                st.json(breakdown)

    with tab_admin:
        st.subheader("Admin Catalog Upload & Recommender Training")
        if user["role"] != "admin":
            st.warning(f"Your role is `{user['role']}`. Sign in with an `admin` account (`admin@warroom.local`) to upload venue catalogs or retrain the ML recommender.")
        else:
            if st.button("🧠 Retrain Hybrid Recommender Model", type="primary"):
                try:
                    res = svc.admin_retrain_recommender(user["id"])
                    st.success(f"Retrained successfully! Precision@5 = **{res.get('precision_at_5', res)}**")
                except Exception as exc:
                    st.error(str(exc))

            st.markdown("#### Batch Upload Validated Venues (JSON)")
            dest_name = st.text_input("Target Destination", value="Lisbon")
            sample_json = json.dumps(
                [
                    {
                        "venueId": "v_custom_01",
                        "name": "Example Sunset Terrace",
                        "category": "dinner",
                        "pricePerPerson": 28.0,
                        "dietaryTags": ["vegetarian"],
                        "hours": {"open": "18:00", "close": "23:00"},
                        "coordinates": {"lat": 38.7139, "lng": -9.1394},
                        "rating": 4.7,
                        "description": "Validated venue example.",
                    }
                ],
                indent=2,
            )
            raw_json = st.text_area("Venues JSON Array", value=sample_json, height=220)
            if st.button("Validate & Upload Batch"):
                try:
                    rows = json.loads(raw_json)
                    res = svc.admin_upload_venues(user["id"], dest_name, rows)
                    st.success(f"Uploaded {res['venuesProcessed']} venue(s) to {res['destination']}.")
                except Exception as exc:
                    st.error(f"Validation / Upload Failed: {exc}")


# ==============================================================================
# MAIN APP SHELL
# ==============================================================================

def main() -> None:
    user = st.session_state.get("user")
    if not user:
        render_auth_gate()
        return

    my_trips = svc.list_my_trips(user["id"])
    countries = svc.list_countries()

    # Maintain valid active trip selection
    active_trip_id = st.session_state.get("active_trip_id")
    active_trip = next((t for t in my_trips if t["id"] == active_trip_id), None)
    if not active_trip and my_trips:
        active_trip = my_trips[0]
        st.session_state["active_trip_id"] = active_trip["id"]

    # Sidebar Navigation & Session Summary
    with st.sidebar:
        st.markdown("## 🧭 AI Trip War Room")
        st.markdown(
            f"**{user['display_name']}**  \n"
            f"`{user['email']}`  \n"
            f'<span class="badge badge-role">{user["role"]}</span>',
            unsafe_allow_html=True,
        )
        st.divider()

        if my_trips:
            trip_labels = {t["id"]: f"{t['title']} ({t['destination']} · {t['invite_code']})" for t in my_trips}
            idx = [t["id"] for t in my_trips].index(active_trip["id"]) if active_trip else 0
            chosen_tid = st.selectbox(
                "Active Trip War Room",
                options=[t["id"] for t in my_trips],
                index=idx,
                format_func=lambda tid: trip_labels[tid],
            )
            if chosen_tid != st.session_state.get("active_trip_id"):
                st.session_state["active_trip_id"] = chosen_tid
                st.rerun()
        else:
            st.info("No active trips yet.")

        nav_page = st.radio(
            "Workspace View",
            [
                "🏠 Welcome & My Trips",
                "🗓️ Live War Room",
                "🌍 Discovery & Wishlist",
                "💰 Budget & Expenses",
                "⚙️ Profile, Analytics & Admin",
            ],
        )

        st.divider()
        if st.button("Sign Out", use_container_width=True):
            st.session_state["user"] = None
            st.session_state["tokens"] = None
            st.session_state["active_trip_id"] = None
            st.rerun()

    # Route selected view
    if nav_page == "🏠 Welcome & My Trips":
        render_landing_and_trips(user, my_trips, countries)
    elif nav_page == "🗓️ Live War Room":
        if not active_trip:
            st.warning("Create or join a trip on **Welcome & My Trips** first!")
            render_landing_and_trips(user, my_trips, countries)
        else:
            render_war_room(user, active_trip)
    elif nav_page == "🌍 Discovery & Wishlist":
        render_discovery(user, active_trip, countries)
    elif nav_page == "💰 Budget & Expenses":
        render_money_hub(user, active_trip, countries)
    elif nav_page == "⚙️ Profile, Analytics & Admin":
        render_profile_analytics_admin(user, active_trip)


if __name__ == "__main__":
    main()
