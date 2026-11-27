"""Панель администратора Лига-Документы: сводка и пользователи. Документы, нейросеть и заказы — в documents.py и ai_docs.py."""

from aiohttp import web

import db
from auth import ApiError, body, limit, require_role

routes = web.RouteTableDef()
DAY = 86400


@routes.get("/api/admin/overview")
async def overview(request):
    require_role(request, "admin")
    now = db.now()

    async def c(sql, *args):
        return (await db.one(sql, args))["c"]

    paid = await db.one("SELECT COUNT(*) n, COALESCE(SUM(amount),0) s FROM doc_orders WHERE status='paid'")
    month = await db.one("SELECT COUNT(*) n, COALESCE(SUM(amount),0) s FROM doc_orders WHERE status='paid' AND paid_at>?", (now - 30 * DAY,))
    plus_all = await db.one("SELECT COUNT(*) n, COALESCE(SUM(amount),0) s FROM plus_orders WHERE status='paid'")
    plus_month = await db.one("SELECT COALESCE(SUM(amount),0) s FROM plus_orders WHERE status='paid' AND paid_at>?", (now - 30 * DAY,))
    drafts = await db.one("SELECT COUNT(*) n, COALESCE(SUM(status='error'),0) bad FROM ai_drafts WHERE created_at>?", (now - DAY,))
    orders = await db.all_("SELECT id,title,amount,email,status,created_at,paid_at FROM doc_orders WHERE status!='new' ORDER BY created_at DESC LIMIT 8")
    people = await db.all_("SELECT id,name,email,role,confirmed_at,blocked,created_at FROM users ORDER BY id DESC LIMIT 8")
    return web.json_response({
        "users": await c("SELECT COUNT(*) c FROM users WHERE role='client'"),
        "users_week": await c("SELECT COUNT(*) c FROM users WHERE created_at>?", now - 7 * DAY),
        "docs": await c("SELECT COUNT(*) c FROM doc_templates WHERE kind='client' AND published=1"),
        "docs_hidden": await c("SELECT COUNT(*) c FROM doc_templates WHERE kind='client' AND published=0"),
        "paid": {"count": paid["n"], "sum": paid["s"]}, "month": {"count": month["n"], "sum": month["s"]},
        "plus": {"active": await c("SELECT COUNT(*) c FROM plus_subscriptions WHERE until_at>?", now), "sum": plus_all["s"], "month": plus_month["s"]},
        "waiting": await c("SELECT COUNT(*) c FROM doc_orders WHERE status='pending'"),
        "drafts_day": {"count": drafts["n"], "failed": drafts["bad"] or 0},
        "orders": [dict(r) for r in orders],
        "people": [{**dict(r), "confirmed": bool(r["confirmed_at"])} for r in people],
    })


@routes.get("/api/admin/users")
async def users(request):
    require_role(request, "admin")
    q = request.query.get("q", "").strip()[:80]
    like = f"%{q.replace('%', '').replace('_', '')}%"
    rows = await db.all_(
        "SELECT u.id,u.name,u.email,u.phone,u.role,u.confirmed_at,u.blocked,u.created_at,"
        "(SELECT COUNT(*) FROM doc_orders o WHERE (o.user_id=u.id OR o.email=u.email) AND o.status='paid') paid,"
        "(SELECT COUNT(*) FROM ai_drafts d WHERE d.user_id=u.id AND d.status='ok') drafts "
        "FROM users u WHERE (?='' OR u.email LIKE ? OR u.name LIKE ?) ORDER BY u.id DESC LIMIT 100", (q, like, like))
    return web.json_response({"users": [{**dict(r), "confirmed": bool(r["confirmed_at"]), "blocked": bool(r["blocked"])} for r in rows]})


@routes.post(r"/api/admin/users/{id:\d+}")
async def user_update(request):
    me = require_role(request, "admin")
    limit("admin-users:" + str(me["id"]), 120, 3600)
    uid = int(request.match_info["id"])
    b = await body(request)
    target = await db.user_by_id(uid)
    if not target:
        raise ApiError("Пользователь не найден.", 404)
    if uid == me["id"]:
        raise ApiError("Свою учётную запись менять здесь нельзя.", 409)
    if "blocked" in b:
        blocked = 1 if b["blocked"] else 0
        await db.execute("UPDATE users SET blocked=? WHERE id=?", (blocked, uid))
        if blocked:
            await db.drop_tokens(uid, "session")
    if "role" in b:
        if b["role"] not in ("client", "admin"):
            raise ApiError("Роль: client или admin.", 422)
        await db.execute("UPDATE users SET role=? WHERE id=?", (b["role"], uid))
    return web.json_response({"ok": True})
