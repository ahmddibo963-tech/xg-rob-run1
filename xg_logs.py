# -*- coding: utf-8 -*-
"""XG ROB RUN — Full logging system (16 independent event types).

كل نوع سجل له: مفتاح تفعيل مستقل + روم مستقل من الداشبورد،
مع الرجوع إلى روم السجلات الافتراضي عند ترك الحقل فارغاً.
"""
from datetime import datetime, timezone

import discord
from discord.ext import commands

from xg_core import get_module_settings, log_channel_for, hex_to_color, DEFAULT_EMBED_COLOR

# لون كل نوع سجل
EVENT_COLORS = {
    "message_edit": 0xFEE75C, "message_delete": 0xED4245, "member_join": 0x57F287,
    "member_leave": 0xE67E22, "role_create": 0x57F287, "role_delete": 0xED4245,
    "role_update": 0xFEE75C, "channel_create": 0x57F287, "channel_delete": 0xED4245,
    "channel_update": 0xFEE75C, "voice": 0x5865F2, "ban": 0xED4245, "unban": 0x57F287,
    "kick": 0xE91E63, "nickname": 0xEB459E, "server": 0x5865F2,
}


def utcnow():
    return datetime.now(timezone.utc)


class LogsCog(commands.Cog):
    """سجلات متكاملة: 16 نوعاً مع روم مستقل لكل نوع."""

    def __init__(self, bot):
        self.bot = bot

    # ------------------------------------------------------------------
    async def send_log(self, guild, event_key, *, title, description=None, fields=(),
                       author=None, footer=None):
        """يرسل سجل الحدث إلى رومه المخصص إن كان النوع مفعلاً."""
        if guild is None:
            return
        settings = get_module_settings(guild.id, "logs")
        if str(settings.get("enabled", "on")) != "on":
            return
        if str(settings.get(event_key, "on")) != "on":
            return
        channel = log_channel_for(guild, settings, event_key)
        if channel is None:
            return
        color = EVENT_COLORS.get(event_key, DEFAULT_EMBED_COLOR)
        embed = discord.Embed(title=title, description=description, color=color, timestamp=utcnow())
        if author is not None:
            embed.set_author(name=str(author), icon_url=author.display_avatar.url if hasattr(author, "display_avatar") else None)
        for name, value, inline in fields:
            embed.add_field(name=name, value=value[:1024] or "—", inline=inline)
        if footer:
            embed.set_footer(text=footer)
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ------------------------------------------------------------------
    # رسائل: تعديل / حذف
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if not after.guild or after.author.bot or (before.content or "") == (after.content or ""):
            return
        fields = [
            ("القناة", after.channel.mention, True),
            ("العضو", f"{after.author} (`{after.author.id}`)", True),
            ("قبل التعديل", (before.content or "[فارغ]"), False),
            ("بعد التعديل", (after.content or "[فارغ]"), False),
        ]
        await self.send_log(after.guild, "message_edit", title="✏️ تعديل رسالة", fields=fields,
                            author=after.author, footer=f"ID الرسالة: {after.id}")

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if not message.guild or message.author.bot:
            return
        attachment_note = f"\n📎 كان يحتوي {len(message.attachments)} مرفق/مرفقات" if message.attachments else ""
        fields = [
            ("القناة", message.channel.mention, True),
            ("العضو", f"{message.author} (`{message.author.id}`)", True),
            ("المحتوى", ((message.content or "[بدون نص]") + attachment_note), False),
        ]
        await self.send_log(message.guild, "message_delete", title="🗑️ حذف رسالة", fields=fields,
                            author=message.author, footer=f"ID الرسالة: {message.id}")

    # ------------------------------------------------------------------
    # أعضاء: دخول / مغادرة / طرد
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_member_join(self, member):
        created = f"<t:{int((utcnow() - member.created_at).total_seconds())}:R>" if member.created_at else "—"
        fields = [
            ("العضو", f"{member.mention} (`{member.id}`)", True),
            ("أول حساب", created, True),
            ("عدد الأعضاء الآن", str(member.guild.member_count or "—"), True),
        ]
        await self.send_log(member.guild, "member_join", title="📥 دخول عضو", fields=fields,
                            author=member)

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        # سجل المغادرة
        roles = ", ".join(r.name for r in member.roles[1:][:6]) or "—"
        fields = [
            ("العضو", f"{member} (`{member.id}`)", True),
            ("أهم الرتب", roles, False),
            ("عدد الأعضاء الآن", str(member.guild.member_count or "—"), True),
        ]
        await self.send_log(member.guild, "member_leave", title="📤 مغادرة عضو", fields=fields,
                            author=member)
        # كشف الطرد عبر سجل التدقيق
        settings = get_module_settings(member.guild.id, "logs")
        if str(settings.get("enabled", "on")) != "on" or str(settings.get("kick", "on")) != "on":
            return
        if not member.guild.me.guild_permissions.view_audit_log:
            return
        try:
            async for entry in member.guild.audit_logs(action=discord.AuditLogAction.kick, limit=5):
                if entry.target and int(entry.target.id) == member.id and \
                        (utcnow() - entry.created_at).total_seconds() < 10:
                    fields = [
                        ("العضو المطرود", f"{member} (`{member.id}`)", True),
                        ("المشرف المنفذ", f"{entry.user} (`{entry.user.id}`)", True),
                        ("السبب", entry.reason or "لم يُذكر سبب", False),
                    ]
                    await self.send_log(member.guild, "kick", title="👢 طرد عضو", fields=fields,
                                        author=member)
                    break
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ------------------------------------------------------------------
    # رتب: إنشاء / حذف / تعديل
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        fields = [
            ("الرتبة", f"{role.mention} (`{role.id}`)", True),
            ("اللون", str(role.colour), True),
        ]
        await self.send_log(role.guild, "role_create", title="➕ إنشاء رتبة", fields=fields)

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        fields = [
            ("الرتبة المحذوفة", f"{role.name} (`{role.id}`)", True),
            ("عدد الرتب الآن", str(len(role.guild.roles)), True),
        ]
        await self.send_log(role.guild, "role_delete", title="➖ حذف رتبة", fields=fields)

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        changes = []
        if before.name != after.name:
            changes.append(("الاسم", f"{before.name} ← {after.name}", False))
        if before.colour != after.colour:
            changes.append(("اللون", f"{before.colour} ← {after.colour}", False))
        perms_before, perms_after = before.permissions, after.permissions
        for attr in ("manage_guild", "manage_roles", "manage_channels", "kick_members", "ban_members",
                     "moderate_members", "administrator", "view_audit_log"):
            if getattr(perms_before, attr) != getattr(perms_after, attr):
                changes.append(("صلاحية " + attr.replace("_", " "),
                                f"{'مفعلة' if getattr(perms_after, attr) else 'معطلة'}", True))
        if not changes:
            return
        await self.send_log(after.guild, "role_update", title="🔧 تعديل رتبة",
                            description=f"الرتبة: {after.mention} (`{after.id}`)", fields=changes)

    # ------------------------------------------------------------------
    # رومات: إنشاء / حذف / تعديل
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        kind = "صوتي" if isinstance(channel, discord.VoiceChannel) else "نصي"
        fields = [
            ("الروم", f"{channel.mention} (`{channel.id}`)", True),
            ("النوع", kind, True),
            ("التصنيف", channel.category.name if channel.category else "—", True),
        ]
        await self.send_log(channel.guild, "channel_create", title="🏗️ إنشاء روم", fields=fields)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        kind = "صوتي" if isinstance(channel, discord.VoiceChannel) else "نصي"
        fields = [
            ("الروم المحذوف", f"{channel.name} (`{channel.id}`)", True),
            ("النوع", kind, True),
            ("التصنيف", channel.category.name if channel.category else "—", True),
        ]
        await self.send_log(channel.guild, "channel_delete", title="💨 حذف روم", fields=fields)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        changes = []
        if before.name != after.name:
            changes.append(("الاسم", f"{before.name} ← {after.name}", False))
        if before.category != after.category:
            changes.append(("التصنيف", f"{before.category.name if before.category else '—'} ← "
                                       f"{after.category.name if after.category else '—'}", False))
        if getattr(before, "topic", None) != getattr(after, "topic", None):
            changes.append(("الوصف", f"{(before.topic or '—')[:200]} ← {(after.topic or '—')[:200]}", False))
        if not changes:
            return
        await self.send_log(after.guild, "channel_update", title="🔧 تعديل روم",
                            description=f"الروم: {after.mention} (`{after.id}`)", fields=changes)

    # ------------------------------------------------------------------
    # الصوتيات: دخول / خروج / انتقال
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return  # كتم/تعديل حالة وليس انتقالاً
        if before.channel is None and after.channel is not None:
            action = f"🔊 دخل روم صوتي"
            desc = f"من: —\nإلى: {after.channel.mention}"
        elif before.channel is not None and after.channel is None:
            action = "📤 خرج من روم صوتي"
            desc = f"من: {before.channel.mention}\nإلى: —"
        else:
            action = "↔️ انتقل بين الرومات الصوتية"
            desc = f"من: {before.channel.mention}\nإلى: {after.channel.mention}"
        fields = [
            ("العضو", f"{member.mention} (`{member.id}`)", True),
            ("التفاصيل", desc, False),
        ]
        await self.send_log(member.guild, "voice", title=action, fields=fields, author=member)

    # ------------------------------------------------------------------
    # حظر / فك حظر
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        moderator, reason = "—", "لم يُذكر سبب"
        if guild.me.guild_permissions.view_audit_log:
            try:
                async for entry in guild.audit_logs(action=discord.AuditLogAction.ban, limit=5):
                    if entry.target and int(entry.target.id) == int(user.id) and \
                            (utcnow() - entry.created_at).total_seconds() < 10:
                        moderator, reason = str(entry.user), entry.reason or reason
                        break
            except (discord.Forbidden, discord.HTTPException):
                pass
        fields = [
            ("العضو", f"{user} (`{user.id}`)", True),
            ("المشرف المنفذ", moderator, True),
            ("السبب", reason, False),
        ]
        await self.send_log(guild, "ban", title="🔨 حظر عضو", fields=fields, author=user)

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        fields = [
            ("العضو", f"{user} (`{user.id}`)", True),
        ]
        await self.send_log(guild, "unban", title="♻️ فك حظر عضو", fields=fields, author=user)

    # ------------------------------------------------------------------
    # الأسماء المستعارة
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.nick != after.nick:
            fields = [
                ("العضو", f"{after.mention} (`{after.id}`)", True),
                ("الاسم السابق", before.nick or "—", True),
                ("الاسم الجديد", after.nick or "—", True),
            ]
            await self.send_log(after.guild, "nickname", title="📛 تغيير اسم عضو", fields=fields,
                                author=after)

    # ------------------------------------------------------------------
    # إعدادات السيرفر
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_guild_update(self, before, after):
        changes = []
        if before.name != after.name:
            changes.append(("اسم السيرفر", f"{before.name} ← {after.name}", False))
        if before.verification_level != after.verification_level:
            changes.append(("مستوى التحقق", f"{before.verification_level} ← {after.verification_level}", True))
        if before.icon != after.icon:
            changes.append(("الصورة", "تم تغيير صورة السيرفر", True))
        if before.mfa_level != after.mfa_level:
            changes.append(("التحقق الثنائي للإدارة", "تم تغييره", True))
        if not changes:
            return
        await self.send_log(after.guild, "server", title="🏠 تغيير في إعدادات السيرفر", fields=changes)


async def setup(bot):
    await bot.add_cog(LogsCog(bot))
