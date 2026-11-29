# -*- coding: utf-8 -*-
"""XG ROB RUN — Moderation & Warnings.

أوامر: /warn /warnings /clear_warnings /mute /unmute /kick /ban /clear
كل عملية تُسجل في روم سجل الإشراف المحدد من الداشبورد وفي قاعدة البيانات.
"""
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from xg_core import db, get_module_settings, log_event, quality_color

MOD_LOG_COLORS = {"warn": 0xFEE75C, "mute": 0x5865F2, "unmute": 0x57F287, "kick": 0xE91E63,
                  "ban": 0xED4245, "clear": 0x99AAB5, "auto_mute": 0xEB459E}
MAX_TIMEOUT_MINUTES = 28 * 24 * 60  # حد Discord


async def _mod_log(guild, kind, title, description, fields=()):
    """يرسل سجل إشراف إلى روم سجل الإشراف المحدد من الداشبورد."""
    cfg = get_module_settings(guild.id, "moderator")
    ch_id = str(cfg.get("log_channel_id", ""))
    channel = guild.get_channel(int(ch_id)) if ch_id.isdigit() else None
    if channel is None:
        return
    embed = discord.Embed(title=title, description=description,
                          color=MOD_LOG_COLORS.get(kind, quality_color(guild.id)),
                          timestamp=datetime.now(timezone.utc))
    for name, value, inline in fields:
        embed.add_field(name=name, value=str(value)[:1024] or "—", inline=inline)
    try:
        await channel.send(embed=embed)
    except (discord.Forbidden, discord.HTTPException):
        pass


def _hierarchy_error(interaction, member, need_ban=False):
    """يتحقق من التسلسل الهرمي والصلاحيات قبل التنفيذ."""
    invoker = interaction.user
    me = interaction.guild.me
    if member.id == me.id:
        return "لا يمكن تنفيذ هذا على البوت نفسه."
    if member.id == interaction.guild.owner_id:
        return "لا يمكن تنفيذ هذا على مالك السيرفر."
    if member.id == invoker.id:
        return "لا يمكنك تنفيذ هذا على نفسك."
    if not invoker.guild_permissions.administrator and member.top_role >= invoker.top_role:
        return "رتبة العضو أعلى من أو تساوي أعلى رتبة لديك."
    if member.top_role >= me.top_role:
        return "رتبة العضو أعلى من أو تساوي أعلى رتبة البوت. ارفع رتبة البوت."
    if need_ban and not me.guild_permissions.ban_members:
        return "البوت لا يملك صلاحية Ban Members."
    return None


