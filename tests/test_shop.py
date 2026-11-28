import pytest

from tests.helpers import DECLINED, MASTERCARD, add_card, pay

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
ADDRESS = {"address": "12 Tahrir St, Apt 4", "city": "Cairo", "phone": "+20 100 123 4567"}


def create_product(client, admin, category="rackets", name="Bullpadel Vertex 04", price=450000, variants=None, brand="Bullpadel"):
    r = client.post(
        "/admin/shop/products",
        headers=admin,
        json={
            "category": category,
            "name": name,
            "brand": brand,
            "price_piasters": price,
            "variants": variants or [{"label": "Standard", "stock": 5}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def catalog(client, admin_headers):
    racket = create_product(client, admin_headers)
    shoes = create_product(
        client, admin_headers, "shoes", "Asics Gel Padel Pro", 280000,
        [{"label": "41", "stock": 2}, {"label": "42", "stock": 1}], brand="Asics",
    )
    shirt = create_product(
        client, admin_headers, "wear", "Padelak Tee", 65000,
        [{"label": "M", "stock": 0}], brand="Padelak",
    )
    return {"racket": racket, "shoes": shoes, "shirt": shirt}


def variant(product, label="Standard"):
    return next(v["id"] for v in product["variants"] if v["label"] == label)


def stock_of(client, admin, product_id, label="Standard"):
    p = next(p for p in client.get("/admin/shop/products", headers=admin).json() if p["id"] == product_id)
    return next(v["stock"] for v in p["variants"] if v["label"] == label)


# ---------- catalog ----------


def test_browse_filter_search_sort(client, catalog):
    all_items = client.get("/shop/products").json()
    assert len(all_items) == 3
    rackets = client.get("/shop/products", params={"category": "rackets"}).json()
    assert [p["name"] for p in rackets] == ["Bullpadel Vertex 04"]
    assert client.get("/shop/products", params={"q": "asics"}).json()[0]["category"] == "shoes"
    cheap_first = client.get("/shop/products", params={"sort": "price_asc"}).json()
    assert [p["price_piasters"] for p in cheap_first] == [65000, 280000, 450000]
    shirt = next(p for p in all_items if p["category"] == "wear")
    assert shirt["in_stock"] is False


def test_product_page_shows_sizes(client, catalog):
    page = client.get(f"/shop/products/{catalog['shoes']['id']}").json()
    assert [(v["label"], v["in_stock"]) for v in page["variants"]] == [("41", True), ("42", True)]
    assert "stock" not in page["variants"][0]  # exact stock stays private


def test_hidden_product_not_shown(client, admin_headers, catalog):
    pid = catalog["racket"]["id"]
    client.patch(f"/admin/shop/products/{pid}", headers=admin_headers, json={"is_active": False})
    assert client.get(f"/shop/products/{pid}").status_code == 404
    assert len(client.get("/shop/products").json()) == 2


def test_only_admins_manage_products(client, players):
    p1, _ = players
    r = client.post("/admin/shop/products", headers=p1, json={})
    assert r.status_code == 403


def test_duplicate_sizes_rejected(client, admin_headers):
    r = client.post(
        "/admin/shop/products",
        headers=admin_headers,
        json={"category": "shoes", "name": "Shoe X", "price_piasters": 100,
              "variants": [{"label": "42", "stock": 1}, {"label": "42", "stock": 2}]},
    )
    assert r.status_code == 422


def test_product_images(client, admin_headers, catalog):
    pid = catalog["racket"]["id"]
    r = client.post(f"/admin/shop/products/{pid}/images", headers=admin_headers,
                    files={"file": ("r.png", PNG, "image/png")})
    assert r.status_code == 201
    url = r.json()["images"][0]["url"]
    assert url.startswith(f"/media/products/{pid}/")
    assert client.get(f"/shop/products/{pid}").json()["image_url"] == url
    image_id = r.json()["images"][0]["id"]
    assert client.delete(f"/admin/shop/images/{image_id}", headers=admin_headers).status_code == 204
    assert client.get(f"/shop/products/{pid}").json()["image_url"] is None


# ---------- cart ----------


def test_cart_add_update_remove(client, players, catalog):
    p1, _ = players
    racket, shoes = variant(catalog["racket"]), variant(catalog["shoes"], "41")
    client.put(f"/cart/items/{racket}", headers=p1, json={"quantity": 1})
    cart = client.put(f"/cart/items/{shoes}", headers=p1, json={"quantity": 2}).json()
    assert [(i["name"], i["variant_label"], i["quantity"]) for i in cart["items"]] == [
        ("Bullpadel Vertex 04", "Standard", 1),
        ("Asics Gel Padel Pro", "41", 2),
    ]
    assert cart["subtotal_piasters"] == 450000 + 2 * 280000
    assert cart["delivery_fee_piasters"] == 5000
    assert cart["total_piasters"] == 450000 + 560000 + 5000

    cart = client.delete(f"/cart/items/{racket}", headers=p1).json()
    assert len(cart["items"]) == 1
    client.delete(f"/cart/items/{shoes}", headers=p1)
    empty = client.get("/cart", headers=p1).json()
    assert empty == {"items": [], "subtotal_piasters": 0, "delivery_fee_piasters": 0, "total_piasters": 0}


def test_cart_limits(client, players, catalog):
    p1, _ = players
    assert client.put(f"/cart/items/{variant(catalog['shoes'], '42')}", headers=p1, json={"quantity": 2}).json()["detail"] == "Only 1 left"
    assert client.put(f"/cart/items/{variant(catalog['shirt'], 'M')}", headers=p1, json={"quantity": 1}).status_code == 409
    assert client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p1, json={"quantity": 11}).status_code == 422
    assert client.put("/cart/items/99999", headers=p1, json={"quantity": 1}).status_code == 404


def test_carts_are_private(client, players, catalog):
    p1, p2 = players
    client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p1, json={"quantity": 1})
    assert client.get("/cart", headers=p2).json()["items"] == []


# ---------- checkout & pay ----------


def test_buy_from_cart(client, players, admin_headers, catalog, frozen):
    p1, _ = players
    add_card(client, p1)
    shoes = catalog["shoes"]
    client.put(f"/cart/items/{variant(shoes, '41')}", headers=p1, json={"quantity": 2})
    client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p1, json={"quantity": 1})

    order = client.post("/cart/checkout", headers=p1, json=ADDRESS)
    assert order.status_code == 201
    order = order.json()
    assert order["total_piasters"] == 560000 + 450000 + 5000
    assert order["delivery_fee_piasters"] == 5000 and order["delivery_city"] == "Cairo"
    assert [i["description"] for i in order["items"]] == ["Asics Gel Padel Pro (41)", "Bullpadel Vertex 04"]
    assert order["items"][0]["quantity"] == 2 and order["items"][0]["unit_price_piasters"] == 280000
    # nothing is taken from stock until payment
    assert stock_of(client, admin_headers, shoes["id"], "41") == 2

    paid = pay(client, p1, order["id"]).json()
    assert paid["status"] == "paid" and paid["shipping_status"] == "to_ship"
    assert stock_of(client, admin_headers, shoes["id"], "41") == 0
    assert stock_of(client, admin_headers, catalog["racket"]["id"]) == 4
    assert client.get("/cart", headers=p1).json()["items"] == []
    page = client.get(f"/shop/products/{shoes['id']}").json()
    assert [v["in_stock"] for v in page["variants"]] == [False, True]


