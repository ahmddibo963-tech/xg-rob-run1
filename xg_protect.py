# -*- coding: utf-8 -*-
"""XG ROB RUN — Anti-Nuke Protection (نظام الحماية الشامل).

حماية السيرفر من التخريب بنمط ProBot:
- حذف/إنشاء الرومات والرتب بشكل مشبوه (مع حدود ونافذة زمنية).
- الحظر والطرد الجماعي عبر سجل التدقيق (Audit Log) لمعرفة المنفذ.
- إضافة بوتات غير مصرح بها وإنشاء Webhooks.
- المنشن الجماعي و@everyone من غير الإدارة.
- قائمة حماية بيضاء (رتب/أعضاء) + عقاب تلقائي (كتم/طرد/حظر) + سجل كامل.

كل الإعدادات تُدار من الداشبورد (نظام Anti-Nuke Protection) وتُحفظ في قاعدة البيانات.
"""
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands

from xg_core import get_module_settings, log_event, quality_color, save_module_settings

AUDIT_LOOKBACK = 90      # ثواني البحث في سجل التدقيق عن منفّذ العملية
PUNISH_COOLDOWN = 20.0   # منع تكرار العقاب على نفس العضو خلال هذه المدة
PROTECT_COLOR = 0xED4245
WARN_COLOR = 0xFEE75C


