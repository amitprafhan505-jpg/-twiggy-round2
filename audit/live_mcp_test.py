"""Live MCP audit: call all 8 tools through Streamable HTTP JSON-RPC."""

import json
import sys
import uuid

import httpx

BACKEND = "http://localhost:8000"
MCP = "http://127.0.0.1:8001/mcp"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail and not ok else ""))


def rpc(client, token, method, params=None, _id=[0]):
    _id[0] += 1
    body = {"jsonrpc": "2.0", "id": _id[0], "method": method}
    if params is not None:
        body["params"] = params
    r = client.post(MCP, json=body, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
    })
    if r.status_code != 200:
        return r.status_code, None
    text = r.text
    if text.startswith("data:") or "\ndata:" in text:
        for line in text.splitlines():
            if line.startswith("data:"):
                return 200, json.loads(line[5:].strip())
    try:
        return 200, r.json()
    except Exception:
        return 200, None


def call(client, token, name, args):
    st, d = rpc(client, token, "tools/call", {"name": name, "arguments": args})
    if not d:
        return st, None, f"http {st}"
    res = d.get("result") or {}
    sc = res.get("structuredContent")
    text = ""
    for c in res.get("content") or []:
        if c.get("type") == "text":
            text = c["text"]
            break
    if sc is None and text:
        try:
            sc = json.loads(text)
        except Exception:
            sc = {"_text": text[:200]}
    return st, {"isError": res.get("isError"), "structured": sc, "text": text[:200]}, ""


def main():
    client = httpx.Client(timeout=30)
    # auth checks
    r = client.post(MCP, json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "audit", "version": "1"}}})
    check("M0 initialize without auth -> 401", r.status_code == 401, str(r.status_code))

    tok = httpx.post(f"{BACKEND}/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Kolkata", "budget": 5000}).json()["token"]
    httpx.patch(f"{BACKEND}/api/me/profile", json={"address": "MCP Audit Address"},
                headers={"Authorization": f"Bearer {tok}"})

    st, d = rpc(client, tok, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "audit", "version": "1"}})
    check("M1 initialize with JWT", st == 200 and d and "result" in d, str(st))
    rpc(client, tok, "notifications/initialized")

    st, d = rpc(client, tok, "tools/list")
    names = sorted(t["name"] for t in (d or {}).get("result", {}).get("tools", []))
    expected = ["add_to_cart", "cancel_order", "get_menu", "place_order", "preview_order", "search_restaurants", "track_order", "view_cart"]
    check("M2 exactly 8 locked tools", names == expected, str(names))

    # 1 search_restaurants
    st, res, err = call(client, tok, "search_restaurants", {"city": "Kolkata", "query": "hub"})
    items = (res or {}).get("structured", {}).get("items") or []
    check("M3 search_restaurants", not (res or {}).get("isError") and len(items) > 0, err or str(len(items)))

    # 2 get_menu (restaurant 45)
    st, res, err = call(client, tok, "get_menu", {"restaurant_id": 45})
    sc = (res or {}).get("structured", {})
    dishes = sc.get("items") or sc.get("dishes") or []
    check("M4 get_menu", not (res or {}).get("isError") and len(dishes) > 0, err or str(len(dishes)))
    dish_id = dishes[0]["id"] if dishes else None

    # 3 add_to_cart
    st, res, err = call(client, tok, "add_to_cart", {"dish_id": dish_id, "quantity": 1})
    check("M5 add_to_cart", not (res or {}).get("isError"), err or str((res or {}).get("text", "")[:100]))

    # 4 view_cart
    st, res, err = call(client, tok, "view_cart", {})
    sc = (res or {}).get("structured", {})
    check("M6 view_cart", not (res or {}).get("isError") and sc.get("item_count", 0) >= 1, err)

    # 5 preview_order
    st, res, err = call(client, tok, "preview_order", {})
    sc = (res or {}).get("structured", {})
    conf_id = sc.get("confirmation_id")
    total = sc.get("total_inr")
    check("M7 preview_order", not (res or {}).get("isError") and bool(conf_id), err or str(total))

    # 6 place_order with user_confirmed=false -> must be rejected
    st, res, err = call(client, tok, "place_order", {"confirmation_id": str(conf_id), "user_confirmed": False,
                                                   "delivery_address": "MCP Audit Address"})
    is_err = (res or {}).get("isError")
    check("M8 place_order user_confirmed=false rejected", is_err is True, f"isError={is_err} text={str((res or {}).get('text'))[:120]}")
    # user_confirmed=true performs pending->primary confirm inside the tool (by design)
    st, res, err = call(client, tok, "place_order", {"confirmation_id": str(conf_id), "user_confirmed": True,
                                                   "delivery_address": "MCP Audit Address"})
    sc0 = (res or {}).get("structured", {})
    order_id = sc0.get("id") or sc0.get("order_id")
    placed_here = not (res or {}).get("isError") and bool(order_id)
    check("M8b place_order user_confirmed=true places order", placed_here, err or str(sc0)[:120])

    # proper confirm flow via REST then place via MCP
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
    httpx.post(f"{BACKEND}/api/confirmations/{conf_id}/confirm", headers=h, json={"explicit_confirm": True})
    hv = sc.get("requires_high_value_confirm")
    if hv:
        httpx.post(f"{BACKEND}/api/confirmations/{conf_id}/confirm-high-value", headers=h,
                   json={"high_value_confirm": True, "acknowledged_total_inr": total})
    st, res, err = call(client, tok, "place_order", {"confirmation_id": str(conf_id), "user_confirmed": True,
                                                   "delivery_address": "MCP Audit Address"})
    sc = (res or {}).get("structured", {})
    order_id = sc.get("id") or sc.get("order_id")
    check("M9 place_order after confirm", not (res or {}).get("isError") and bool(order_id), err or str(sc)[:120])

    # 7 track_order
    st, res, err = call(client, tok, "track_order", {"order_id": str(order_id)} if order_id else {})
    check("M10 track_order", not (res or {}).get("isError"), err or str((res or {}).get("text", ""))[:100])

    # 8 cancel_order
    if order_id:
        st, res, err = call(client, tok, "cancel_order", {"order_id": str(order_id)})
        sc = (res or {}).get("structured", {})
        check("M11 cancel_order", not (res or {}).get("isError") and sc.get("status") == "cancelled", err or str(sc.get("status")))
    else:
        check("M11 cancel_order", False, "no order to cancel")

    # isolation: second user's token cannot see first user's order via track_order
    tok2 = httpx.post(f"{BACKEND}/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Kolkata", "budget": 1000}).json()["token"]
    st, res, err = call(client, tok2, "track_order", {"order_id": str(order_id)} if order_id else {})
    is_err = (res or {}).get("isError")
    check("M12 cross-user track_order blocked", is_err is True, f"isError={is_err}")

    passed = sum(1 for _, ok in RESULTS if ok)
    print(f"\n===== MCP: {passed}/{len(RESULTS)} passed =====")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
