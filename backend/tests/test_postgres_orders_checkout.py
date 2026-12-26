"""Automated customer order & checkout integration tests against PostgreSQL.

SAFETY GUARANTEES:
- Strictly requires TEST_DATABASE_URL (never falls back to DATABASE_URL or SQLite).
- Never prints database URLs, passwords, JWTs, or secrets.
- Never uses `with TestClient(app):` so FastAPI lifespan never runs or touches SQLite.
- Overrides `get_db` with the PostgreSQL test session factory only.
- Uses unique temporary test accounts and cleans up all test records in `finally:`.
- Never modifies or deletes existing restaurant or dish records.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload, sessionmaker

from app import main as main_module
from app.config import get_settings
from app.database import create_db_engine, get_db
from app.models.cart import Cart, CartItem
from app.models.catalog import Dish, Restaurant
from app.models.enums import OrderStatus
from app.models.governance import RestaurantAssignment
from app.models.order import Order, OrderConfirmation, OrderItem, OrderNotification
from app.models.user import User
from app.security import hash_password


def _load_test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping live PostgreSQL order tests.")
    lowered = url.lower()
    if not lowered.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        pytest.fail("TEST_DATABASE_URL must be a PostgreSQL connection URL (value redacted).")
    return url


def _cleanup_test_records(SessionFactory: sessionmaker, user_ids: list[str]) -> None:
    """Remove all records created by temporary test users without touching restaurants/dishes."""
    if not user_ids:
        return
    with SessionFactory() as db:
        try:
            order_ids = list(
                db.scalars(select(Order.id).where(Order.user_id.in_(user_ids))).all()
            )
            if order_ids:
                db.execute(delete(OrderNotification).where(OrderNotification.order_id.in_(order_ids)))
                db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
            db.execute(delete(OrderNotification).where(OrderNotification.user_id.in_(user_ids)))
            db.execute(delete(Order).where(Order.user_id.in_(user_ids)))
            db.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(user_ids)))
            db.execute(delete(CartItem).where(CartItem.user_id.in_(user_ids)))
            db.execute(delete(Cart).where(Cart.user_id.in_(user_ids)))
            db.execute(delete(RestaurantAssignment).where(RestaurantAssignment.user_id.in_(user_ids)))
            db.execute(delete(User).where(User.id.in_(user_ids)))
            db.commit()
        except Exception:
            db.rollback()
            raise


@pytest.fixture()
def pg_order_env():
    """Provide isolated PostgreSQL test client, session factory, and an open approved restaurant with 2 dishes."""
    test_url = _load_test_database_url()
    engine = create_db_engine(test_url)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.fail("TEST_DATABASE_URL did not resolve to the PostgreSQL dialect (value redacted).")

    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    # Read-only lookup of an existing approved, open restaurant with >= 2 available veg dishes.
    with TestingSession() as db:
        open_restaurants = db.scalars(
            select(Restaurant)
            .where(
                Restaurant.approval_status == "approved",
                Restaurant.is_open.is_(True),
            )
            .order_by(Restaurant.id.asc())
        ).all()

        selected_restaurant: Restaurant | None = None
        selected_dishes: list[Dish] = []
        for rest in open_restaurants:
            dishes = db.scalars(
                select(Dish)
                .where(
                    Dish.restaurant_id == rest.id,
                    Dish.is_available.is_(True),
                    Dish.veg_type == "veg",
                )
                .order_by(Dish.id.asc())
            ).all()
            if len(dishes) >= 2:
                selected_restaurant = rest
                selected_dishes = dishes[:2]
                break

    if selected_restaurant is None or len(selected_dishes) < 2:
        engine.dispose()
        pytest.fail(
            "TEST_DATABASE_URL must already contain at least one approved, open restaurant "
            "with 2 available veg dishes."
        )

    created_user_ids: list[str] = []

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    main_module.app.dependency_overrides[get_db] = override_get_db
    # Intentionally NOT using `with TestClient(app):` so lifespan never runs or connects to SQLite.
    client = TestClient(main_module.app)

    def create_customer(city: str) -> tuple[dict[str, str], str]:
        tag = uuid4().hex[:12]
        email = f"pg-order-cust-{tag}@example.com"
        password = f"PgOrderPass-{tag}!"
        resp = client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": password,
                "full_name": f"PG Order Customer {tag}",
                "address": f"Test Street 1, {city}",
                "city": city,
                "diet": "nonveg",
                "allergens": [],
            },
        )
        assert resp.status_code == 201, f"Customer signup failed with {resp.status_code}"
        body = resp.json()
        user_id = body["user"]["id"]
        created_user_ids.append(user_id)
        return {"Authorization": f"Bearer {body['access_token']}"}, user_id

    def create_assigned_manager(restaurant_id: str, city: str) -> tuple[dict[str, str], str]:
        tag = uuid4().hex[:12]
        email = f"pg-order-mgr-{tag}@example.com"
        password = f"PgMgrPass-{tag}!"
        with TestingSession() as db:
            mgr = User(
                email=email,
                password_hash=hash_password(password),
                full_name=f"PG Test Manager {tag}",
                city=city,
                diet="veg",
                allergens=[],
                role="restaurant_manager",
                is_active=True,
                is_eval_user=False,
            )
            db.add(mgr)
            db.flush()
            # Insert directly into restaurant_assignments so restaurants.owner_user_id is never touched.
            db.add(
                RestaurantAssignment(
                    user_id=mgr.id,
                    restaurant_id=restaurant_id,
                    assignment_role="restaurant_manager",
                    assigned_by_user_id=None,
                )
            )
            db.commit()
            mgr_id = mgr.id
            created_user_ids.append(mgr_id)

        login = client.post("/api/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, f"Manager login failed with {login.status_code}"
        return {"Authorization": f"Bearer {login.json()['access_token']}"}, mgr_id

    try:
        yield {
            "client": client,
            "Session": TestingSession,
            "restaurant": selected_restaurant,
            "dishes": selected_dishes,
            "create_customer": create_customer,
            "create_assigned_manager": create_assigned_manager,
        }
    finally:
        main_module.app.dependency_overrides.clear()
        try:
            _cleanup_test_records(TestingSession, created_user_ids)
        finally:
            engine.dispose()


def _add_and_preview(
    client: TestClient,
    headers: dict[str, str],
    dish_quantities: list[tuple[str, int]],
    delivery_address: str,
) -> dict:
    for dish_id, qty in dish_quantities:
        res = client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": dish_id, "quantity": qty},
        )
        assert res.status_code == 201, f"Adding dish {dish_id} failed: {res.status_code} {res.text}"

    prev = client.post(
        "/api/orders/preview",
        headers=headers,
        json={"delivery_address": delivery_address},
    )
    assert prev.status_code == 200, f"Preview failed: {prev.status_code} {prev.text}"
    return prev.json()


def test_pg_order_preview_checkout_persistence_and_pricing(pg_order_env):
    client = pg_order_env["client"]
    Session = pg_order_env["Session"]
    rest: Restaurant = pg_order_env["restaurant"]
    d1, d2 = pg_order_env["dishes"]
    headers, user_id = pg_order_env["create_customer"](rest.city)

    delivery_addr = f"42 MG Road, {rest.city}"
    preview = _add_and_preview(client, headers, [(d1.id, 2), (d2.id, 1)], delivery_addr)

    expected_subtotal = (d1.price * 2) + (d2.price * 1)
    expected_fee = get_settings().delivery_base_fee  # no user lat/lng supplied
    expected_total = expected_subtotal + expected_fee

    assert preview["restaurant_id"] == rest.id
    assert preview["restaurant_name"] == rest.name
    assert preview["delivery_address"] == delivery_addr
    assert preview["subtotal"] == expected_subtotal
    assert preview["delivery_fee"] == expected_fee
    assert preview["total_amount"] == expected_total
    assert preview["requires_explicit_confirmation"] is True
    assert preview["confirmation_id"]
    assert preview["expires_at"]
    assert len(preview["items"]) == 2

    # Unconfirmed placement must be rejected (400)
    unconfirmed = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "confirmed": False},
    )
    assert unconfirmed.status_code == 400

    # Confirmed checkout succeeds (201)
    placed = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "confirmed": True},
    )
    assert placed.status_code == 201, placed.text
    order_data = placed.json()
    order_id = order_data["id"]

    assert order_data["user_id"] == user_id
    assert order_data["restaurant_id"] == rest.id
    assert order_data["restaurant_name"] == rest.name
    assert order_data["status"] == OrderStatus.PLACED.value
    assert order_data["delivery_address"] == delivery_addr
    assert order_data["subtotal"] == expected_subtotal
    assert order_data["delivery_fee"] == expected_fee
    assert order_data["total_amount"] == expected_total

    items_by_dish = {i["dish_id"]: i for i in order_data["items"]}
    assert set(items_by_dish.keys()) == {d1.id, d2.id}
    assert items_by_dish[d1.id]["quantity"] == 2
    assert items_by_dish[d1.id]["unit_price"] == d1.price
    assert items_by_dish[d1.id]["line_total"] == d1.price * 2
    assert items_by_dish[d2.id]["quantity"] == 1
    assert items_by_dish[d2.id]["unit_price"] == d2.price
    assert items_by_dish[d2.id]["line_total"] == d2.price

    # Direct PostgreSQL persistence check
    with Session() as db:
        db_order = db.scalar(
            select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
        )
        assert db_order is not None
        assert db_order.user_id == user_id
        assert db_order.restaurant_id == rest.id
        assert db_order.status == OrderStatus.PLACED.value
        assert db_order.subtotal == expected_subtotal
        assert db_order.delivery_fee == expected_fee
        assert db_order.total_amount == expected_total
        assert len(db_order.items) == 2

        conf = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_id == preview["confirmation_id"]
            )
        )
        assert conf is not None and conf.used_at is not None

    # Cart is emptied after checkout
    cart_after = client.get("/api/cart", headers=headers)
    assert cart_after.status_code == 200
    assert cart_after.json()["items"] == []
    assert cart_after.json()["item_count"] == 0

    # Reusing the same confirmation_id is rejected (409)
    replay = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "confirmed": True},
    )
    assert replay.status_code == 409


def test_pg_order_history_detail_and_customer_isolation(pg_order_env):
    client = pg_order_env["client"]
    rest: Restaurant = pg_order_env["restaurant"]
    d1, _ = pg_order_env["dishes"]

    cust_a_h, cust_a_id = pg_order_env["create_customer"](rest.city)
    cust_b_h, _ = pg_order_env["create_customer"](rest.city)

    prev = _add_and_preview(client, cust_a_h, [(d1.id, 1)], f"10 Residency Rd, {rest.city}")
    placed = client.post(
        "/api/orders",
        headers=cust_a_h,
        json={"confirmation_id": prev["confirmation_id"], "confirmed": True},
    )
    assert placed.status_code == 201
    order_id = placed.json()["id"]

    # Customer A sees order in history and individual fetch
    hist_a = client.get("/api/orders", headers=cust_a_h)
    assert hist_a.status_code == 200
    ids_a = [o["id"] for o in hist_a.json()]
    assert order_id in ids_a
    assert len(ids_a) == len(set(ids_a))

    detail_a = client.get(f"/api/orders/{order_id}", headers=cust_a_h)
    assert detail_a.status_code == 200
    assert detail_a.json()["id"] == order_id
    assert detail_a.json()["user_id"] == cust_a_id

    # Customer B cannot see, fetch, or cancel Customer A's order
    hist_b = client.get("/api/orders", headers=cust_b_h)
    assert hist_b.status_code == 200
    assert all(o["id"] != order_id for o in hist_b.json())
    assert client.get(f"/api/orders/{order_id}", headers=cust_b_h).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", headers=cust_b_h).status_code == 404


def test_pg_empty_cart_invalid_and_expired_confirmation_rejected(pg_order_env):
    client = pg_order_env["client"]
    Session = pg_order_env["Session"]
    rest: Restaurant = pg_order_env["restaurant"]
    d1, _ = pg_order_env["dishes"]
    headers, _ = pg_order_env["create_customer"](rest.city)

    # Empty cart preview fails (400)
    empty_prev = client.post("/api/orders/preview", headers=headers, json={})
    assert empty_prev.status_code == 400

    # Invalid confirmation_id fails (400)
    bad_place = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": "nonexistent-confirmation-id", "confirmed": True},
    )
    assert bad_place.status_code == 400

    # Expired confirmation_id fails (400)
    prev = _add_and_preview(client, headers, [(d1.id, 1)], f"12 Park St, {rest.city}")
    with Session() as db:
        conf = db.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.confirmation_id == prev["confirmation_id"]
            )
        )
        assert conf is not None
        conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=60)
        db.add(conf)
        db.commit()

    exp_place = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": prev["confirmation_id"], "confirmed": True},
    )
    assert exp_place.status_code == 400


def test_pg_order_cancellation_and_permitted_status_transitions(pg_order_env):
    client = pg_order_env["client"]
    rest: Restaurant = pg_order_env["restaurant"]
    d1, _ = pg_order_env["dishes"]
    cust_h, _ = pg_order_env["create_customer"](rest.city)
    mgr_h, _ = pg_order_env["create_assigned_manager"](rest.id, rest.city)

    # 1. Customer can cancel a PLACED order -> CANCELLED; repeating cancel fails (409)
    p1 = _add_and_preview(client, cust_h, [(d1.id, 1)], f"1 Cancel Ave, {rest.city}")
    o1 = client.post(
        "/api/orders",
        headers=cust_h,
        json={"confirmation_id": p1["confirmation_id"], "confirmed": True},
    ).json()
    c1 = client.post(f"/api/orders/{o1['id']}/cancel", headers=cust_h)
    assert c1.status_code == 200 and c1.json()["status"] == OrderStatus.CANCELLED.value
    assert client.post(f"/api/orders/{o1['id']}/cancel", headers=cust_h).status_code == 409

    # 2. Assigned manager can reject a PLACED order -> REJECTED
    p2 = _add_and_preview(client, cust_h, [(d1.id, 1)], f"2 Reject Ave, {rest.city}")
    o2 = client.post(
        "/api/orders",
        headers=cust_h,
        json={"confirmation_id": p2["confirmation_id"], "confirmed": True},
    ).json()
    rej = client.patch(
        f"/api/restaurant/orders/{o2['id']}/status",
        headers=mgr_h,
        json={"status": OrderStatus.REJECTED.value},
    )
    assert rej.status_code == 200 and rej.json()["status"] == OrderStatus.REJECTED.value
    assert client.post(f"/api/orders/{o2['id']}/cancel", headers=cust_h).status_code == 409

    # 3. Full permitted lifecycle + invalid skip rejected + cancel blocked once PREPARING
    p3 = _add_and_preview(client, cust_h, [(d1.id, 1)], f"3 Lifecycle Ave, {rest.city}")
    o3 = client.post(
        "/api/orders",
        headers=cust_h,
        json={"confirmation_id": p3["confirmation_id"], "confirmed": True},
    ).json()
    oid = o3["id"]

    # Skipping PLACED -> DELIVERED is forbidden (409)
    bad_skip = client.patch(
        f"/api/restaurant/orders/{oid}/status",
        headers=mgr_h,
        json={"status": OrderStatus.DELIVERED.value},
    )
    assert bad_skip.status_code == 409

    # Progress through PLACED -> ACCEPTED -> PREPARING -> READY_FOR_PICKUP -> OUT_FOR_DELIVERY -> DELIVERED
    for next_status in (
        OrderStatus.ACCEPTED,
        OrderStatus.PREPARING,
        OrderStatus.READY_FOR_PICKUP,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
    ):
        upd = client.patch(
            f"/api/restaurant/orders/{oid}/status",
            headers=mgr_h,
            json={"status": next_status.value},
        )
        assert upd.status_code == 200, f"Transition to {next_status.value} failed: {upd.status_code} {upd.text}"
        assert upd.json()["status"] == next_status.value

        # Customer sees the live status immediately
        cust_view = client.get(f"/api/orders/{oid}", headers=cust_h)
        assert cust_view.status_code == 200
        assert cust_view.json()["status"] == next_status.value

        # Once PREPARING, customer cancellation must be rejected (409)
        if next_status == OrderStatus.PREPARING:
            assert client.post(f"/api/orders/{oid}/cancel", headers=cust_h).status_code == 409

    # Notifications persisted in PostgreSQL and visible to customer
    notes = client.get("/api/orders/notifications", headers=cust_h)
    assert notes.status_code == 200
    oid_note_statuses = {n["status"] for n in notes.json() if n["order_id"] == oid}
    assert oid_note_statuses == {
        OrderStatus.ACCEPTED.value,
        OrderStatus.PREPARING.value,
        OrderStatus.READY_FOR_PICKUP.value,
        OrderStatus.OUT_FOR_DELIVERY.value,
        OrderStatus.DELIVERED.value,
    }