class ProtectCog(commands.Cog):
    """Anti-Nuke Protection — يراقب عمليات التخريب ويعاقب المنفّذ تلقائياً."""

    def __init__(self, bot):
        self.bot = bot
        self.strikes = defaultdict(deque)   # (guild_id, user_id, kind) -> أزمنة العمليات
        self.last_punish = {}               # (guild_id, user_id) -> آخر وقت عقاب
        self.mention_hit = {}               # (guild_id, user_id) -> آخر مخالفة منشن

    # ------------------------------------------------------------------
    # أدوات مساعدة
    # ------------------------------------------------------------------
    def _cfg(self, guild):
        return get_module_settings(guild.id, "protect")

    def _is_on(self, cfg, key):
        return str(cfg.get("enabled", "on")) == "on" and str(cfg.get(key, "on")) == "on"

    def _limit(self, cfg, key, default):
        try:
            return max(1, int(cfg.get(key, default)))
        except (ValueError, TypeError):
            return default

    def _window(self, cfg, key, default=10):
        try:
            return max(3, int(cfg.get(key, default)))
        except (ValueError, TypeError):
            return default

    def _is_exempt(self, guild, member, cfg=None):
        """الاستثناء: مالك السيرفر، البوت نفسه، وقائمة الحماية البيضاء فقط.

        بقية الإدارة (حتى Admin) خاضعة للحماية — هذا جوهر Anti-Nuke.
        """
        if member is None:
            return True  # لا نعرف المنفّذ → لا نعاقب أحد بالخطأ
        if self.bot.user and member.id == self.bot.user.id:
            return True
        if member.id == guild.owner_id:
            return True
        cfg = cfg or self._cfg(guild)
        for uid in str(cfg.get("whitelist_user_ids", "")).split(","):
            if uid.strip().isdigit() and str(member.id) == uid.strip():
                return True
        roles = getattr(member, "roles", [])
        for rid in str(cfg.get("whitelist_role_ids", "")).split(","):
            rid = rid.strip()
            if rid.isdigit() and discord.utils.get(roles, id=int(rid)):
                return True
        return False

    async def _executor_of(self, guild, action, target_id):
        """يجد من نفّذ العملية من أحدث سجلات التدقيق."""
        try:
            async for entry in guild.audit_logs(limit=6, action=action):
                if getattr(entry.target, "id", None) == target_id:
                    if (discord.utils.utcnow() - entry.created_at).total_seconds() <= AUDIT_LOOKBACK:
                        return entry.user
                    return None
        except (discord.Forbidden, discord.HTTPException, discord.ClientException):
            return None
        return None

    async def _recent_executor(self, guild, action):
        """آخر منفّذ لعملية من نوع معين (مفيد لعمليات بلا هدف ثابت مثل Webhooks)."""
        try:
            async for entry in guild.audit_logs(limit=3, action=action):
                if (discord.utils.utcnow() - entry.created_at).total_seconds() <= AUDIT_LOOKBACK:
                    return entry.user
        except (discord.Forbidden, discord.HTTPException, discord.ClientException):
            return None
        return None

    async def _protect_log(self, guild, title, description, fields=(), color=PROTECT_COLOR):
        log_event(guild.id, "protect", f"{title} — {description}"[:500])
        cfg = self._cfg(guild)
        ch_id = str(cfg.get("protect_log_channel_id", ""))
        channel = guild.get_channel(int(ch_id)) if ch_id.isdigit() else None
        if not channel:
            return
        embed = discord.Embed(title=title, description=description[:4000], color=color,
                              timestamp=datetime.now(timezone.utc))
        for name, value, inline in fields:
            embed.add_field(name=name, value=str(value)[:1024] or "—", inline=inline)
        embed.set_footer(text="XG ROB RUN • Anti-Nuke Protection")
        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    def _over_limit(self, cfg, guild, user_id, kind, limit_key, limit_default, window_key="action_window"):
        """يزيد عدّاد العمليات ويعيد True عند تجاوز الحد داخل النافذة الزمنية."""
        now = time.monotonic()
        q = self.strikes[(guild.id, str(user_id), kind)]
        q.append(now)
        window = self._window(cfg, window_key, 10)
        while q and now - q[0] > window:
            q.popleft()
        return len(q) > self._limit(cfg, limit_key, limit_default)

    async def _punish(self, guild, member, cfg, reason):
        """ينفّذ العقاب المحدد من الإعدادات مع بدائل آمنة عند نقص الصلاحيات."""
        if member is None or not isinstance(member, discord.Member):
            return "لم يُنفّذ (المنفّذ غير معروف أو غادر السيرفر)"
        key = (guild.id, str(member.id))
        now = time.monotonic()
        if now - self.last_punish.get(key, 0) < PUNISH_COOLDOWN:
            return "تم تجاهل العقاب (نُفّذ مؤخراً)"
        self.last_punish[key] = now
        mode = str(cfg.get("punishment", "timeout"))
        me = guild.me
        if member.top_role >= me.top_role or member.id == guild.owner_id:
            return "لم يُنفّذ: رتبة العضو أعلى من رتبة البوت"
        try:
            if mode == "ban" and me.guild_permissions.ban_members:
                await member.ban(reason=reason, delete_message_days=0)
                return "حظر نهائي (Ban)"
            if mode == "kick" and me.guild_permissions.kick_members:
                await member.kick(reason=reason)
                return "طرد من السيرفر (Kick)"
            if me.guild_permissions.moderate_members:
                await member.timeout(timedelta(minutes=60), reason=reason)
                return "كتم 60 دقيقة (Timeout)"
            return "لم يُنفّذ: البوت لا يملك صلاحية العقاب"
        except (discord.Forbidden, discord.HTTPException) as exc:
            return f"فشل التنفيذ: {type(exc).__name__}"

    # ------------------------------------------------------------------
    # حماية الرومات
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        guild = channel.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_channel_delete"):
            return
        executor = await self._executor_of(guild, discord.AuditLogAction.channel_delete, channel.id)
        if self._is_exempt(guild, executor, cfg):
            return
        over = self._over_limit(cfg, guild, executor.id, "channel_delete",
                                "channel_delete_limit", 3)
        await self._protect_log(
            guild, "💨 حذف روم — مراقبة",
            f"{executor.mention} حذف الروم **#{channel.name}**.",
            [("المنفّذ", str(executor)), ("الروم المحذوف", f"#{channel.name}"),
             ("الحالة", "تجاوز الحد → عقاب" if over else "داخل مراقبة الحدود")],
            color=WARN_COLOR if not over else PROTECT_COLOR)
        if over:
            result = await self._punish(guild, executor, cfg,
                                        "Anti-Nuke: حذف رومات بشكل جماعي")
            await self._protect_log(guild, "🛡️ عقاب تلقائي — حذف رومات",
                                    f"{executor.mention} تجاوز حد حذف الرومات.\nالنتيجة: **{result}**",
                                    [("المنفّذ", str(executor)), ("العقاب", result)])

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        guild = channel.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_channel_create"):
            return
        executor = await self._executor_of(guild, discord.AuditLogAction.channel_create, channel.id)
        if self._is_exempt(guild, executor, cfg):
            return
        over = self._over_limit(cfg, guild, executor.id, "channel_create",
                                "channel_create_limit", 6)
        if over:
            result = await self._punish(guild, executor, cfg,
                                        "Anti-Nuke: إنشاء رومات بشكل جماعي")
            await self._protect_log(guild, "🛡️ عقاب تلقائي — إنشاء رومات",
                                    f"{executor.mention} تجاوز حد إنشاء الرومات.\nالنتيجة: **{result}**",
                                    [("المنفّذ", str(executor)), ("العقاب", result)])

    # ------------------------------------------------------------------
    # حماية الرتب
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        guild = role.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_role_delete"):
            return
        executor = await self._executor_of(guild, discord.AuditLogAction.role_delete, role.id)
        if self._is_exempt(guild, executor, cfg):
            return
        over = self._over_limit(cfg, guild, executor.id, "role_delete",
                                "role_delete_limit", 3)
        await self._protect_log(
            guild, "➖ حذف رتبة — مراقبة",
            f"{executor.mention} حذف الرتبة **@{role.name}**.",
            [("المنفّذ", str(executor)), ("الرتبة المحذوفة", f"@{role.name}"),
             ("الحالة", "تجاوز الحد → عقاب" if over else "داخل مراقبة الحدود")],
            color=WARN_COLOR if not over else PROTECT_COLOR)
        if over:
            result = await self._punish(guild, executor, cfg,
                                        "Anti-Nuke: حذف الرتب بشكل جماعي")
            await self._protect_log(guild, "🛡️ عقاب تلقائي — حذف رتب",
                                    f"{executor.mention} تجاوز حد حذف الرتب.\nالنتيجة: **{result}**",
                                    [("المنفّذ", str(executor)), ("العقاب", result)])

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        guild = role.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_role_create"):
            return
        executor = await self._executor_of(guild, discord.AuditLogAction.role_create, role.id)
        if self._is_exempt(guild, executor, cfg):
            return
        over = self._over_limit(cfg, guild, executor.id, "role_create",
                                "role_create_limit", 6)
        if over:
            result = await self._punish(guild, executor, cfg,
                                        "Anti-Nuke: إنشاء الرتب بشكل جماعي")
            await self._protect_log(guild, "🛡️ عقاب تلقائي — إنشاء رتب",
                                    f"{executor.mention} أنشأ عدد رتب فوق الحد المسموح "
                                    f"(آخرها **@{role.name}**).\nالنتيجة: **{result}**",
                                    [("المنفّذ", str(executor)), ("العقاب", result)])

    # ------------------------------------------------------------------
    # حماية الحظر والطرد الجماعي
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_ban"):
            return
        executor = await self._executor_of(guild, discord.AuditLogAction.ban, user.id)
        if self._is_exempt(guild, executor, cfg):
            return
        over = self._over_limit(cfg, guild, executor.id, "ban", "ban_limit", 3)
        await self._protect_log(
            guild, "🔨 حظر عضو — مراقبة",
            f"{executor.mention} حظر **{user}**.",
            [("المنفّذ", str(executor)), ("المحظور", str(user)),
             ("الحالة", "تجاوز الحد → عقاب" if over else "داخل مراقبة الحدود")],
            color=WARN_COLOR if not over else PROTECT_COLOR)
        if over:
            result = await self._punish(guild, executor, cfg,
                                        "Anti-Nuke: حظر أعضاء بشكل جماعي")
            await self._protect_log(guild, "🛡️ عقاب تلقائي — حظر جماعي",
                                    f"{executor.mention} تجاوز حد الحظر.\nالنتيجة: **{result}**",
                                    [("المنفّذ", str(executor)), ("العقاب", result)])

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        guild = member.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_kick"):
            return
        # المغادرة الطوعية لا تملك سجل طرد — نبحث فقط عن منفّذ طرد حديث
        executor = await self._executor_of(guild, discord.AuditLogAction.member_kick, member.id)
        if executor is None or self._is_exempt(guild, executor, cfg):
            return
        over = self._over_limit(cfg, guild, executor.id, "kick", "kick_limit", 3)
        await self._protect_log(
            guild, "👢 طرد عضو — مراقبة",
            f"{executor.mention} طرد **{member}**.",
            [("المنفّذ", str(executor)), ("المطرود", str(member)),
             ("الحالة", "تجاوز الحد → عقاب" if over else "داخل مراقبة الحدود")],
            color=WARN_COLOR if not over else PROTECT_COLOR)
        if over:
            result = await self._punish(guild, executor, cfg,
                                        "Anti-Nuke: طرد أعضاء بشكل جماعي")
            await self._protect_log(guild, "🛡️ عقاب تلقائي — طرد جماعي",
                                    f"{executor.mention} تجاوز حد الطرد.\nالنتيجة: **{result}**",
                                    [("المنفّذ", str(executor)), ("العقاب", result)])

    # ------------------------------------------------------------------
    # حماية الـ Webhooks والبوتات المضافة
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        guild = channel.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_webhook"):
            return
        executor = await self._recent_executor(guild, discord.AuditLogAction.webhook_create)
        if executor is None or self._is_exempt(guild, executor, cfg):
            return
        await self._protect_log(
            guild, "🕸️ إنشاء Webhook",
            f"{executor.mention} أنشأ Webhook في **#{channel.name}**. "
            "الـ Webhooks تُستخدم غالباً في هجمات السبام — راجعها من إعدادات السيرفر.",
            [("المنفّذ", str(executor)), ("القناة", f"#{channel.name}")])

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if not member.bot or not member.guild:
            return
        guild = member.guild
        cfg = self._cfg(guild)
        if not self._is_on(cfg, "anti_bot_add"):
            return
        executor = await self._recent_executor(guild, discord.AuditLogAction.bot_add)
        if executor is not None and self._is_exempt(guild, executor, cfg):
            return  # أضافه مالك السيرفر أو عضو موثوق
        try:
            await member.kick(reason="Anti-Nuke: إضافة بوت غير مصرح به")
            kicked = "تم طرد البوت من السيرفر"
        except (discord.Forbidden, discord.HTTPException):
            kicked = "لم أستطع طرد البوت — ارفع رتبة البوت"
        await self._protect_log(
            guild, "🤖 بوت غير مصرّح به",
            f"دخل البوت **{member}** إلى السيرفر."
            + (f" وأضافه {executor.mention}." if executor else " ولم أتمكن من تحديد من أضافه.")
            + f"\n{kicked}",
            [("البوت المضاف", str(member)),
             ("المضيف", str(executor) if executor else "غير معروف"),
             ("الإجراء", kicked)])

    # ------------------------------------------------------------------
    # حماية المنشن الجماعي و @everyone
    # ------------------------------------------------------------------
    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return
        author = message.author
        if not isinstance(author, discord.Member):
            return
        guild = message.guild
        cfg = self._cfg(guild)
        if str(cfg.get("enabled", "on")) != "on":
            return
        if self._is_exempt(guild, author, cfg):
            return
        perms = author.guild_permissions
        if perms.administrator or perms.manage_messages:
            return  # الإدارة مستثناة من فلاتر المنشن
        content = message.content or ""
        hit_everyone = self._is_on(cfg, "anti_everyone") and \
            ("@everyone" in content or "@here" in content)
        mention_count = len(message.mentions) + len(message.role_mentions)
        over_mentions = mention_count >= self._limit(cfg, "mass_mention_limit", 8)
        if not (hit_everyone or over_mentions):
            return
        now = time.monotonic()
        key = (guild.id, str(author.id))
        previous = self.mention_hit.get(key, 0)
        self.mention_hit[key] = now
        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            return
        if now - previous <= 60:
            result = "كتم 10 دقائق (تكرار المخالفة)"
            try:
                await author.timeout(timedelta(minutes=10),
                                     reason="Anti-Nuke: منشن جماعي متكرر")
            except (discord.Forbidden, discord.HTTPException):
                result = "لم أستطع الكتم — ارفع رتبة البوت"
        else:
            result = "حذف الرسالة + تحذير"
        try:
            await message.channel.send(
                f"{author.mention} توقفت رسالتك: " +
                ("منشن جماعي غير مسموح." if over_mentions else "@everyone غير مسموح من غير الإدارة."),
                delete_after=6)
        except (discord.Forbidden, discord.HTTPException):
            pass
        await self._protect_log(
            guild, "📣 حماية من المنشن الجماعي",
            f"{author.mention} أرسل رسالة بمنشن جماعي وتم التعامل معها.",
            [("العضو", str(author)), ("عدد المنشن", str(mention_count)),
             ("@everyone/@here", "نعم" if hit_everyone else "لا"), ("الإجراء", result)])

    # ------------------------------------------------------------------
    # أوامر الإدارة
    # ------------------------------------------------------------------
    @app_commands.command(name="protect-status", description="عرض حالة نظام الحماية Anti-Nuke")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def protect_status(self, interaction: discord.Interaction):
        cfg = self._cfg(interaction.guild)
        me = interaction.guild.me
        needed = {"view_audit_log": "عرض سجل التدقيق", "moderate_members": "الكتم",
                  "kick_members": "الطرد", "ban_members": "الحظر"}
        missing = [name for attr, name in needed.items() if not getattr(me.guild_permissions, attr, False)]
        rows = [
            ("النظام ككل", "مفعّل" if str(cfg.get("enabled", "on")) == "on" else "متوقف"),
            ("العقاب التلقائي", {"timeout": "كتم 60 دقيقة", "kick": "طرد", "ban": "حظر"}
             .get(str(cfg.get("punishment", "timeout")), "كتم")),
            ("حذف الرومات", "حماية حتى 3" if self._is_on(cfg, "anti_channel_delete") else "متوقف"),
            ("إنشاء الرومات", "حماية حتى 6" if self._is_on(cfg, "anti_channel_create") else "متوقف"),
            ("حذف الرتب", "حماية حتى 3" if self._is_on(cfg, "anti_role_delete") else "متوقف"),
            ("إنشاء الرتب", "حماية حتى 6" if self._is_on(cfg, "anti_role_create") else "متوقف"),
            ("الحظر الجماعي", "حماية حتى 3" if self._is_on(cfg, "anti_ban") else "متوقف"),
            ("الطرد الجماعي", "حماية حتى 3" if self._is_on(cfg, "anti_kick") else "متوقف"),
            ("الـ Webhooks", "حماية" if self._is_on(cfg, "anti_webhook") else "متوقف"),
            ("البوتات المضافة", "حماية" if self._is_on(cfg, "anti_bot_add") else "متوقف"),
            ("@everyone", "محجوب عن غير الإدارة" if self._is_on(cfg, "anti_everyone") else "متوقف"),
            ("حد المنشن الجماعي", str(self._limit(cfg, "mass_mention_limit", 8))),
            ("روم سجل الحماية", "محدد" if str(cfg.get("protect_log_channel_id", "")).isdigit() else "غير محدد"),
        ]
        whitelist = self.whitelist_members(interaction.guild, cfg)
        embed = discord.Embed(title="🛡️ حالة نظام الحماية Anti-Nuke",
                              description="مراقبة التخريب وعقاب المنفّذ تلقائياً — الإعدادات من الداشبورد.",
                              color=quality_color(interaction.guild.id))
        for name, value in rows:
            embed.add_field(name=name, value=value, inline=True)
        embed.add_field(name="قائمة الحماية البيضاء",
                        value=", ".join(m.mention for m in whitelist) or "فارغة",
                        inline=False)
        if missing:
            embed.add_field(name="⚠️ صلاحيات ناقصة عن البوت",
                            value="، ".join(missing) + " — لا يمكن تنفيذ بعض العقوبات",
                            inline=False)
        embed.set_footer(text="XG ROB RUN • Anti-Nuke Protection")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    def whitelist_members(self, guild, cfg):
        ids = [x.strip() for x in str(cfg.get("whitelist_user_ids", "")).split(",")
               if x.strip().isdigit()]
        return [m for m in (guild.get_member(int(i)) for i in ids) if m]

    @app_commands.command(name="protect-whitelist",
                          description="إضافة/إزالة عضو من قائمة الحماية البيضاء (مستثنى من Anti-Nuke)")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(action="اختر إضافة أو إزالة", member="العضو المستهدف")
    @app_commands.choices(action=[
        app_commands.Choice(name="إضافة إلى القائمة", value="add"),
        app_commands.Choice(name="إزالة من القائمة", value="remove")])
    async def protect_whitelist(self, interaction: discord.Interaction,
                                action: app_commands.Choice[str], member: discord.Member):
        cfg = self._cfg(interaction.guild)
        ids = [x.strip() for x in str(cfg.get("whitelist_user_ids", "")).split(",")
               if x.strip().isdigit()]
        uid = str(member.id)
        if action.value == "add":
            if uid in ids:
                return await interaction.response.send_message(
                    f"{member.mention} موجود في قائمة الحماية أصلاً.", ephemeral=True)
            ids.append(uid)
            msg = f"✅ أُضيف {member.mention} إلى قائمة الحماية البيضاء — لن يُعاقب من نظام Anti-Nuke."
        else:
            if uid not in ids:
                return await interaction.response.send_message(
                    f"{member.mention} ليس في قائمة الحماية.", ephemeral=True)
            ids.remove(uid)
            msg = f"🗑️ أُزيل {member.mention} من قائمة الحماية البيضاء."
        cfg["whitelist_user_ids"] = ",".join(ids)
        save_module_settings(interaction.guild.id, "protect", cfg)
        log_event(interaction.guild.id, "protect", f"Whitelist {action.value}: {member}")
        await interaction.response.send_message(msg, ephemeral=True)