class ModerationCog(commands.Cog):
    """أدوات الإشراف الكاملة مع التحذيرات والكتم."""

    def __init__(self, bot):
        self.bot = bot

    # ------------------------------------------------------------------
    async def _add_warning(self, guild, member, moderator, reason) -> int:
        con = db()
        con.execute("""INSERT INTO warnings(guild_id,user_id,moderator_id,reason,created)
                       VALUES(?,?,?,?,?)""",
                    (str(guild.id), str(member.id), str(moderator.id), reason,
                     datetime.now(timezone.utc).isoformat()))
        con.commit()
        row = con.execute("SELECT COUNT(*) c FROM warnings WHERE guild_id=? AND user_id=?",
                          (str(guild.id), str(member.id))).fetchone()
        con.close()
        return int(row["c"])

    # ------------------------------------------------------------------
    @app_commands.command(name="warn", description="إعطاء عضو تحذيراً")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.describe(member="العضو المستهدف", reason="سبب التحذير")
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: str):
        error = _hierarchy_error(interaction, member)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        cfg = get_module_settings(interaction.guild.id, "moderator")
        if str(cfg.get("enabled", "on")) != "on":
            return await interaction.response.send_message("أدوات الإشراف متوقفة من لوحة التحكم.", ephemeral=True)
        count = await self._add_warning(interaction.guild, member, interaction.user, reason[:500])
        log_event(interaction.guild.id, "moderation", f"Warn #{count} on {member} by {interaction.user}: {reason[:200]}")
        # تنبيه العضو الخاص
        dm_note = ""
        try:
            await member.send(f"⚠️ تلقيت تحذيراً في سيرفر **{interaction.guild.name}**\nالسبب: {reason[:400]}")
            dm_note = "\nتم إرسال تنبيه خاص للعضو."
        except (discord.Forbidden, discord.HTTPException):
            dm_note = "\nلم يُستطع إرسال رسالة خاصة للعضو (الخاص مقفل)."
        # كتم تلقائي عند بلوغ الحد
        auto_note = ""
        try:
            limit = max(1, int(cfg.get("warn_limit", 3)))
        except (ValueError, TypeError):
            limit = 3
        if limit and count >= limit:
            try:
                minutes = max(1, int(cfg.get("warn_mute_minutes", 60)))
            except (ValueError, TypeError):
                minutes = 60
            minutes = min(minutes, MAX_TIMEOUT_MINUTES)
            try:
                await member.timeout(timedelta(minutes=minutes),
                                     reason=f"Auto mute after {count} warnings")
                auto_note = f"\n🤫 تم كتم العضو تلقائياً لمدة {minutes} دقيقة (وصل {count} تحذيراً)."
                await _mod_log(interaction.guild, "auto_mute", "🤫 كتم تلقائي بسبب التحذيرات",
                               f"{member.mention} وصل إلى {count} تحذيرات",
                               (("المدة", f"{minutes} دقيقة", True),))
            except (discord.Forbidden, discord.HTTPException):
                auto_note = "\nتعذر الكتم التلقائي (تحقق من الصلاحيات)."
        await _mod_log(interaction.guild, "warn", "⚠️ تحذير جديد",
                       f"{member.mention} (`{member.id}`)",
                       (("المشرف", str(interaction.user), True),
                        ("التحذير رقم", str(count), True),
                        ("السبب", reason[:500], False)))
        await interaction.response.send_message(
            f"⚠️ تم تحذير **{member}** (التحذير رقم {count}).{dm_note}{auto_note}", ephemeral=True)

    @app_commands.command(name="warnings", description="عرض تحذيرات عضو")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.describe(member="العضو المستهدف")
    async def warnings(self, interaction: discord.Interaction, member: discord.Member):
        con = db()
        rows = con.execute("""SELECT reason, created, moderator_id FROM warnings
                              WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 10""",
                           (str(interaction.guild.id), str(member.id))).fetchall()
        total = con.execute("SELECT COUNT(*) c FROM warnings WHERE guild_id=? AND user_id=?",
                            (str(interaction.guild.id), str(member.id))).fetchone()["c"]
        con.close()
        if not rows:
            return await interaction.response.send_message(f"لا توجد تحذيرات لـ **{member}**.", ephemeral=True)
        lines = [f"**{i}.** {r['reason'][:150]} — <t:{int(datetime.fromisoformat(r['created']).timestamp())}:R>"
                 for i, r in enumerate(rows, 1)]
        embed = discord.Embed(title=f"⚠️ تحذيرات {member}", description="\n".join(lines),
                              color=quality_color(interaction.guild.id))
        embed.set_footer(text=f"المجموع: {total}")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="clear_warnings", description="حذف كل تحذيرات عضو (إدارة)")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(member="العضو المستهدف")
    async def clear_warnings(self, interaction: discord.Interaction, member: discord.Member):
        con = db()
        cur = con.execute("DELETE FROM warnings WHERE guild_id=? AND user_id=?",
                          (str(interaction.guild.id), str(member.id)))
        con.commit()
        con.close()
        log_event(interaction.guild.id, "moderation",
                  f"Cleared {cur.rowcount} warnings of {member} by {interaction.user}")
        await interaction.response.send_message(f"🧹 تم حذف {cur.rowcount} تحذيراً لـ **{member}**.", ephemeral=True)

    # ------------------------------------------------------------------
    @app_commands.command(name="mute", description="كتم عضو بمدة محددة")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.describe(member="العضو المستهدف", minutes="المدة بالدقائق (الحد 40320)", reason="السبب")
    async def mute(self, interaction: discord.Interaction, member: discord.Member,
                   minutes: int, reason: str = "لم يُذكر سبب"):
        error = _hierarchy_error(interaction, member)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        if not interaction.guild.me.guild_permissions.moderate_members:
            return await interaction.response.send_message("البوت لا يملك صلاحية Timeout Members.", ephemeral=True)
        minutes = max(1, min(minutes, MAX_TIMEOUT_MINUTES))
        try:
            await member.timeout(timedelta(minutes=minutes),
                                 reason=f"Muted by {interaction.user}: {reason[:200]}")
        except (discord.Forbidden, discord.HTTPException) as exc:
            return await interaction.response.send_message(f"تعذر الكتم: {str(exc)[:150]}", ephemeral=True)
        log_event(interaction.guild.id, "moderation",
                  f"Mute {minutes}m on {member} by {interaction.user}: {reason[:200]}")
        await _mod_log(interaction.guild, "mute", "🤫 كتم عضو",
                       f"{member.mention} (`{member.id}`)",
                       (("المشرف", str(interaction.user), True),
                        ("المدة", f"{minutes} دقيقة", True),
                        ("السبب", reason, False)))
        await interaction.response.send_message(f"🤫 تم كتم **{member}** لمدة **{minutes}** دقيقة.", ephemeral=True)

    @app_commands.command(name="unmute", description="إزالة الكتم عن عضو")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.describe(member="العضو المستهدف")
    async def unmute(self, interaction: discord.Interaction, member: discord.Member):
        if not interaction.guild.me.guild_permissions.moderate_members:
            return await interaction.response.send_message("البوت لا يملك صلاحية Timeout Members.", ephemeral=True)
        try:
            await member.timeout(None, reason=f"Unmuted by {interaction.user}")
        except (discord.Forbidden, discord.HTTPException) as exc:
            return await interaction.response.send_message(f"تعذر إزالة الكتم: {str(exc)[:150]}", ephemeral=True)
        log_event(interaction.guild.id, "moderation", f"Unmute {member} by {interaction.user}")
        await _mod_log(interaction.guild, "unmute", "🔊 إزالة الكتم",
                       f"{member.mention} (`{member.id}`)",
                       (("المشرف", str(interaction.user), True),))
        await interaction.response.send_message(f"🔊 تم إزالة الكتم عن **{member}**.", ephemeral=True)

    # ------------------------------------------------------------------
    @app_commands.command(name="kick", description="طرد عضو من السيرفر")
    @app_commands.guild_only()
    @app_commands.default_permissions(kick_members=True)
    @app_commands.describe(member="العضو المستهدف", reason="السبب")
    async def kick(self, interaction: discord.Interaction, member: discord.Member, reason: str = "لم يُذكر سبب"):
        error = _hierarchy_error(interaction, member)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        try:
            await member.send(f"👢 تم طردك من سيرفر **{interaction.guild.name}**\nالسبب: {reason[:400]}")
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await interaction.guild.kick(member, reason=f"Kicked by {interaction.user}: {reason[:200]}")
        except (discord.Forbidden, discord.HTTPException) as exc:
            return await interaction.response.send_message(f"تعذر الطرد: {str(exc)[:150]}", ephemeral=True)
        log_event(interaction.guild.id, "moderation", f"Kick {member} by {interaction.user}: {reason[:200]}")
        await _mod_log(interaction.guild, "kick", "👢 طرد عضو",
                       f"{member} (`{member.id}`)",
                       (("المشرف", str(interaction.user), True),
                        ("السبب", reason, False)))
        await interaction.response.send_message(f"👢 تم طرد **{member}** من السيرفر.", ephemeral=True)

    @app_commands.command(name="ban", description="حظر عضو من السيرفر")
    @app_commands.guild_only()
    @app_commands.default_permissions(ban_members=True)
    @app_commands.describe(member="العضو المستهدف", reason="السبب",
                           delete_days="حذف رسائل آخر كم يوم (0-7)")
    async def ban(self, interaction: discord.Interaction, member: discord.Member,
                  reason: str = "لم يُذكر سبب", delete_days: int = 0):
        error = _hierarchy_error(interaction, member, need_ban=True)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        delete_days = max(0, min(delete_days, 7))
        try:
            await member.send(f"🔨 تم حظرك من سيرفر **{interaction.guild.name}**\nالسبب: {reason[:400]}")
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await interaction.guild.ban(member, reason=f"Banned by {interaction.user}: {reason[:200]}",
                                        delete_message_days=delete_days)
        except (discord.Forbidden, discord.HTTPException) as exc:
            return await interaction.response.send_message(f"تعذر الحظر: {str(exc)[:150]}", ephemeral=True)
        log_event(interaction.guild.id, "moderation",
                  f"Ban {member} by {interaction.user}: {reason[:200]} (deleted {delete_days}d)")
        await _mod_log(interaction.guild, "ban", "🔨 حظر عضو",
                       f"{member} (`{member.id}`)",
                       (("المشرف", str(interaction.user), True),
                        ("السبب", reason, False),
                        ("حذف الرسائل", f"آخر {delete_days} يوم", True)))
        await interaction.response.send_message(f"🔨 تم حظر **{member}** من السيرفر.", ephemeral=True)

    # ------------------------------------------------------------------
    @app_commands.command(name="clear", description="حذف عدد من الرسائل في هذه القناة")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.describe(amount="عدد الرسائل (1-100)")
    async def clear(self, interaction: discord.Interaction, amount: int):
        amount = max(1, min(amount, 100))
        if not interaction.channel.permissions_for(interaction.guild.me).manage_messages:
            return await interaction.response.send_message("البوت لا يملك صلاحية Manage Messages هنا.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=amount, bulk=True)
        log_event(interaction.guild.id, "moderation",
                  f"Clear {len(deleted)} messages in #{interaction.channel.name} by {interaction.user}")
        await _mod_log(interaction.guild, "clear", "🧹 حذف رسائل",
                       f"تم حذف **{len(deleted)}** رسالة في {interaction.channel.mention}",
                       (("المشرف", str(interaction.user), True),))
        await interaction.followup.send(f"🧹 تم حذف {len(deleted)} رسالة.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(ModerationCog(bot))
