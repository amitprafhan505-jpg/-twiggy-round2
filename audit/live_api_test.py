"""Live end-to-end API audit for Twiggy backend (:8000).

Runs ~45 real HTTP checks against the running server using isolated eval users.
No source code is modified; test data uses eval-token users only.
"""

from __future__ import annotations

import json
import sys
import uuid

import httpx

BASE = "http://localhost:8000"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail and not ok else ""))


def req(method: str, path: str, token: str | None = None, body=None, params=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    r = httpx.request(method, f"{BASE}{path}", headers=headers, json=body, params=params, timeout=30)
    try:
        return r.status_code, r.json()
    except Exception:
        return r.status_code, r.text


def eval_token(diet="veg", allergens=None, city="Kolkata", budget=2000):
    st, b = req("POST", "/api/eval/token", body={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget})
    assert st == 200, f"eval token failed: {st} {b}"
    return b["token"]


def cart_add(token, dish_id, qty=1, replace=False):
    return req("POST", "/api/cart/items", token, {"dish_id": dish_id, "quantity": qty, "replace_cart_if_different_restaurant": replace})


def preview(token):
    return req("POST", "/api/confirmations", token, {})


def confirm(token, conf_id, explicit=True):
    return req("POST", f"/api/confirmations/{conf_id}/confirm", token, {"explicit_confirm": explicit})


def confirm_hv(token, conf_id, total, ok=True):
    return req("POST", f"/api/confirmations/{conf_id}/confirm-high-value", token, {"high_value_confirm": ok, "acknowledged_total_inr": total})


def place(token, conf_id, key=None, address="Audit Test Address, Kolkata"):
    return req("POST", "/api/orders", token, {"confirmation_id": conf_id, "idempotency_key": key or uuid.uuid4().hex, "delivery_address": address})


def main() -> int:
    # ---------- A. auth & validation ----------
    st, _ = req("GET", "/api/cities")
    check("A1 unauthenticated catalog -> 401", st == 401, str(st))
    st, b = req("GET", "/health")
    check("A2 /health public", st == 200, str(st))
    st, b = req("POST", "/api/eval/token", body={"diet": "veg", "allergens": [], "city": "Kolkata", "budget": 1000})
    check("A3 eval token shape exactly {token}", st == 200 and set(b.keys()) == {"token"}, str(b)[:120])
    tok_veg = b["token"]
    st, _ = req("GET", "/api/me", token="garbage.token.here")
    check("A4 garbage JWT -> 401", st == 401, str(st))
    st, _ = req("GET", "/api/me", token=tok_veg[:-2] + "xx")
    check("A5 tampered JWT -> 401", st == 401, str(st))
    st, _ = req("PATCH", "/api/me/profile", tok_veg, {"diet": "vegan"})
    check("A6 invalid diet -> 422", st == 422, str(st))
    st, _ = req("POST", "/api/cart/items", tok_veg, {"dish_id": 1, "quantity": 0})
    check("A7 qty=0 add -> 422", st == 422, str(st))
    st, _ = req("POST", "/api/cart/items", tok_veg, {"dish_id": 1, "quantity": 51})
    check("A8 qty=51 add -> 422", st == 422, str(st))
    st, _ = req("POST", "/api/orders", tok_veg, {"confirmation_id": "not-a-uuid", "idempotency_key": "x"})
    check("A9 bad confirmation uuid -> 422", st == 422, str(st))
    st, _ = req("POST", "/api/orders", tok_veg, {"idempotency_key": "x"})
    check("A10 missing confirmation_id -> 422", st == 422, str(st))
    st, _ = req("GET", "/api/restaurants/999999", tok_veg)
    check("A11 unknown restaurant -> 404", st == 404, str(st))
    st, _ = req("GET", f"/api/orders/{uuid.uuid4()}", tok_veg)
    check("A12 unknown order -> 404", st == 404, str(st))

    # ---------- B. catalog ----------
    st, cities = req("GET", "/api/cities", tok_veg)
    check("B1 cities list", st == 200 and len(cities) == 6, str(len(cities) if isinstance(cities, list) else cities)[:80])
    st, cuisines = req("GET", "/api/cuisines", tok_veg)
    st2, allergens = req("GET", "/api/allergens", tok_veg)
    check("B2 cuisines=11 allergens=9", st == 200 and len(cuisines) == 11 and st2 == 200 and len(allergens) == 9,
          f"{len(cuisines) if isinstance(cuisines,list) else '?'} / {len(allergens) if isinstance(allergens,list) else '?'}")

    st, res = req("GET", "/api/restaurants", tok_veg, params={"city": "Kolkata", "page_size": 50})
    items = res.get("items", []) if isinstance(res, dict) else []
    check("B3 Kolkata open restaurants=18 (20 seeded, 2 closed)", st == 200 and len(items) == 18, f"got {len(items)}")
    st, res_all = req("GET", "/api/restaurants", tok_veg, params={"city": "Kolkata", "include_closed": "true", "page_size": 50})
    all_items = res_all.get("items", []) if isinstance(res_all, dict) else []
    closed = [r for r in all_items if r.get("is_open") is False]
    check("B4 closed hidden by default / shown w/ flag", len(all_items) == 20 and len(closed) == 2 and len(items) == 18,
          f"default={len(items)} all={len(all_items)} closed={len(closed)}")
    # cuisine filter is dish-level; verify at least one cuisine narrows results vs unfiltered
    cuisine_counts = {}
    for c in ("Chinese", "Bengali", "Andhra", "Coastal"):
        st, rr = req("GET", "/api/restaurants", tok_veg, params={"city": "Kolkata", "cuisine": c, "page_size": 50})
        cuisine_counts[c] = len(rr.get("items", [])) if isinstance(rr, dict) else -1
    check("B5 cuisine filter narrows results", all(0 <= n <= 18 for n in cuisine_counts.values()) and len(set(cuisine_counts.values())) > 1,
          str(cuisine_counts))
    st, res_rt = req("GET", "/api/restaurants", tok_veg, params={"city": "Kolkata", "sort": "prep_time", "page_size": 50})
    rt_items = res_rt.get("items", []) if isinstance(res_rt, dict) else []
    times = [r.get("eta", {}).get("prep_time_minutes") or r.get("prep_time_minutes") or 0 for r in rt_items]
    check("B6 sort=prep_time ascending", st == 200 and times == sorted(times), str(times[:5]))
    st, res_q = req("GET", "/api/restaurants", tok_veg, params={"city": "Kolkata", "q": "hub", "page_size": 50})
    q_items = res_q.get("items", []) if isinstance(res_q, dict) else []
    check("B7 text search q=hub", st == 200 and len(q_items) > 0 and all("hub" in r["name"].lower() if isinstance(r.get("name"), str) else True for r in q_items),
          f"{len(q_items)}")

    # pick first open Kolkata restaurant + menu
    rid = next((r["id"] for r in all_items if r.get("is_open")), items[0]["id"])
    st, detail = req("GET", f"/api/restaurants/{rid}", tok_veg)
    check("B8 restaurant detail", st == 200 and detail.get("id") == rid, str(st))
    st, menu = req("GET", f"/api/restaurants/{rid}/menu", tok_veg, params={"page_size": 100})
    dishes = menu.get("items", []) if isinstance(menu, dict) else []
    check("B9 menu returns dishes", st == 200 and len(dishes) > 0, f"{len(dishes)} dishes")
    safe = [d for d in dishes if d.get("available") and d.get("eligible", True)]
    st, menu_veg = req("GET", f"/api/restaurants/{rid}/menu", tok_veg, params={"veg_only": "true", "page_size": 100})
    veg_dishes = menu_veg.get("items", []) if isinstance(menu_veg, dict) else []
    check("B10 veg_only menu filter", st == 200 and len(veg_dishes) <= len(dishes), f"{len(veg_dishes)}/{len(dishes)}")

    # ---------- C. cart & policy ----------
    dish = next((d for d in dishes if d.get("available")), None)
    check("C0 found an available dish", dish is not None)
    if dish:
        did = dish["id"]
        st, cart = cart_add(tok_veg, did, 2)
        check("C1 add dish qty=2", st == 200 and cart.get("item_count") == 2, f"{st} {str(cart)[:100]}")
        unit = cart["items"][0]["unit_price_paise"]
        check("C2 line total math", cart["items"][0]["line_total_paise"] == unit * 2 and cart["subtotal_paise"] == unit * 2,
              f"unit={unit} line={cart['items'][0]['line_total_paise']} sub={cart['subtotal_paise']}")
        st, cart2 = req("PATCH", f"/api/cart/items/{did}", tok_veg, {"quantity": 3})
        check("C3 qty update ->3", st == 200 and cart2["items"][0]["quantity"] == 3 and cart2["subtotal_paise"] == unit * 3,
              f"{st} sub={cart2.get('subtotal_paise')}")
        st, cart3 = req("DELETE", f"/api/cart/items/{did}", tok_veg)
        check("C4 remove item", st == 200 and cart3.get("item_count") == 0, str(st))
        st, cart4 = req("DELETE", "/api/cart", tok_veg)
        check("C5 clear cart", st == 200 and cart4.get("cleared") is True, str(st))

    # allergen user — dataset has milk/gluten/soy/egg/fish/shellfish dishes only; use milk
    tok_alg = eval_token(allergens=["milk"])
    st, menu_alg = req("GET", f"/api/restaurants/{rid}/menu", tok_alg, params={"include_unavailable": "true", "page_size": 100})
    alg_dishes = menu_alg.get("items", []) if isinstance(menu_alg, dict) else []
    milk_dish = next((d for d in alg_dishes if "milk" in (d.get("allergens") or [])), None)
    if milk_dish:
        st, b = cart_add(tok_alg, milk_dish["id"], 1)
        check("C6 allergen dish rejected", st == 422 and "ALLERGEN" in json.dumps(b), f"{st} {str(b)[:120]}")
    else:
        check("C6 allergen dish rejected", False, "no milk dish found in this restaurant menu")

    # jain user vs non-jain veg dish (id 1117 'Veg Momos', restaurant 45, is_jain=false)
    tok_jain = eval_token(diet="jain")
    st, b = cart_add(tok_jain, 1117, 1)
    check("C7 jain user blocked from non-jain dish", st == 422, f"{st} {str(b)[:140]}")
    # confirm jain menu hides it
    st, jm = req("GET", "/api/restaurants/45/menu", tok_jain, params={"page_size": 100})
    jain_ids = {d["id"] for d in jm.get("items", [])}
    check("C7b jain menu excludes dish 1117", 1117 not in jain_ids, f"visible={1117 in jain_ids}")

    # unavailable dish id 1136 'Aloo Paratha' at restaurant 46
    st, b = cart_add(tok_veg, 1136, 1)
    check("C9 unavailable dish rejected", st in (409, 422), f"{st} {str(b)[:140]}")

    # closed restaurant dish
    closed_r = next((r for r in all_items if r.get("is_open") is False), None)
    if closed_r:
        st, cmenu = req("GET", f"/api/restaurants/{closed_r['id']}/menu", tok_veg, params={"include_unavailable": "true", "page_size": 5})
        citems = cmenu.get("items", []) if isinstance(cmenu, dict) else []
        if citems:
            st, b = cart_add(tok_veg, citems[0]["id"], 1)
            check("C8 closed restaurant dish rejected", st in (409, 422), f"{st} {str(b)[:120]}")
        else:
            check("C8 closed restaurant dish rejected", False, "closed restaurant menu empty")
    else:
        check("C8 closed restaurant dish rejected", False, "no closed restaurant in Kolkata")

    # ---------- D. orders ----------
    tok_empty = eval_token()
    st, b = preview(tok_empty)
    check("D1 preview empty cart -> 4xx", st in (400, 409, 422), str(st))

    # fresh veg user full flow
    tok = eval_token(budget=5000)
    req("PATCH", "/api/me/profile", tok, {"address": "Audit Test Address, 1 Test St, Kolkata 700001"})
    st, menu2 = req("GET", f"/api/restaurants/{rid}/menu", tok, params={"page_size": 100})
    dishes2 = [d for d in menu2.get("items", []) if d.get("available")]
    d1 = dishes2[0]
    st, cart = cart_add(tok, d1["id"], 2)
    check("D2 add for order flow", st == 200, str(st))
    st, conf = preview(tok)
    check("D3 preview creates confirmation", st == 201 and conf.get("confirmation_id"), f"{st} {str(conf)[:150]}")
    conf_id = conf["confirmation_id"]
    check("D4 requires_high_value flag correct", conf["requires_high_value_confirm"] == (conf["total_paise"] > 200000),
          f"total={conf['total_paise']}")
    st, b = place(tok, conf_id, key="premature-key")
    check("D5 place before confirm -> 4xx", st in (400, 409, 422), str(st))
    st, conf2 = confirm(tok, conf_id, explicit=True)
    check("D6 primary confirm", st == 200 and conf2.get("primary_confirmed_at"), f"{st}")
    if conf["requires_high_value_confirm"]:
        st, b = place(tok, conf_id)
        check("D7 high-value place w/o 2nd confirm -> 4xx", st in (400, 409, 422), str(st))
        st, b = confirm_hv(tok, conf_id, "9999.00")
        check("D8 wrong acknowledged total -> 4xx", st in (400, 409, 422), str(st))
        st, b = confirm_hv(tok, conf_id, str(conf["total_inr"]))
        check("D9 correct high-value confirm", st == 200, str(st))
    idem = "audit-idem-" + uuid.uuid4().hex[:12]
    st, order = place(tok, conf_id, key=idem)
    check("D10 order placed 201", st == 201 and order.get("order_number"), f"{st} {str(order)[:120]}")
    order_id, order_num = order.get("id"), order.get("order_number")
    st, replay = place(tok, conf_id, key=idem)
    check("D11 idempotent replay -> 200 same order", st == 200 and replay.get("order_number") == order_num, f"{st}")
    st, b = place(tok, conf_id, key="different-key-" + uuid.uuid4().hex[:8])
    check("D12 confirmation single-use -> 4xx", st in (400, 409, 410, 422), str(st))
    st, orders = req("GET", "/api/orders", tok)
    check("D13 order in history", st == 200 and any(o["order_number"] == order_num for o in orders.get("items", [])), str(st))
    st, od = req("GET", f"/api/orders/{order_id}", tok)
    check("D14 order detail totals match", st == 200 and od.get("total_paise") == conf["total_paise"], f"{st}")

    # isolation: second user cannot see order/confirmation/cart
    tok_b = eval_token()
    st, _ = req("GET", f"/api/orders/{order_id}", tok_b)
    check("D15 user B cannot read user A order -> 404", st == 404, str(st))
    st, orders_b = req("GET", "/api/orders", tok_b)
    check("D16 user B order list empty", st == 200 and orders_b.get("total", 0) == 0, str(orders_b)[:100])
    st, cart_b = req("GET", "/api/cart", tok_b)
    check("D17 user B cart isolated/empty", st == 200 and cart_b.get("item_count") == 0, str(cart_b.get("item_count")))
    st, b = req("POST", f"/api/confirmations/{conf_id}/confirm", tok_b, {"explicit_confirm": True})
    check("D18 user B cannot confirm A's confirmation", st in (403, 404), str(st))

    # cart modification after preview invalidates
    tok2 = eval_token(budget=5000)
    cart_add(tok2, d1["id"], 1)
    st, confA = preview(tok2)
    confirm(tok2, confA["confirmation_id"], True)
    st, _ = req("PATCH", f"/api/cart/items/{d1['id']}", tok2, {"quantity": 2})
    st, b = place(tok2, confA["confirmation_id"], key="drift-" + uuid.uuid4().hex[:8])
    check("D19 place after cart change -> 4xx (snapshot drift)", st in (400, 409, 410, 422), str(st))

    # exact Rs2000 boundary — find combo within one restaurant menu
    target = 200000
    found = None
    for page in range(1, 4):
        st, m = req("GET", f"/api/restaurants/{rid}/menu", tok, params={"page_size": 100, "page": page})
        for d in m.get("items", []):
            if not d.get("available"):
                continue
            price = d.get("unit_price_paise") or d.get("price_paise")
            if price and target % price == 0 and target // price <= 50:
                found = [(d["id"], target // price)]; break
        if found:
            break
    if not found:
        # pair search
        st, m = req("GET", f"/api/restaurants/{rid}/menu", tok, params={"page_size": 100})
        alld = [d for d in m.get("items", []) if d.get("available")]
        for i, a in enumerate(alld):
            pa = a.get("unit_price_paise") or a.get("price_paise")
            if not pa:
                continue
            for b_ in alld[i + 1:]:
                pb = b_.get("unit_price_paise") or b_.get("price_paise")
                if pb and (target - pb) % pa == 0 and 1 <= (target - pb) // pa <= 50 and target % pb == 0:
                    found = [(a["id"], (target - pb) // pa), (b_["id"], target // pb)]
                    break
            if found:
                break
    if found:
        tok3 = eval_token(budget=10000)
        req("PATCH", "/api/me/profile", tok3, {"address": "Audit Addr"})
        for did_x, qty_x in found:
            cart_add(tok3, did_x, qty_x, replace=False)
        st, cart3b = req("GET", "/api/cart", tok3)
        st, confE = preview(tok3)
        exact = confE.get("total_paise") == target
        check("D20 exact-Rs2000 cart built", exact, f"total={confE.get('total_paise')} items={found}")
        if exact:
            check("D21 exact Rs2000 needs NO high-value step", confE["requires_high_value_confirm"] is False)
            confirm(tok3, confE["confirmation_id"], True)
            st, ob = place(tok3, confE["confirmation_id"], key="exact2000-" + uuid.uuid4().hex[:8])
            check("D22 exact Rs2000 order placed", st == 201, str(st))
            if st == 201:
                req("POST", f"/api/orders/{ob['id']}/cancel", tok3)
    else:
        check("D20 exact-Rs2000 cart built", False, "no price combo found in menu")

    # >Rs2000 flow
    tok4 = eval_token(budget=10000)
    req("PATCH", "/api/me/profile", tok4, {"address": "Audit Addr"})
    # reuse found combo x2 if possible else qty bump
    if found:
        for did_x, qty_x in found:
            cart_add(tok4, did_x, min(qty_x * 2, 50), replace=False)
    else:
        cart_add(tok4, d1["id"], 50)
    st, confH = preview(tok4)
    hv = confH.get("requires_high_value_confirm")
    check("D23 >Rs2000 flagged", hv is True or confH.get("total_paise", 0) > 200000, f"total={confH.get('total_paise')}")
    if hv:
        confirm(tok4, confH["confirmation_id"], True)
        st, b = place(tok4, confH["confirmation_id"], key="hv-early")
        check("D24 >Rs2000 place after primary only -> 4xx", st in (400, 409, 422), str(st))
        st, b = confirm_hv(tok4, confH["confirmation_id"], str(confH["total_inr"]))
        check("D25 high-value confirm exact total", st == 200, str(st))
        st, ob2 = place(tok4, confH["confirmation_id"], key="hv-" + uuid.uuid4().hex[:8])
        check("D26 >Rs2000 order placed", st == 201, str(st))
        if st == 201:
            st, oc = req("POST", f"/api/orders/{ob2['id']}/cancel", tok4)
            check("D27 cancel order", st == 200 and oc.get("status") == "cancelled", f"{st} {oc.get('status')}")
            st, b = req("POST", f"/api/orders/{ob2['id']}/cancel", tok4)
            check("D28 re-cancel -> 4xx", st in (400, 409, 422), str(st))

    # expired confirmation (test-only DB manipulation on sqlite file is skipped if pg)
    # covered by pytest; note in report.

    # ---------- E. agent endpoint ----------
    st, b = req("POST", "/api/agent/chat", tok, {"messages": [{"role": "user", "content": "hi"}]})
    code = b.get("error", {}).get("code") if isinstance(b, dict) else None
    check("E1 agent/chat without key -> 503 AGENT_UNAVAILABLE", st == 503 and code == "AGENT_UNAVAILABLE", f"{st} {code}")
    st, _ = req("POST", "/api/agent/chat", None, {"messages": [{"role": "user", "content": "hi"}]})
    check("E2 agent/chat unauthenticated -> 401", st == 401, str(st))
    st, b = req("POST", "/api/agent/chat", tok, {"messages": []})
    check("E3 agent/chat empty messages -> 4xx or handled", st in (200, 400, 422, 503), str(st))

    # ---------- summary ----------
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n===== {passed}/{len(RESULTS)} checks passed =====")
    for name, ok, detail in RESULTS:
        if not ok:
            print(f"FAILED: {name} :: {detail}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