async def automod_punish(guild, member, cfg, reason):
    """ينفّذ عقاب AutoMod المحدد من الإعدادات (timeout بنافذة زمنية / kick / ban).

    دالة مستقلة على مستوى الوحدة لاستخدامها من معالج الرسائل في app.py وxg_extra.
    """
    if member is None or not isinstance(member, discord.Member):
        return
    if member.id == guild.owner_id or (guild.me and member.top_role >= guild.me.top_role):
        return
    if not (guild.me and guild.me.guild_permissions.moderate_members
            or guild.me and guild.me.guild_permissions.kick_members
            or guild.me and guild.me.guild_permissions.ban_members):
        return
    mode = str(cfg.get("punishment", "timeout"))
    try:
        minutes = max(1, min(28 * 24 * 60, int(cfg.get("timeout_minutes", 10) or 10)))
    except (ValueError, TypeError):
        minutes = 10
    me = guild.me
    try:
        if mode == "ban" and me.guild_permissions.ban_members:
            await member.ban(reason=reason, delete_message_days=0)
        elif mode == "kick" and me.guild_permissions.kick_members:
            await member.kick(reason=reason)
        elif mode != "none" and me.guild_permissions.moderate_members:
            await member.timeout(timedelta(minutes=minutes), reason=reason)
    except (discord.Forbidden, discord.HTTPException):
        pass


async def setup(bot):
    await bot.add_cog(ProtectCog(bot))