def test_empty_cart_and_bad_address(client, players, catalog):
    p1, _ = players
    assert client.post("/cart/checkout", headers=p1, json=ADDRESS).status_code == 422
    client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p1, json={"quantity": 1})
    assert client.post("/cart/checkout", headers=p1, json={**ADDRESS, "phone": "call me"}).status_code == 422


def test_declined_card_puts_stock_back(client, players, admin_headers, catalog, frozen):
    p1, _ = players
    add_card(client, p1, DECLINED)
    add_card(client, p1, MASTERCARD)
    cards = client.get("/me/payment-methods", headers=p1).json()
    good = next(c["id"] for c in cards if c["last4"] == "4444")
    client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p1, json={"quantity": 3})
    order = client.post("/cart/checkout", headers=p1, json=ADDRESS).json()

    assert pay(client, p1, order["id"]).status_code == 402  # default card is the declined one
    assert stock_of(client, admin_headers, catalog["racket"]["id"]) == 5
    assert len(client.get("/cart", headers=p1).json()["items"]) == 1

    assert pay(client, p1, order["id"], good).json()["status"] == "paid"
    assert stock_of(client, admin_headers, catalog["racket"]["id"]) == 2


def test_last_item_goes_to_first_payer(client, players, admin_headers, catalog, frozen):
    p1, p2 = players
    last = variant(catalog["shoes"], "42")  # stock 1
    orders = []
    for p in (p1, p2):
        add_card(client, p)
        client.put(f"/cart/items/{last}", headers=p, json={"quantity": 1})
        orders.append(client.post("/cart/checkout", headers=p, json=ADDRESS).json())

    assert pay(client, p1, orders[0]["id"]).json()["status"] == "paid"
    late = pay(client, p2, orders[1]["id"])
    assert late.status_code == 409 and "out of stock" in late.json()["detail"]
    assert client.get(f"/orders/{orders[1]['id']}", headers=p2).json()["status"] == "cancelled"
    assert stock_of(client, admin_headers, catalog["shoes"]["id"], "42") == 0
    # p2 was never charged
    assert client.get("/me/orders", headers=p2).json()[0]["paid_at"] is None


