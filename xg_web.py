# -*- coding: utf-8 -*-
"""XG ROB RUN — مسارات لوحة التحكم الجديدة (نشر اللوحات، الإحصائيات، المدقق).

تُبنى المسارات عبر مصنع make_router يستقبل الاعتماديات من app.py
لتجنب الاستيراد الدائري.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

import discord
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from xg_core import (
    LOG_EVENTS, SETUP_TEMPLATES, GENERAL_COMMANDS, db, get_module_settings, save_module_settings,
    log_event, parse_json_list, sanitize_command_name, enabled_modules_for,
)
from xg_setup import list_backups, selective_counts, wipe_selective, WIPE_KINDS
from xg_roles import (
    build_self_roles_panel, build_colors_panel, self_role_entries, color_entries,
)


# ---------------------------------------------------------------------------
# مدقق الحقول JSON المعقدة (تستدعيها save_module في app.py)
# ---------------------------------------------------------------------------

def validate_complex_field(guild, key, raw):
    """يعيد قيمة نصية JSON نظيفة أو يرفع HTTPException عند الخطأ."""
    valid_roles = {str(r.id) for r in guild.roles if not r.is_default()}

    def clean_emoji(raw_emoji, max_len=16):
        return str(raw_emoji or "").strip()[:max_len]

    if key == "self_roles_json":
        items = parse_json_list(raw, max_items=25)
        out, seen = [], set()
        for item in items:
            rid = str(item.get("role_id", ""))
            if not rid.isdigit() or rid not in valid_roles or rid in seen:
                raise HTTPException(400, "تأكد من اختيار رتب صحيحة وغير مكررة في الرتب الذاتية.")
            seen.add(rid)
            out.append({"role_id": rid, "label": str(item.get("label", ""))[:80].strip(),
                        "description": str(item.get("description", ""))[:100].strip(),
                        "emoji": clean_emoji(item.get("emoji"))})
        return json.dumps(out, ensure_ascii=False)

    if key == "colors_json":
        items = parse_json_list(raw, max_items=25)
        out, seen = [], set()
        for item in items:
            rid = str(item.get("role_id", ""))
            if not rid.isdigit() or rid not in valid_roles or rid in seen:
                raise HTTPException(400, "تأكد من اختيار رتب ألوان صحيحة وغير مكررة.")
            seen.add(rid)
            out.append({"role_id": rid, "name": str(item.get("name", ""))[:80].strip() or "لون",
                        "emoji": clean_emoji(item.get("emoji"))})
        return json.dumps(out, ensure_ascii=False)

    if key == "reaction_roles_json":
        items = parse_json_list(raw, max_items=20)
        out = []
        for item in items:
            rid = str(item.get("role_id", ""))
            emoji = clean_emoji(item.get("emoji"), 32)
            if not rid.isdigit() or rid not in valid_roles or not emoji:
                raise HTTPException(400, "كل زوج تفاعل/رتبة يحتاج إيموجي ورتبة صحيحة من السيرفر.")
            out.append({"emoji": emoji, "role_id": rid,
                        "label": str(item.get("label", ""))[:80].strip()})
        return json.dumps(out, ensure_ascii=False)

    if key == "custom_commands_json":
        items = parse_json_list(raw, max_items=100)
        out, seen = [], set()
        for item in items:
            name = sanitize_command_name(item.get("name", ""))
            response = str(item.get("response", ""))[:2000].strip()
            if not name or not response:
                raise HTTPException(400, "كل أمر مخصص يحتاج اسم إنجليزي/أرقام ورداً غير فارغ.")
            if name in seen:
                raise HTTPException(400, f"الأمر `{name}` مكرر.")
            seen.add(name)
            out.append({"name": name, "response": response,
                        "embed": "on" if str(item.get("embed", "off")) == "on" else "off"})
        return json.dumps(out, ensure_ascii=False)

    raise HTTPException(400, "حقل غير معروف")


# ---------------------------------------------------------------------------
# لوحة Reaction Roles
# ---------------------------------------------------------------------------

async def build_reaction_roles_panel(bot, guild):
    cfg = get_module_settings(guild.id, "reaction_roles")
    if str(cfg.get("enabled", "off")) != "on":
        return None
    channel_id = str(cfg.get("channel_id", ""))
    if not channel_id.isdigit():
        return None
    channel = guild.get_channel(int(channel_id))
    if not isinstance(channel, discord.TextChannel):
        return None
    entries = parse_json_list(cfg.get("reaction_roles_json", "[]"), max_items=20)
    entries = [e for e in entries if str(e.get("role_id", "")).isdigit() and str(e.get("emoji", ""))]
    if not entries:
        return None
    color = int(str(cfg.get("embed_color", "#FEE75C")).lstrip("#")[:6], 16)
    lines = []
    for e in entries:
        role = guild.get_role(int(e["role_id"]))
        name = e.get("label") or (role.name if role else "رتبة محذوفة")
        lines.append(f"{e['emoji']} → @{role.name if role else 'محذوفة'} ({name})")
    embed = discord.Embed(title=str(cfg.get("panel_title", "الرتب بالتفاعلات")),
                          description=(str(cfg.get("panel_description", "")) + "\n\n" +
                                       "\n".join(lines))[:4000],
                          color=color)
    old_id = str(cfg.get("published_message_id", ""))
    old_ch = str(cfg.get("published_channel_id", ""))
    if old_id.isdigit() and old_ch == channel.id:
        try:
            message = await channel.fetch_message(int(old_id))
            await message.edit(embed=embed)
            return message
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
    message = await channel.send(embed=embed)
    for e in entries:
        try:
            await message.add_reaction(str(e["emoji"]))
        except (discord.Forbidden, discord.HTTPException):
            pass
    cfg["published_message_id"] = str(message.id)
    cfg["published_channel_id"] = str(channel.id)
    save_module_settings(guild.id, "reaction_roles", cfg)
    return message


async def delete_published_panel(bot, guild, kind):
    cfg = get_module_settings(guild.id, kind)
    msg_id = str(cfg.get("published_message_id", ""))
    ch_id = str(cfg.get("published_channel_id", ""))
    if msg_id.isdigit() and ch_id.isdigit():
        channel = guild.get_channel(int(ch_id))
        if isinstance(channel, discord.TextChannel):
            try:
                message = await channel.fetch_message(int(msg_id))
                await message.delete(reason="Panel removed from dashboard")
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass
    cfg["published_message_id"] = ""
    cfg["published_channel_id"] = ""
    save_module_settings(guild.id, kind, cfg)


# ---------------------------------------------------------------------------
# بيانات إضافية لصفحات الأنظمة
# ---------------------------------------------------------------------------

def _resolve_name(guild, user_id):
    member = guild.get_member(int(user_id)) if str(user_id).isdigit() else None
    return str(member) if member else f"ID {user_id}"


def build_module_extras(bot, guild, module_key):
    """بيانات إضافية تُعرض داخل صفحة النظام في الداشبورد."""
    extras = {}
    gid = str(guild.id)
    if module_key == "moderator":
        con = db()
        rows = con.execute("""SELECT id,user_id,moderator_id,reason,created FROM warnings
                              WHERE guild_id=? ORDER BY id DESC LIMIT 15""", (gid,)).fetchall()
        total = con.execute("SELECT COUNT(*) c FROM warnings WHERE guild_id=?", (gid,)).fetchone()["c"]
        con.close()
        extras["warnings"] = [{"id": r["id"], "user": _resolve_name(guild, r["user_id"]),
                               "moderator": _resolve_name(guild, r["moderator_id"]),
                               "reason": r["reason"], "created": r["created"]} for r in rows]
        extras["warnings_total"] = total
    elif module_key == "giveaways":
        con = db()
        rows = con.execute("""SELECT id,prize,winners,end_time,status,channel_id FROM giveaways
                              WHERE guild_id=? ORDER BY id DESC LIMIT 10""", (gid,)).fetchall()
        con.close()
        extras["giveaways"] = []
        for r in rows:
            channel = guild.get_channel(int(r["channel_id"])) if r["channel_id"].isdigit() else None
            extras["giveaways"].append({
                "id": r["id"], "prize": r["prize"], "winners": r["winners"],
                "status": r["status"], "channel": channel.name if channel else "—",
                "end_human": f"<t:{int(r['end_time'])}:R>",
            })
    elif module_key == "suggestions":
        con = db()
        rows = con.execute("""SELECT id,author_id,content,status,created FROM suggestions
                              WHERE guild_id=? ORDER BY id DESC LIMIT 10""", (gid,)).fetchall()
        counts = con.execute("""SELECT status, COUNT(*) c FROM suggestions WHERE guild_id=?
                                GROUP BY status""", (gid,)).fetchall()
        con.close()
        extras["suggestions"] = [{"id": r["id"], "author": _resolve_name(guild, r["author_id"]),
                                  "content": r["content"][:200], "status": r["status"],
                                  "created": r["created"]} for r in rows]
        extras["suggestion_counts"] = {r["status"]: r["c"] for r in counts}
    elif module_key == "custom_commands":
        extras["commands"] = parse_json_list(get_module_settings(gid, "custom_commands")
                                             .get("commands_json", "[]"), max_items=100)
    elif module_key == "general_commands":
        cfg = get_module_settings(gid, "general_commands")
        items = parse_json_list(cfg.get("commands_json", "[]"), max_items=100)
        defaults = {k: (lbl, d) for k, lbl, d in GENERAL_COMMANDS}
        out = []
        for item in items:
            key = str(item.get("key", ""))
            lbl, desc = defaults.get(key, (key, ""))
            out.append({"key": key, "label": str(item.get("label") or lbl),
                        "desc": str(item.get("desc") or desc),
                        "on": str(item.get("on", "1")) == "1"})
        extras["commands"] = out
    elif module_key == "self_roles":
        entries = self_role_entries(guild.id)
        extras["panel_roles"] = [{"role": guild.get_role(int(e["role_id"])), **e} for e in entries]
    elif module_key == "colors":
        entries = color_entries(guild.id)
        out = []
        for e in entries:
            role = guild.get_role(int(e["role_id"]))
            hexv = f"#{int(role.colour):06x}" if role is not None else "#2b2d42"
            out.append({"role": role, "hex": hexv, "role_id": e["role_id"],
                        "label": e["label"], "emoji": e["emoji"]})
        extras["panel_roles"] = out
    elif module_key == "reaction_roles":
        items = parse_json_list(get_module_settings(gid, "reaction_roles")
                                .get("reaction_roles_json", "[]"), max_items=20)
        extras["panel_roles"] = [{"role": guild.get_role(int(e["role_id"])) if str(e.get("role_id", "")).isdigit() else None,
                                  "emoji": e.get("emoji", ""), "label": e.get("label", "")} for e in items]
    elif module_key == "leveling":
        con = db()
        rows = con.execute("""SELECT user_id, xp, level FROM member_xp WHERE guild_id=?
                              ORDER BY xp DESC LIMIT 10""", (gid,)).fetchall()
        total = con.execute("SELECT COUNT(*) c FROM member_xp WHERE guild_id=?", (gid,)).fetchone()["c"]
        con.close()
        leaderboard = []
        for row in rows:
            member = guild.get_member(int(row["user_id"])) if row["user_id"].isdigit() else None
            leaderboard.append({"name": str(member) if member else f"ID {row['user_id']}",
                                "xp": row["xp"], "level": row["level"]})
        extras["leaderboard"] = leaderboard
        extras["xp_total"] = total
    elif module_key == "protect":
        con = db()
        rows = con.execute("""SELECT detail, created FROM logs WHERE guild_id=? AND event='protect'
                              ORDER BY id DESC LIMIT 10""", (gid,)).fetchall()
        con.close()
        extras["protect_logs"] = rows
    elif module_key == "setup_server":
        extras["backups"] = list_backups(guild.id)[-8:]
        extras["wipe_counts"] = selective_counts(guild)
        con = db()
        counts = {"category": 0, "channel": 0}
        for row in con.execute("SELECT kind, COUNT(*) c FROM managed_resources WHERE guild_id=? GROUP BY kind",
                               (gid,)):
            counts[row["kind"]] = row["c"]
        con.close()
        extras["managed"] = counts
        extras["templates"] = SETUP_TEMPLATES
    elif module_key == "logs":
        cfg = get_module_settings(gid, "logs")
        events = []
        for key, name, emoji in LOG_EVENTS:
            channel_id = str(cfg.get(key + "_channel_id", "") or "")
            channel = guild.get_channel(int(channel_id)) if channel_id.isdigit() else None
            events.append({"key": key, "name": name, "emoji": emoji,
                           "enabled": str(cfg.get(key, "on")) == "on",
                           "channel": channel})
        extras["log_events"] = events
    return extras


def build_stats_data(bot, guild):
    """بيانات صفحة إحصائيات السيرفر."""
    gid = str(guild.id)
    now = datetime.now(timezone.utc)
    days = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(13, -1, -1)]
    con = db()
    counts = {r["day"]: r["count"] for r in con.execute(
        "SELECT day, count FROM stats_messages WHERE guild_id=? AND day>=?",
        (gid, days[0])).fetchall()}
    top_levels = con.execute("""SELECT user_id, xp, level FROM member_xp WHERE guild_id=?
                                ORDER BY xp DESC LIMIT 10""", (gid,)).fetchall()
    total_messages = con.execute("SELECT SUM(count) s FROM stats_messages WHERE guild_id=?",
                                 (gid,)).fetchone()["s"] or 0
    con.close()
    chart = [{"day": d, "label": d[5:], "count": int(counts.get(d, 0))} for d in days]
    leaderboard = []
    for row in top_levels:
        member = guild.get_member(int(row["user_id"])) if row["user_id"].isdigit() else None
        leaderboard.append({"name": str(member) if member else f"ID {row['user_id']}",
                            "xp": row["xp"], "level": row["level"]})
    online_members = sum(1 for m in guild.members if m.status is not discord.Status.offline) \
        if guild.chunked else "—"
    return {
        "chart": chart,
        "chart_max": max((c["count"] for c in chart), default=1) or 1,
        "leaderboard": leaderboard,
        "total_messages": total_messages,
        "online_members": online_members,
        "boost_level": guild.premium_tier,
        "boosts": guild.premium_subscription_count,
        "created_human": guild.created_at.strftime("%Y-%m-%d"),
    }


# ---------------------------------------------------------------------------
# المصنع
# ---------------------------------------------------------------------------

def make_router(bot, templates, require_user, verify_csrf, csrf_token, run_on_bot_loop,
                bot_status=None, owner_getter=None):
    router = APIRouter()

    def status_info():
        return bot_status() if callable(bot_status) else {"ready": False}

    def guild_access(request: Request, guild_id: str) -> discord.Guild:
        user = require_user(request)
        allowed = {g["id"] for g in request.session.get("guilds", [])}
        owner_id = str(owner_getter()) if callable(owner_getter) else ""
        is_owner = bool(owner_id) and str(user.get("id", "")) == owner_id
        if str(guild_id) not in allowed and not is_owner:
            raise HTTPException(403, "ليس لديك صلاحية Administrator لهذا السيرفر")
        guild = bot.get_guild(int(guild_id))
        if guild is None:
            raise HTTPException(404, "البوت غير موجود في هذا السيرفر أو غير متصل")
        return guild

    async def publish_and_redirect(request, guild_id, module_key, builder, ok_flag="published"):
        guild = guild_access(request, guild_id)
        result = await run_on_bot_loop(builder(bot, guild))
        if result is None:
            raise HTTPException(400, "تحقق من: تفعيل النظام، اختيار القناة، وإضافة الرتب من صفحة النظام أولاً.")
        log_event(guild.id, "panel_published", f"{module_key} panel published/updated")
        return RedirectResponse(f"/guild/{guild_id}/module/{module_key}?saved=1&{ok_flag}=1", status_code=303)

    @router.post("/guild/{guild_id}/publish-self-roles")
    async def publish_self_roles(request: Request, guild_id: str):
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        return await publish_and_redirect(request, guild_id, "self_roles", build_self_roles_panel)

    @router.post("/guild/{guild_id}/publish-self_roles")
    async def publish_self_roles_alias(request: Request, guild_id: str):
        """مسار بديل بالشرطة السفلية — توافق مع الروابط القديمة (كان يسبب 404)."""
        return await publish_self_roles(request, guild_id)

    @router.post("/guild/{guild_id}/publish-colors")
    async def publish_colors(request: Request, guild_id: str):
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        return await publish_and_redirect(request, guild_id, "colors", build_colors_panel)

    @router.post("/guild/{guild_id}/create-color-role")
    async def create_color_role(request: Request, guild_id: str):
        """إنشاء لون جديد بنمط ProBot: ينشئ الرتبة باللون تلقائياً ويضيفها لقائمة الألوان."""
        guild = guild_access(request, guild_id)
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        name = str(form.get("name", "")).strip()[:60]
        emoji = str(form.get("emoji", "")).strip()[:16]
        hexv = str(form.get("color_hex", "")).strip().lower()
        existing = str(form.get("existing_role_id", "")).strip()
        if not re.fullmatch(r"#[0-9a-f]{6}", hexv):
            raise HTTPException(400, "اختر لوناً صالحاً من منتقي الألوان")
        if not name:
            raise HTTPException(400, "اكتب اسم اللون")
        cfg = get_module_settings(guild.id, "colors")
        items = parse_json_list(cfg.get("colors_json", "[]"), max_items=25)
        if len(items) >= 25:
            raise HTTPException(400, "الحد الأقصى 25 لوناً — احذف لوناً أولاً")

        async def work():
            if existing.isdigit():
                role = guild.get_role(int(existing))
                if role is None:
                    raise HTTPException(400, "الرتبة المختارة غير موجودة في السيرفر")
                return role
            try:
                return await guild.create_role(name=name, colour=discord.Colour(int(hexv[1:], 16)),
                                               reason="Colors System dashboard")
            except discord.Forbidden:
                raise HTTPException(400, "لا أملك إنشاء الرتب — ارفع رتبة البوت فوقها وتأكد من صلاحية Manage Roles")

        role = await run_on_bot_loop(work())
        rid = str(role.id)
        if any(str(i.get("role_id")) == rid for i in items):
            raise HTTPException(400, "هذه الرتبة موجودة في قائمة الألوان أصلاً")
        items.append({"role_id": rid, "name": name, "emoji": emoji})
        cfg["colors_json"] = json.dumps(items, ensure_ascii=False)
        save_module_settings(guild.id, "colors", cfg)
        log_event(guild.id, "module_settings_updated", f"Color role created: {name} ({hexv})")
        return JSONResponse({"ok": True, "role_id": rid, "name": name, "color_hex": hexv})

    @router.post("/guild/{guild_id}/colors/remove")
    async def remove_color(request: Request, guild_id: str):
        """إزالة لون من قائمة اللوحة (الرتبة تبقى في السيرفر) — بنمط ProBot."""
        guild = guild_access(request, guild_id)
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        rid = str(form.get("role_id", ""))
        if not rid.isdigit():
            raise HTTPException(400, "معرّف رتبة غير صالح")
        cfg = get_module_settings(guild.id, "colors")
        items = parse_json_list(cfg.get("colors_json", "[]"), max_items=25)
        items = [i for i in items if str(i.get("role_id")) != rid]
        cfg["colors_json"] = json.dumps(items, ensure_ascii=False)
        save_module_settings(guild.id, "colors", cfg)
        log_event(guild.id, "module_settings_updated", f"Color removed from panel: {rid}")
        return JSONResponse({"ok": True})

    @router.post("/guild/{guild_id}/publish-reaction-roles")
    async def publish_reaction_roles(request: Request, guild_id: str):
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        return await publish_and_redirect(request, guild_id, "reaction_roles", build_reaction_roles_panel)

    @router.post("/guild/{guild_id}/publish-reaction_roles")
    async def publish_reaction_roles_alias(request: Request, guild_id: str):
        """مسار بديل بالشرطة السفلية — توافق مع الروابط القديمة."""
        return await publish_reaction_roles(request, guild_id)

    @router.post("/guild/{guild_id}/publish-embed")
    async def publish_embed(request: Request, guild_id: str):
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        guild = guild_access(request, guild_id)
        cfg = get_module_settings(guild.id, "embed")
        channel_id = str(cfg.get("channel_id", ""))
        channel = guild.get_channel(int(channel_id)) if channel_id.isdigit() else None
        if not isinstance(channel, discord.TextChannel):
            raise HTTPException(400, "اختر قناة النشر واحفظ الإعدادات أولاً.")
        title = str(cfg.get("title", "")).strip()
        description = str(cfg.get("description", "")).strip()
        if not title and not description:
            raise HTTPException(400, "اكتب عنواناً أو وصفاً للرسالة قبل النشر.")
        color = int(str(cfg.get("color", "#5865F2")).lstrip("#")[:6], 16)
        embed = discord.Embed(title=title, description=description, color=color)

        async def send():
            image = str(cfg.get("image_url", "")).strip()
            if image.startswith(("https://", "http://")):
                embed.set_image(url=image)
            footer = str(cfg.get("footer", "")).strip()
            if footer:
                embed.set_footer(text=footer)
            await channel.send(embed=embed)
        await run_on_bot_loop(send())
        log_event(guild.id, "embed_published", f"Embed sent to #{channel.name}")
        return RedirectResponse(f"/guild/{guild_id}/module/embed?saved=1&published=1", status_code=303)

    @router.post("/guild/{guild_id}/delete-panel/{kind}")
    async def remove_panel(request: Request, guild_id: str, kind: str):
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        if kind not in ("self_roles", "colors", "reaction_roles"):
            raise HTTPException(400, "نوع لوحة غير معروف")
        guild = guild_access(request, guild_id)
        await run_on_bot_loop(delete_published_panel(bot, guild, kind))
        log_event(guild.id, "panel_deleted", f"{kind} panel message deleted")
        return RedirectResponse(f"/guild/{guild_id}/module/{kind}?saved=1&deleted=1", status_code=303)

    @router.post("/guild/{guild_id}/giveaway/{giveaway_id}/end")
    async def end_giveaway(request: Request, guild_id: str, giveaway_id: str):
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        guild = guild_access(request, guild_id)
        con = db()
        row = con.execute("SELECT message_id, status FROM giveaways WHERE id=? AND guild_id=?",
                          (giveaway_id, str(guild.id))).fetchone()
        con.close()
        if row is None or row["status"] != "active":
            raise HTTPException(400, "المسابقة غير موجودة أو منتهية بالفعل.")
        from xg_extra import ExtrasCog
        cog = bot.get_cog("ExtrasCog")
        if cog is None:
            raise HTTPException(500, "نظام المسابقات غير محمّل")
        await run_on_bot_loop(cog._draw_giveaway(guild, row["message_id"]))
        log_event(guild.id, "giveaway", f"Giveaway #{giveaway_id} ended from dashboard")
        return RedirectResponse(f"/guild/{guild_id}/module/giveaways?saved=1&ended=1", status_code=303)

    @router.post("/guild/{guild_id}/wipe-selective")
    async def wipe_selective_route(request: Request, guild_id: str):
        """حذف انتقائي من الداشبورد: رومات صوتية / كتابية / فئات فاضية / رتب — حسب اختيار المالك.

        نسخة احتياطية تلقائية قبل أي حذف (داخل wipe_selective) ثم رجوع للصفحة مع التقرير.
        """
        form = await request.form()
        verify_csrf(request, str(form.get("csrf", "")))
        kind = str(form.get("kind", ""))
        if kind not in WIPE_KINDS:
            raise HTTPException(400, "نوع حذف غير معروف")
        guild = guild_access(request, guild_id)
        stats = await run_on_bot_loop(wipe_selective(guild, kind))
        return RedirectResponse(
            f"/guild/{guild_id}/module/server_management?saved=1&wiped={kind}"
            f"&count={stats['deleted']}&kept={stats['kept']}&backup={stats['backup']}",
            status_code=303)

    @router.get("/guild/{guild_id}/stats", response_class=HTMLResponse)
    async def stats_page(request: Request, guild_id: str):
        user = require_user(request)
        guild = guild_access(request, guild_id)
        data = build_stats_data(bot, guild)
        logs = db().execute("SELECT event,detail,created FROM logs WHERE guild_id=? ORDER BY id DESC LIMIT 25",
                            (guild_id,)).fetchall()
        return templates.TemplateResponse(
            request=request, name="stats.html",
            context={"request": request, "user": user, "guild": guild, "stats": data,
                     "logs": logs, "csrf": csrf_token(request), "status": status_info(),
                     "active_modules": enabled_modules_for(guild_id)})

    return router