def test_price_change_does_not_affect_existing_order(client, players, admin_headers, catalog, frozen):
    p1, _ = players
    add_card(client, p1)
    client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p1, json={"quantity": 1})
    order = client.post("/cart/checkout", headers=p1, json=ADDRESS).json()
    client.patch(f"/admin/shop/products/{catalog['racket']['id']}", headers=admin_headers, json={"price_piasters": 999999})
    assert pay(client, p1, order["id"]).json()["total_piasters"] == 455000


# ---------- fulfilment ----------


def _paid_order(client, p, catalog, qty=1):
    add_card(client, p)
    client.put(f"/cart/items/{variant(catalog['racket'])}", headers=p, json={"quantity": qty})
    order = client.post("/cart/checkout", headers=p, json=ADDRESS).json()
    return pay(client, p, order["id"]).json()


def test_shipping_flow(client, players, admin_headers, catalog, frozen):
    p1, _ = players
    order = _paid_order(client, p1, catalog)
    todo = client.get("/admin/shop/orders", headers=admin_headers, params={"shipping_status": "to_ship"}).json()
    assert [o["id"] for o in todo] == [order["id"]] and todo[0]["delivery_phone"] == "+20 100 123 4567"

    url = f"/admin/shop/orders/{order['id']}/shipping"
    assert client.post(url, headers=admin_headers, json={"status": "delivered"}).status_code == 409  # can't skip
    assert client.post(url, headers=admin_headers, json={"status": "shipped"}).json()["shipping_status"] == "shipped"
    assert client.post(url, headers=admin_headers, json={"status": "delivered"}).json()["shipping_status"] == "delivered"
    assert client.get(f"/orders/{order['id']}", headers=p1).json()["shipping_status"] == "delivered"
    assert client.post(url, headers=p1, json={"status": "shipped"}).status_code == 403


def test_admin_cancel_refunds_and_restocks(client, players, admin_headers, catalog, frozen, session_factory):
    from app.models import Refund

    p1, _ = players
    order = _paid_order(client, p1, catalog, qty=2)
    assert stock_of(client, admin_headers, catalog["racket"]["id"]) == 3
    r = client.post(f"/admin/shop/orders/{order['id']}/cancel", headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "refunded" and r.json()["shipping_status"] == "cancelled"
    assert stock_of(client, admin_headers, catalog["racket"]["id"]) == 5
    with session_factory() as db:
        assert sum(x.amount_piasters for x in db.query(Refund).all()) == 2 * 450000 + 5000


def test_cannot_cancel_after_shipping(client, players, admin_headers, catalog, frozen):
    p1, _ = players
    order = _paid_order(client, p1, catalog)
    client.post(f"/admin/shop/orders/{order['id']}/shipping", headers=admin_headers, json={"status": "shipped"})
    assert client.post(f"/admin/shop/orders/{order['id']}/cancel", headers=admin_headers).status_code == 409
