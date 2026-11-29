import os, time, asyncio, threading, secrets, sqlite3, json, re, traceback, base64, socket, logging
from logging.handlers import RotatingFileHandler
from collections import defaultdict, deque
from datetime import datetime, timezone
from urllib.parse import urlencode
import xg_selfheal
# أهم سطر بالإقلاع: يفحص وينصلح مكتبات الصوت (discord.py / davey / PyNaCl ...)
# *قبل* استيراد discord — لأن import discord يحمل davey فوراً بالذاكرة،
# وإذا كانت النسخة الخاطئة (davey 0.2.0) صارت بالذاكرة يصير صمت تام بالرومات
# حتى لو pip صحح القرص بعد شوية. إذا انصلحت شي هون البوت يعيد تشغيل نفسه
# تلقائياً بـ os.execv فيشتغل بالنسخ السليمة (مع keepalive يرجع خلال ثواني).
xg_selfheal.audit_and_fix()

APP_VERSION = "v3.2"
print("[XG] ==========================================")
print("[XG]   XG ROB RUN v3.2 — النسخة الجديدة 2026-11-28")
print("[XG]   صوت الغاني انصلح + الأذكار بخط كبير + نشر 24/7 + دعم بايثون 3.15")
print("[XG] ==========================================")
import httpx
import discord
from discord.ext import commands
from discord import app_commands
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, HTTPException, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from fastapi.templating import Jinja2Templates
import uvicorn

from xg_core import (
    GAMES, GAME_EMOJI, GAME_ROLE_NAMES, ROLE_DEFS, STAFF, MODULES, MODULE_BY_KEY,
    db, log_event, get_config, save_config, get_module_settings, save_module_settings,
    log_channel_for, quality_color, hex_to_color, parse_json_list, sanitize_command_name,
    module_groups, migrate_legacy_modules, enabled_modules_for, MODULE_GROUP_KEYS,
    GENERAL_COMMANDS,
    bot_guild_upsert, bot_guild_delete, bot_guilds_all, bot_guilds_sync,
    bot_event_add, bot_events_recent,
)
from xg_welcome_img import render_welcome_image, welcome_templates
from xg_roles import GameView, register_role_systems, self_role_entries, color_entries
from xg_protect import automod_punish
import xg_web

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
ENV_PATH = os.path.join(ROOT, ".env")
load_dotenv(ENV_PATH, override=True)
# Generate and persist a local session secret automatically if missing.
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip()
if not SESSION_SECRET:
    SESSION_SECRET = secrets.token_urlsafe(48)
    try:
        with open(ENV_PATH, "a", encoding="utf-8") as env_file:
            env_file.write("\nSESSION_SECRET=" + SESSION_SECRET + "\n")
    except OSError:
        pass
TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "").strip()
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "").strip()

# ---------------------------------------------------------------------------
# سجل أخطاء دائم في ملف بجانب البوت (xg_errors.log)
# يجمع كل أخطاء الأوامر والاتصال حتى لو كانت نافذة الكونسول مخفية (تشغيل VBS)،
# حتى ما تنفقد رسائل مثل "The application did not respond" بدون سبب معروف.
# ---------------------------------------------------------------------------
ERROR_LOG_PATH = os.path.join(ROOT, "xg_errors.log")


def log_runtime_error(title: str, exc=None):
    """يكتب خطأ بالتاريخ والتفاصيل الكاملة في xg_errors.log — آمن للنداء من أي مكان."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(ERROR_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{stamp}] {title}\n")
            if exc is not None:
                fh.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            fh.write("-" * 64 + "\n")
    except OSError:
        pass


try:
    _ROOT_LOGGER = logging.getLogger()
    _ROOT_LOGGER.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) and getattr(h, "xg_file_log", False)
               for h in _ROOT_LOGGER.handlers):
        _XG_FILE_HANDLER = RotatingFileHandler(ERROR_LOG_PATH, maxBytes=2_000_000,
                                               backupCount=2, encoding="utf-8")
        _XG_FILE_HANDLER.xg_file_log = True
        _XG_FILE_HANDLER.setFormatter(logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s"))
        _ROOT_LOGGER.addHandler(_XG_FILE_HANDLER)
    logging.getLogger("discord").setLevel(logging.INFO)  # رسائل الاتصال/الجيت واي تنحفظ بالملف
except Exception:
    pass


def _client_id_from_token(token: str) -> str:
    """يستخرج معرّف التطبيق (Client ID) من التوكن نفسه — الجزء الأول منه
    Base64 لمعرّف البوت. بهذا يبقى رابط الدعوة صحيحاً حتى لو نسي المستخدم
    كتابة DISCORD_CLIENT_ID في ملف .env."""
    try:
        part = token.split(".")[0]
        part += "=" * (-len(part) % 4)
        return str(int.from_bytes(base64.urlsafe_b64decode(part), "big"))
    except Exception:
        return ""


if not CLIENT_ID and TOKEN:
    CLIENT_ID = _client_id_from_token(TOKEN)
REDIRECT_URI = os.getenv("DASHBOARD_REDIRECT_URI", "http://127.0.0.1:8080/callback")
HOST = os.getenv("DASHBOARD_HOST", "127.0.0.1")
PORT = int(os.getenv("DASHBOARD_PORT", "8080"))
DB = os.path.join(ROOT, "itsahmed_dashboard.db")
START_TIME = time.time()
OWNER_ID_CACHE = {"id": "", "at": 0.0}   # معرف مالك التطبيق + زمن آخر جلب

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

spam_cache = defaultdict(deque)
raid_cache = defaultdict(deque)
tmp_last_response = {}


def invite_url():
    """رابط دعوة البوت الصحيح دائماً — يستخدم CLIENT_ID أو يستخرجه من التوكن."""
    perms = discord.Permissions(view_channel=True, send_messages=True, embed_links=True,
                                attach_files=True, read_message_history=True, add_reactions=True,
                                use_external_emojis=True, manage_roles=True, manage_channels=True,
                                manage_messages=True, manage_nicknames=True, kick_members=True,
                                ban_members=True, moderate_members=True, view_audit_log=True,
                                connect=True, speak=True, move_members=True, mute_members=True,
                                deafen_members=True)
    return "https://discord.com/oauth2/authorize?" + urlencode({
        "client_id": CLIENT_ID or _client_id_from_token(TOKEN) or "0",
        "scope": "bot applications.commands", "permissions": str(perms.value)})


def bot_status():
    """حالة البوت الفعلية التي تُعرض في الداشبورد."""
    ready = bot.is_ready()
    invite = invite_url()
    raw_latency = bot.latency if bot.is_ready() else 0
    latency = raw_latency if raw_latency == raw_latency else 0  # حماية من NaN
    bot_name = "XG ROB RUN"
    avatar_url = ""
    try:
        if bot.user:
            bot_name = bot.user.name
            avatar_url = bot.user.display_avatar.replace(size=128).url
    except Exception:
        pass
    return {"ready": ready,
            "latency_ms": int(latency * 1000) if ready else None,
            "uptime_seconds": int(time.time() - START_TIME),
            "guild_count": len(bot.guilds),
            "bot_name": bot_name,
            "avatar_url": avatar_url,
            "invite": invite}


# ---------------------------------------------------------------------------
# Tickets (نظام التذاكر الحالي — محفوظ كما هو)
# ---------------------------------------------------------------------------

def ticket_types_for(guild_id):
    cfg = get_module_settings(guild_id, "status_ticket")
    raw = cfg.get("ticket_types_json", "[]")
    return [x for x in parse_json_list(raw, max_items=25)
            if x.get("key") and x.get("label")]


class TicketTypeSelect(discord.ui.Select):
    def __init__(self, guild_id):
        items = ticket_types_for(guild_id)
        options = []
        for item in items:
            options.append(discord.SelectOption(
                label=str(item.get("label", "تذكرة"))[:100],
                value=str(item.get("key"))[:100],
                emoji=str(item.get("emoji", "🎫"))[:100] if item.get("emoji") else None,
                description=str(item.get("description", ""))[:100] or None))
        if not options:
            options = [discord.SelectOption(label="الدعم العام", value="default", emoji="🎫")]
        super().__init__(placeholder="اختر نوع التذكرة...", min_values=1, max_values=1,
                         options=options, custom_id="xg:tickets:type")
        self.guild_id = str(guild_id)

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        member = interaction.user
        if not guild or not isinstance(member, discord.Member):
            return await interaction.response.send_message("افتح التذكرة من داخل السيرفر.", ephemeral=True)
        cfg = get_module_settings(guild.id, "status_ticket")
        if str(cfg.get("tickets_enabled", "on")) != "on":
            return await interaction.response.send_message("نظام التذاكر متوقف حالياً.", ephemeral=True)
        selected = self.values[0]
        item = next((x for x in ticket_types_for(guild.id) if str(x.get("key")) == selected), None)
        if selected != "default" and item is None:
            return await interaction.response.send_message("هذه الفئة لم تعد متاحة. حدّث لوحة التذاكر.", ephemeral=True)
        safe_key = re.sub(r"[^a-z0-9-]", "", selected.lower())[:18] or "support"
        existing = next((c for c in guild.text_channels if c.topic and f"xg-ticket:{member.id}:" in c.topic), None)
        if existing:
            return await interaction.response.send_message(f"لديك تذكرة مفتوحة بالفعل: {existing.mention}", ephemeral=True)
        category_id = (item or {}).get("category_id") or cfg.get("ticket_category_id", "")
        category = guild.get_channel(int(category_id)) if str(category_id).isdigit() else None
        overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                      member: discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                          read_message_history=True, attach_files=True,
                                                          embed_links=True)}
        staff_ids = (item or {}).get("staff_role_ids") or [x for x in str(cfg.get("staff_role_ids", "")).split(",") if x]
        notify_ids = (item or {}).get("notify_role_ids") or []
        for rid in set(str(x) for x in list(staff_ids) + list(notify_ids)):
            role = guild.get_role(int(rid)) if rid.isdigit() else None
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                               read_message_history=True)
        if guild.me:
            overwrites[guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True,
                                                               read_message_history=True, manage_channels=True,
                                                               manage_messages=True)
        label = (item or {}).get("label", "الدعم العام")
        safe_username = re.sub(r"[^a-z0-9-]", "", member.name.lower())[:12] or str(member.id)[-6:]
        channel = await guild.create_text_channel(
            name=f"ticket-{safe_key}-{safe_username}",
            category=category if isinstance(category, discord.CategoryChannel) else None,
            overwrites=overwrites, topic=f"xg-ticket:{member.id}:{selected}",
            reason=f"XG ticket opened by {member}")
        message = (item or {}).get("message", "أهلاً بك! اشرح طلبك هنا.")
        mention_roles = []
        for rid in notify_ids:
            role = guild.get_role(int(rid)) if str(rid).isdigit() else None
            if role:
                mention_roles.append(role)
        embed = discord.Embed(title=label, description=f"{member.mention}\n{message}\n\nاستخدم `/close_ticket` عند الانتهاء.",
                              color=quality_color(guild.id))
        await channel.send(content=" ".join(r.mention for r in mention_roles) or None, embed=embed,
                           view=TicketControlsView(),
                           allowed_mentions=discord.AllowedMentions(roles=True, users=True))
        log_event(guild.id, "ticket_created", f"{member} opened {label}: {channel.name}")
        await interaction.response.send_message(f"تم فتح تذكرتك: {channel.mention}", ephemeral=True)


class TicketCloseButton(discord.ui.Button):
    def __init__(self):
        super().__init__(label="إغلاق التذكرة", emoji="🔒", style=discord.ButtonStyle.danger,
                         custom_id="xg:tickets:close")

    async def callback(self, interaction: discord.Interaction):
        channel = interaction.channel
        topic = getattr(channel, "topic", None)
        owner_id = topic.split(":")[1] if topic and topic.startswith("xg-ticket:") else ""
        if not (interaction.user.guild_permissions.manage_channels or owner_id == str(interaction.user.id)):
            return await interaction.response.send_message("لا تملك صلاحية إغلاق هذه التذكرة.", ephemeral=True)
        await interaction.response.send_message("سيتم إغلاق التذكرة بعد 3 ثوانٍ.", ephemeral=True)
        await asyncio.sleep(3)
        await channel.delete(reason=f"Ticket closed by {interaction.user}")


class TicketView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=None)
        self.add_item(TicketTypeSelect(guild_id))


class TicketControlsView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketCloseButton())


class Bot(commands.Bot):
    async def setup_hook(self):
        self.add_view(GameView())
        self.add_view(TicketControlsView())
        for connected_guild in self.guilds:
            self.add_view(TicketView(connected_guild.id))
        register_role_systems(self)
        for extension in ("xg_setup", "xg_logs", "xg_moderation", "xg_extra", "xg_protect", "xg_roles", "xg_music", "xg_adhkar"):
            try:
                await self.load_extension(extension)
            except Exception as exc:
                # كان قبله ExtensionError فقط — خطأ غير متوقع كان يقطع تحميل البقية ويترك
                # أوامر مثل /setup بدون معالج (رسالة "The application did not respond")
                print(f"[XG] Failed to load {extension}: {exc}")
                log_runtime_error(f"Failed to load extension {extension}", exc)
        extras = self.get_cog("ExtrasCog")
        if extras:
            extras.register_pending_suggestions()
        # مزامنة الأوامر على كل سيرفر موجود — فورية.
        # ليش؟ الأوامر "العالمية" أحياناً تتأخر تظهر بأمر ديسكورد نفسه حتى ساعة،
        # ويستخدم يكتب /play وما يطلع شي. المزامنة على السيرفر مباشرة تطلع الأوامر
        # لحظياً (منها /play و /quran و /setup) كل مرة نشغّل البوت أو نعدل عليه.
        guilds = list(self.guilds)
        synced = 0
        for g in guilds:
            if await sync_commands_to_guild(g.id):
                synced += 1
        if guilds:
            print(f"[XG] Slash commands synced instantly on {synced}/{len(guilds)} servers.")
        else:
            print("[XG] No servers yet — commands will sync instantly when the bot joins one.")
        try:
            cmds = [c.name for c in self.tree.get_commands()]
            print(f"[XG] Commands registered ({len(cmds)}): " + ", ".join("/" + n for n in cmds))
        except Exception:
            pass
        # تشخيص طبقة الصوت عند الإقلاع — يكشف discord.py/davey/ffmpeg/opus
        # القديمة أو الناقصة اللي تطلع صمت تام مع الأغاني.
        await self._audio_stack_report()

    async def _audio_stack_report(self):
        """يطبع حالة مكونات الصوت وينذر بصوت عالي إذا النسخ الحالية تسبب صمت."""
        try:
            from xg_music import (DAVEY_OK, YTDLP_OK, resolve_ffmpeg, discord_version_tuple,
                                  davey_incompatible, davey_version_tuple)
        except Exception as exc:
            print(f"[XG] audio stack report skipped: {exc}")
            return
        parts = [f"discord.py {discord.__version__}"]
        try:
            import davey as _davey
            parts.append(f"davey {getattr(_davey, '__version__', '?')} OK")
        except Exception:
            parts.append("davey MISSING")
        parts.append("yt-dlp OK" if YTDLP_OK else "yt-dlp MISSING")
        try:
            exe = await asyncio.get_running_loop().run_in_executor(None, resolve_ffmpeg)
        except Exception:
            exe = None
        parts.append(f"ffmpeg OK ({os.path.basename(exe)})" if exe else "ffmpeg MISSING")
        try:
            parts.append(f"opus {discord.opus.Encoder.get_opus_version()}")
        except Exception:
            parts.append("opus MISSING")
        print("[XG] \U0001f50a Audio stack: " + " | ".join(parts))
        if discord_version_tuple() < (2, 7):
            warn = (f"discord.py {discord.__version__} قديمة — الصوت يطلع صامت معها. "
                    "شغل STOP_24_7.bat ثم START_24_7.bat حتى يحدّث discord.py و davey.")
            print(f"[XG] \u26d4 {warn}")
            log_runtime_error(warn)
        if not DAVEY_OK:
            print("[XG] \u26d4 davey مو مثبتة — /play و /quran ما يشتغلون. "
                  "شغل STOP_24_7.bat ثم START_24_7.bat.")
        if DAVEY_OK and davey_incompatible():
            warn = (f"davey {'.'.join(map(str, davey_version_tuple()))} غير متوافقة مع discord.py — "
                    "الصوت ينرسل بتشفير ما ينفك: البوت يطلع يتحكي بالروم بس محد يسمع شي. "
                    "شغل STOP_24_7.bat ثم START_24_7.bat — بيرجعها للنسخة المتوافقة تلقائياً "
                    "(أو يدوياً: py -m pip install \"davey>=0.1.6,<0.2.0\")")
            print(f"[XG] \u26d4 {warn}")
            log_runtime_error(warn)



bot = Bot(command_prefix="!", intents=intents)
BOT_LOOP = None
REGISTERED_TICKET_GUILDS = set()


async def sync_commands_to_guild(guild_id: int) -> bool:
    """مزامنة فورية لأوامر البوت على سيرفر معين.

    ننسخ الأوامر العامة لهذا السيرفر وندفعها لديسكورد مباشرة — بهذي الطريقة
    الأوامر (/play /quran /setup ...) تظهر بالسيرفر خلال ثواني بعد تشغيل البوت،
    بدون الانتظار اللي يصير مع الأوامر العالمية (حتى ساعة).
    تسجّل أي فشل في xg_errors.log وتجرب مرتين.
    """
    obj = discord.Object(id=int(guild_id))
    for attempt in (1, 2):
        try:
            bot.tree.copy_global_to(guild=obj)
            await bot.tree.sync(guild=obj)
            return True
        except Exception as exc:
            print(f"[XG] Guild command sync failed for {guild_id} (attempt {attempt}): {exc}")
            log_runtime_error(f"guild command sync failed for {guild_id} (attempt {attempt})", exc)
            if attempt == 1:
                await asyncio.sleep(3)
    return False


async def general_commands_gate(interaction: discord.Interaction) -> bool:
    """بوابة الأوامر العامة (بنمط ProBot):
    تقرأ إعدادات وحدة general_commands من قاعدة البيانات وتمنع تنفيذ أي
    أمر سلاش معطل من لوحة التحكم في هذا السيرفر — بحفظ فوري وفعّال.
    تُركّب كـ tree.interaction_check بعد إنشاء البوت."""
    if interaction.guild is None or interaction.command is None:
        return True
    # أي خطأ غير متوقع هنا كان يخلي العضو يفصل "The application did not respond"
    # بدون أي رد — لذلك كله مغلف: عند أي فشل نسمح بتنفيذ الأمر ونسجل الخطأ.
    try:
        cfg = get_module_settings(interaction.guild.id, "general_commands")
        name = interaction.command.qualified_name
        if str(cfg.get("enabled", "on")) != "on":
            try:
                await interaction.response.send_message(
                    "⚙️ الأوامر العامة معطّلة حالياً من لوحة تحكم السيرفر.", ephemeral=True)
            except (discord.HTTPException, RuntimeError):
                pass
            return False
        disabled = set()
        for item in parse_json_list(cfg.get("commands_json", "[]"), max_items=100):
            if str(item.get("on", "1")) != "1" and item.get("key"):
                disabled.add(str(item["key"]))
        if name in disabled:
            try:
                await interaction.response.send_message(
                    f"⚙️ الأمر `/{name}` معطّل من لوحة تحكم السيرفر.", ephemeral=True)
            except (discord.HTTPException, RuntimeError):
                pass
            return False
        return True
    except Exception as exc:
        log_runtime_error("general_commands_gate crashed (الأمر مسموح)", exc)
        return True


# تركيب بوابة الأوامر العامة على شجرة الأوامر (override لمستوى النسخة)
bot.tree.interaction_check = general_commands_gate


# ---------------------------------------------------------------------------
# معالج أخطاء عالمي — الضمانة ضد "The application did not respond"
# أي أمر سلاش يفشل لأي سبب يرد برسالة واضحة للعضو + ينسجل كاملاً في xg_errors.log
# ---------------------------------------------------------------------------
async def _xg_tree_on_error(interaction: discord.Interaction, error: Exception):
    cmd_name = getattr(getattr(interaction, "command", None), "qualified_name", "?")
    log_runtime_error(
        f"Slash command error: /{cmd_name} "
        f"(guild={getattr(interaction, 'guild_id', None)}, "
        f"user={getattr(getattr(interaction, 'user', None), 'id', None)})", error)
    if isinstance(error, app_commands.CommandNotFound):
        msg = ("⚠️ هذا الأمر مو موجود بهذه النسخة من البوت (أوامر قديمة محفوظة).\n"
               "أعد تشغيل البوت مرة وحدة حتى تنتهي المزامنة ثم جرّب من جديد.")
    else:
        msg = ("⚠️ صار خطأ غير متوقع أثناء تنفيذ الأمر — جرّب مرة ثانية.\n"
               "لو تكرر: أعد تشغيل البوت وأرسل محتوى ملف xg_errors.log للمطوّر.")
    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception:
        pass


bot.tree.on_error = _xg_tree_on_error


# طبقة أمان إضافية: نستبدل مشغّل الأوامر الداخلي للشجرة بنسخة تحمي كل الاستثناءات.
# النسخة الأصلية من discord.py تلتقط أخطاء AppCommandError فقط — أي خطأ آخر يفشل
# بصمت وتظهر للعضو رسالة "The application did not respond" بدون أي سبب ظاهر.
# هنا نلتقط كل شيء: نسجل السبب في xg_errors.log ونرد على العضو برسالة واضحة.
_tree = bot.tree
_original_tree_call = _tree._call
_original_tree_dispatch_error = _tree._dispatch_error


def _safe_from_interaction(interaction: discord.Interaction):
    async def _invoker():
        try:
            await _original_tree_call(interaction)
        except discord.app_commands.AppCommandError as e:
            try:
                await _original_tree_dispatch_error(interaction, e)
            except Exception as exc:
                log_runtime_error("tree error dispatch crashed", exc)
                await _xg_tree_on_error(interaction, e)
        except Exception as e:
            log_runtime_error("Unhandled command crash (كان يفشل بصمت)", e)
            await _xg_tree_on_error(interaction, e)

    bot.loop.create_task(_invoker(), name="CommandTree-invoker")


_tree._from_interaction = _safe_from_interaction


@bot.event
async def on_command_error(ctx, error):
    """معالج أخطاء أوامر البادئة (!) والأوامر الهجينة عند تنفيذها كأوامر بادئة."""
    if isinstance(error, commands.CommandNotFound):
        return
    cmd_name = getattr(getattr(ctx, "command", None), "qualified_name", "?")
    log_runtime_error(
        f"Command error: {cmd_name} "
        f"(guild={getattr(getattr(ctx, 'guild', None), 'id', None)}, "
        f"user={getattr(getattr(ctx, 'author', None), 'id', None)})", error)
    if isinstance(error, commands.MissingPermissions):
        msg = "⛔ تحتاج هذي الصلاحيات لتنفيذ الأمر: " + ", ".join(error.missing_permissions)
    elif isinstance(error, commands.BotMissingPermissions):
        msg = "⛔ أنا محتاج هذي الصلاحيات: " + ", ".join(error.missing_permissions)
    elif isinstance(error, (commands.CheckFailure, commands.NotOwner)):
        return
    elif isinstance(error, (commands.HybridCommandError, commands.CommandInvokeError)):
        orig = getattr(error, "original", error)
        # الغلافات متداخلة: HybridCommandError -> CommandInvokeError -> الخطأ الأصلي
        for _ in range(3):
            if isinstance(orig, RuntimeError) or not hasattr(orig, "original"):
                break
            orig = getattr(orig, "original", orig)
        if isinstance(orig, RuntimeError) and "davey" in str(orig).lower():
            msg = ("🔊 مكتبة الصوت **davey** مو مثبتة عالجهاز — هي سبب الخطأ "
                   "`davey library needed in order to use voice`.\n"
                   "الحل: شغّل `START_24_7.bat` مرة ثانية ويثبّتها تلقائياً، أو من الكونسول:\n"
                   "`py -m pip install -r requirements.txt`\n"
                   "بعدها `STOP_24_7.bat` ثم شغّل البوت من جديد وبتشتغل الأغاني والقرآن عادي.")
        else:
            msg = "⚠️ صار خطأ غير متوقع أثناء تنفيذ الأمر — تم تسجيله في xg_errors.log."
    else:
        msg = "⚠️ صار خطأ غير متوقع أثناء تنفيذ الأمر — تم تسجيله في xg_errors.log."
    try:
        await ctx.send(msg, ephemeral=True)
    except TypeError:
        try:
            await ctx.send(msg)
        except Exception:
            pass
    except Exception:
        pass


async def run_on_bot_loop(coro):
    # The Discord loop is captured while the bot is running; the web server uses another loop.
    if BOT_LOOP is None or not BOT_LOOP.is_running():
        raise RuntimeError("Discord bot is not connected yet. Wait for the bot to come online.")
    future = asyncio.run_coroutine_threadsafe(coro, BOT_LOOP)
    return await asyncio.wrap_future(future)


@bot.event
async def on_ready():
    global BOT_LOOP
    BOT_LOOP = asyncio.get_running_loop()
    for connected_guild in bot.guilds:
        if connected_guild.id not in REGISTERED_TICKET_GUILDS:
            bot.add_view(TicketView(connected_guild.id))
            REGISTERED_TICKET_GUILDS.add(connected_guild.id)
        migrate_legacy_modules(connected_guild.id)
    # مزامنة جدول سيرفرات البوت مع الواقع — يضيف الناقص ويحذف المتبقي (بدون أحداث وهمية)
    try:
        bot_guilds_sync([{"id": g.id, "name": g.name,
                          "icon": str(g.icon) if g.icon else "",
                          "members": g.member_count or 0} for g in bot.guilds])
    except Exception as exc:
        print(f"[XG] bot guilds sync failed: {exc}")
    asyncio.ensure_future(app_owner_id())
    register_role_systems(bot)
    extras = bot.get_cog("ExtrasCog")
    if extras:
        extras.register_pending_suggestions()
    # اكتب رابط الدعوة الصحيح في ملف نصي يجده المستخدم دائماً بجانب البوت
    try:
        with open(os.path.join(ROOT, "رابط_دعوة_البوت.txt"), "w", encoding="utf-8") as invite_file:
            invite_file.write(
                "رابط دعوة البوت الصحيح (افتحه واختر السيرفر ثم Authorize):\n\n"
                + invite_url() + "\n\n"
                "ملاحظات:\n"
                "- لو أضفت البوت وظاهر بالسيرفر لكن رمادي (أوفلاين): التشغيل مو شغال — "
                "شغّل شغل البوت 24 ساعة.vbs أو START_24_7.bat\n"
                "- لو ظهر خطأ عند الدعوة: شغّل فحص البوت.bat وبيطلعلك السبب والحل\n")
    except OSError:
        pass
    print(f"Bot logged in as {bot.user} | guilds: {len(bot.guilds)} | dashboard: http://{HOST}:{PORT}")
    print("[XG] 🚀 البوت اشتغل وأونلاين هسة — XG ROB RUN v3.2 (نسخة الصوت المصلح)")
    print("Invite link saved to: رابط_دعوة_البوت.txt")


@bot.event
async def on_guild_join(guild: discord.Guild):
    """البوت فات سيرفر جديد — يظهر فوراً في الداشبورد مع وقت الدخول."""
    try:
        bot_guild_upsert(guild.id, guild.name, str(guild.icon) if guild.icon else "",
                         guild.member_count or 0)
        bot_event_add(guild.id, guild.name, "join",
                      f"دخل البوت السيرفر ({guild.member_count or '?'} عضو)",
                      guild.member_count or 0)
        log_event(guild.id, "bot_joined", f"البوت دخل السيرفر: {guild.name}")
    except Exception as exc:
        print(f"[XG] guild join tracking failed: {exc}")
    print(f"[XG] ✅ البوت دخل سيرفر جديد: {guild.name} ({guild.id}) — إجمالي السيرفرات: {len(bot.guilds)}")
    try:
        bot.add_view(TicketView(guild.id))
        REGISTERED_TICKET_GUILDS.add(guild.id)
        migrate_legacy_modules(guild.id)
    except Exception:
        pass
    # أوامر البوت (/play /quran /setup ...) تظهر فوراً بالسيرفر الجديد — بدون انتظار
    asyncio.create_task(sync_commands_to_guild(guild.id))


@bot.event
async def on_guild_remove(guild: discord.Guild):
    """البوت طلع من سيرفر — يظهر فوراً في الداشبورد مع وقت الخروج."""
    try:
        bot_guild_delete(guild.id)
        bot_event_add(guild.id, guild.name, "leave",
                      "طلع البوت من السيرفر (طرد/خروج/حذف سيرفر)")
        log_event(guild.id, "bot_left", f"البوت خرج من السيرفر: {guild.name}")
    except Exception as exc:
        print(f"[XG] guild leave tracking failed: {exc}")
    print(f"[XG] ⛔ البوت خرج من سيرفر: {guild.name} ({guild.id}) — إجمالي السيرفرات: {len(bot.guilds)}")


async def build_welcome_png(member, wc):
    """يبني صورة الترحيب الحقيقية: خلفية مرفوعة أو قالب جاهز — بنمط ProBot.
    يعيد مسار ملف PNG محلي جاهز للإرسال، أو None عند الفشل."""
    try:
        bg_path = None
        raw = str(wc.get("image_url", "")).strip()
        if raw.startswith("/static/uploads/"):
            candidate = os.path.join(ROOT, raw.lstrip("/"))
            if os.path.isfile(candidate):
                bg_path = candidate
        avatar_bytes = None
        if str(wc.get("show_avatar", "on")) == "on":
            try:
                asset = member.display_avatar.replace(size=256, format="png")
                avatar_bytes = await asset.read()
            except (discord.HTTPException, discord.NotFound, ValueError):
                avatar_bytes = None
        text = str(wc.get("img_text", "Welcome to {server}"))
        text = text.replace("{server}", member.guild.name) \
                    .replace("{user}", member.display_name) \
                    .replace("{memberCount}", str(member.guild.member_count or 0))[:60]
        png = render_welcome_image(bg_path=bg_path, template=str(wc.get("img_template", "aurora")),
                                   avatar_bytes=avatar_bytes, username=member.display_name,
                                   server_name=member.guild.name,
                                   member_count=member.guild.member_count or 0,
                                   text=text,
                                   show_avatar=str(wc.get("show_avatar", "on")) == "on",
                                   show_count=str(wc.get("show_count", "on")) == "on")
        if not png:
            return None
        path = os.path.join(ROOT, "static", "uploads", str(member.guild.id), "welcome_gen.png")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(png)
        return path
    except Exception:
        traceback.print_exc()
        return None


@bot.event
async def on_member_join(member):
    raid_cfg = get_module_settings(member.guild.id, "anti_raid")
    if str(raid_cfg.get("enabled", "off")) == "on":
        now = time.monotonic()
        queue = raid_cache[member.guild.id]
        queue.append(now)
        try:
            window = max(5, int(raid_cfg.get("window_seconds", 10)))
        except (ValueError, TypeError):
            window = 10
        try:
            limit = max(3, int(raid_cfg.get("join_limit", 10)))
        except (ValueError, TypeError):
            limit = 10
        while queue and now - queue[0] > window:
            queue.popleft()
        if len(queue) >= limit:
            logs = get_module_settings(member.guild.id, "logs")
            alert = log_channel_for(member.guild, logs, "moderation")
            if alert and len(queue) == limit:
                try:
                    await alert.send(f"🚨 **Anti-Raid:** رُصد دخول {len(queue)} أعضاء خلال {window} ثانية. "
                                    f"لم يُنفّذ حظر تلقائي؛ يرجى مراجعة الأعضاء.")
                except discord.HTTPException:
                    pass
    cfg = get_config(member.guild.id)
    wc = get_module_settings(member.guild.id, "welcome")
    if str(wc.get("enabled", "on")) == "on":
        channel = None
        if wc.get("channel_id", "").isdigit():
            channel = member.guild.get_channel(int(wc["channel_id"]))
        if channel is None:
            channel = discord.utils.get(member.guild.text_channels, name=cfg["welcome_channel"])
        send_msg = str(wc.get("send_message", "on")) == "on"
        send_img = str(wc.get("send_image", "off")) == "on"
        if channel and (send_msg or send_img):
            msg = str(wc.get("message", "أهلاً {user} في {server}! 🎮"))
            rendered = msg.replace("{user}", member.mention).replace("{server}", member.guild.name) \
                          .replace("{memberCount}", str(member.guild.member_count or 0))
            embed_color = hex_to_color(wc.get("embed_color", "#5865F2"))
            image_file = None
            if send_img:
                png_path = await build_welcome_png(member, wc)
                if png_path:
                    image_file = discord.File(png_path, filename="welcome.png")
            embed = discord.Embed(color=embed_color)
            if member.guild.icon:
                embed.set_footer(text=member.guild.name, icon_url=member.guild.icon.url)
            if send_msg and not image_file:
                try:
                    await channel.send(rendered)
                except discord.HTTPException:
                    pass
            elif image_file:
                if send_msg:
                    embed.description = rendered
                try:
                    await channel.send(content=member.mention if send_msg else None,
                                       embed=embed if send_msg else None, file=image_file)
                except discord.HTTPException:
                    pass
    ar = get_module_settings(member.guild.id, "auto_roles")
    role_ids = [x.strip() for x in str(ar.get("role_ids", "")).split(",") if x.strip().isdigit()]
    if str(ar.get("enabled", "on")) == "on":
        role = discord.utils.get(member.guild.roles, name="🆕 New Member")
        if role:
            try:
                await member.add_roles(role, reason="Automatic newcomer role")
            except discord.Forbidden:
                pass
        for rid in role_ids:
            r = member.guild.get_role(int(rid))
            if r:
                try:
                    await member.add_roles(r, reason="Dashboard auto role")
                except discord.Forbidden:
                    pass
    log_event(member.guild.id, "member_join", str(member))


@bot.event
async def on_member_remove(member):
    wc = get_module_settings(member.guild.id, "welcome")
    if str(wc.get("goodbye_enabled", "off")) == "on":
        target = None
        if str(wc.get("goodbye_channel_id", "")).isdigit():
            target = member.guild.get_channel(int(wc["goodbye_channel_id"]))
        if target:
            msg = str(wc.get("goodbye_message", "وداعاً {user}"))
            try:
                await target.send(msg.replace("{user}", str(member)).replace("{server}", member.guild.name))
            except discord.HTTPException:
                pass
    log_event(member.guild.id, "member_leave", str(member))


@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        return
    cfg = get_config(message.guild.id)
    tmp_cfg = get_module_settings(message.guild.id, "tmp_responder")
    trigger = str(tmp_cfg.get("trigger", "truckersmp.com")).strip().lower()
    if str(tmp_cfg.get("enabled", "off")) == "on" and trigger and trigger in (message.content or "").lower():
        tmp_key = (message.guild.id, message.author.id)
        now_tmp = time.monotonic()
        if now_tmp - tmp_last_response.get(tmp_key, 0) >= 30:
            response = str(tmp_cfg.get("response", "أهلاً! هذا رابط TruckersMP الرسمي."))[:1800]
            try:
                await message.reply(response, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
                tmp_last_response[tmp_key] = now_tmp
            except discord.HTTPException:
                pass
    am = get_module_settings(message.guild.id, "automod")
    spam_on = str(am.get("enabled", "on")) == "on" and str(am.get("anti_spam", "on")) == "on"
    if spam_on:
        now = time.monotonic()
        q = spam_cache[(message.guild.id, message.author.id)]
        q.append(now)
        try:
            limit = max(3, int(am.get("spam_limit", cfg["spam_limit"])))
        except (ValueError, TypeError):
            limit = cfg["spam_limit"]
        try:
            window = max(3, int(am.get("spam_window", cfg["spam_window"])))
        except (ValueError, TypeError):
            window = cfg["spam_window"]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit and not (isinstance(message.author, discord.Member)
                                    and message.author.guild_permissions.manage_messages):
            try:
                await message.delete()
                await message.channel.send(f"{message.author.mention} تم رصد رسائل متكررة. خفف الإرسال.",
                                           delete_after=5)
                log_event(message.guild.id, "anti_spam", f"Repeated messages from {message.author}")
                if str(am.get("punishment", "timeout")) != "none":
                    await automod_punish(message.guild, message.author, am, "AutoMod: سبام")
            except discord.Forbidden:
                pass
            q.clear()
    # فلاتر AutoMod الإضافية بنمط ProBot: الكلمات المحظورة، الروابط، @everyone
    if str(am.get("enabled", "on")) == "on":
        author_member = message.author if isinstance(message.author, discord.Member) else None
        staff_exempt = bool(author_member and (author_member.guild_permissions.administrator
                                               or author_member.guild_permissions.manage_messages))
        raw_content = message.content or ""
        content_low = raw_content.lower()
        violation = ""
        if not staff_exempt:
            if str(am.get("anti_words", "off")) == "on":
                words = [w.strip().lower() for w in str(am.get("blocked_words", "")).split(",") if w.strip()]
                if words and any(w in content_low for w in words):
                    violation = "كلمة محظورة"
            if not violation and str(am.get("block_links", "off")) == "on" and \
                    re.search(r"https?://|discord\.gg/|www\.", content_low):
                violation = "رابط غير مسموح"
            if not violation and str(am.get("anti_everyone", "off")) == "on" and \
                    ("@everyone" in raw_content or "@here" in raw_content):
                violation = "منشن عام غير مسموح"
        if violation:
            try:
                await message.delete()
                await message.channel.send(f"{message.author.mention} 🚫 {violation} — تم حذف رسالتك.",
                                           delete_after=6)
                log_event(message.guild.id, "automod", f"{violation} from {message.author}")
                if str(am.get("punishment", "timeout")) != "none":
                    await automod_punish(message.guild, message.author, am, f"AutoMod: {violation}")
            except discord.Forbidden:
                pass
    # Basic leveling: one XP award per configured cooldown; no message-content storage.
    lv = get_module_settings(message.guild.id, "leveling")
    if str(lv.get("enabled", "on")) == "on" and isinstance(message.author, discord.Member):
        con = db()
        row = con.execute("SELECT xp,level,last_message FROM member_xp WHERE guild_id=? AND user_id=?",
                          (str(message.guild.id), str(message.author.id))).fetchone()
        now = time.time()
        cooldown = max(5, int(lv.get("cooldown", 60) or 60))
        if not row or now - float(row["last_message"]) >= cooldown:
            amount = max(1, int(lv.get("xp_per_message", 5) or 5))
            xp = (int(row["xp"]) if row else 0) + amount
            level = int(xp ** 0.5 // 5)
            old_level = int(row["level"]) if row else 0
            con.execute("""INSERT INTO member_xp(guild_id,user_id,xp,level,last_message) VALUES(?,?,?,?,?)
              ON CONFLICT(guild_id,user_id) DO UPDATE SET xp=excluded.xp,level=excluded.level,
              last_message=excluded.last_message""",
                        (str(message.guild.id), str(message.author.id), xp, level, now))
            con.commit()
            if level > old_level:
                target = message.guild.get_channel(int(lv["announce_channel_id"])) \
                    if str(lv.get("announce_channel_id", "")).isdigit() else message.channel
                if target:
                    try:
                        await target.send(f"🎉 {message.author.mention} وصل إلى المستوى **{level}**!")
                    except discord.HTTPException:
                        pass
        con.close()
    await bot.process_commands(message)


@bot.tree.command(name="close_ticket", description="إغلاق قناة التذكرة الحالية")
@app_commands.guild_only()
async def close_ticket(interaction: discord.Interaction):
    is_ticket = bool(interaction.channel.topic and interaction.channel.topic.startswith("xg-ticket:")) \
        or interaction.channel.name.startswith("ticket-")
    if not is_ticket:
        return await interaction.response.send_message("هذا الأمر يعمل داخل قناة تذكرة فقط.", ephemeral=True)
    owner_id = (interaction.channel.topic.split(":")[1]
                if interaction.channel.topic and interaction.channel.topic.startswith("xg-ticket:") else "")
    if not (interaction.user.guild_permissions.manage_channels or owner_id == str(interaction.user.id)
            or interaction.channel.name == f"ticket-{interaction.user.id}"):
        return await interaction.response.send_message("لا تملك صلاحية إغلاق هذه التذكرة.", ephemeral=True)
    await interaction.response.send_message("سيتم إغلاق التذكرة بعد 3 ثوانٍ.")
    await asyncio.sleep(3)
    await interaction.channel.delete(reason="Ticket closed")


@bot.tree.command(name="serverinfo", description="معلومات السيرفر")
@app_commands.guild_only()
async def serverinfo(interaction: discord.Interaction):
    g = interaction.guild
    await interaction.response.send_message(
        f"**{g.name}**\nالأعضاء: {g.member_count}\nالقنوات: {len(g.channels)}\nالرتب: {len(g.roles)}", ephemeral=True)


# ---- Web dashboard (Discord OAuth2) ----
web = FastAPI()
web.mount("/static", StaticFiles(directory=os.path.join(ROOT, "static")), name="static")
web.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or secrets.token_urlsafe(48),
                   https_only=False, same_site="lax")
templates = Jinja2Templates(directory=os.path.join(ROOT, "templates"))


def nav_guilds_list(limit=30):
    """قائمة سيرفرات البوت للقائمة الجانبية — حية من bot.guilds،
    ومع احتياط من جدول التتبع وقت البوت غير متصل."""
    out = []
    try:
        if bot.is_ready():
            for g in bot.guilds[:limit]:
                out.append({"id": str(g.id), "name": g.name,
                            "icon": g.icon.replace(size=64).url if g.icon else ""})
            return out
    except Exception:
        pass
    try:
        for row in bot_guilds_all()[:limit]:
            icon_hash = row.get("icon") or ""
            out.append({"id": row["guild_id"], "name": row.get("name") or "سيرفر",
                        "icon": (f"https://cdn.discordapp.com/icons/{row['guild_id']}/{icon_hash}.png?size=64"
                                 if icon_hash else "")})
    except Exception:
        pass
    return out


templates.env.globals["nav_guilds"] = nav_guilds_list


def _wants_json(request: Request):
    """طلبات AJAX من الواجهة تفضل JSON بدل صفحة خطأ HTML."""
    return request.headers.get("x-requested-with", "").lower() == "fetch"


@web.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    """صفحة خطأ عربية بدل JSON الخام، والانتهاء الصلاحية يعيد لتسجيل الدخول."""
    if exc.status_code == 401:
        return RedirectResponse("/", status_code=303)
    detail = str(exc.detail)[:300] if exc.detail else "خطأ غير معروف"
    if _wants_json(request):
        return JSONResponse({"ok": False, "detail": detail}, status_code=exc.status_code)
    try:
        return templates.TemplateResponse(request=request, name="error.html",
            context={"request": request, "code": exc.status_code, "message": detail,
                     "status": bot_status()}, status_code=exc.status_code)
    except Exception:
        return HTMLResponse(f"<h3>خطأ {exc.status_code}</h3><p dir=\"rtl\">{detail}</p>",
                            status_code=exc.status_code)


# مالك التطبيق — يُجلب مرة كل 10 دقائق ويعمل حتى تكون المسارات متزامنة
def _owner_id_cached():
    return OWNER_ID_CACHE["id"]


async def app_owner_id():
    """يعيد معرف مالك تطبيق البوت عبر API ديسكورد (Bot Token) — يحدّث الكاش."""
    if not TOKEN:
        return ""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get("https://discord.com/api/v10/oauth2/applications/@me",
                                 headers={"Authorization": f"Bot {TOKEN}"})
        if r.status_code == 200:
            owner = str((r.json().get("owner") or {}).get("id", ""))
            if owner:
                OWNER_ID_CACHE["id"] = owner
                OWNER_ID_CACHE["at"] = time.time()
            return owner
    except Exception:
        pass
    return OWNER_ID_CACHE["id"]


def _schedule_owner_fetch():
    """يبدأ جلب المالك بالخلفية إذا كاش قديم — لا يحجب الطلب أبداً."""
    if time.time() - OWNER_ID_CACHE["at"] < 600:
        return
    OWNER_ID_CACHE["at"] = time.time()
    try:
        asyncio.ensure_future(app_owner_id())
    except RuntimeError:
        pass


async def refresh_session_guilds(request: Request):
    """تجديد قائمة سيرفرات المستخدم المحفوظة بالجلسة مباشرة من ديسكورد.
    هذه هي التي تضمن أن الداشبورد يعكس دخول/خروج البوت فوراً حتى بدون إعادة تسجيل دخول."""
    tok = request.session.get("access_token")
    if not tok:
        return
    now = time.time()
    if now - request.session.get("guilds_fetched_at", 0) < 60:
        return
    request.session["guilds_fetched_at"] = now
    headers = {"Authorization": f"Bearer {tok}"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get("https://discord.com/api/v10/users/@me/guilds", headers=headers)
            if resp.status_code == 401 and CLIENT_ID and CLIENT_SECRET:
                # التوكن انتهى — نحاول التجديد بـ refresh_token ثم نعيد المحاولة مرة واحدة
                rt = request.session.get("refresh_token", "")
                if rt:
                    rr = await client.post("https://discord.com/api/oauth2/token",
                                           data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                                                 "grant_type": "refresh_token", "refresh_token": rt},
                                           headers={"Content-Type": "application/x-www-form-urlencoded"})
                    if rr.status_code == 200:
                        data = rr.json()
                        request.session["access_token"] = data.get("access_token", "")
                        request.session["refresh_token"] = data.get("refresh_token", rt)
                        resp = await client.get("https://discord.com/api/v10/users/@me/guilds",
                                                headers={"Authorization": f"Bearer {request.session['access_token']}"})
        if resp.status_code == 200:
            request.session["guilds"] = [g for g in resp.json()
                                         if int(g.get("permissions", "0")) & 0x8]
    except Exception:
        pass  # أي فشل شبكة لا يعطل الصفحة — تبقى القائمة القديمة


@web.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    """طباعة التتبع في نافذة التشغيل + صفحة عربية ودية بدل Internal Server Error."""
    traceback.print_exc()
    if _wants_json(request):
        return JSONResponse({"ok": False, "detail": f"خطأ داخلي: {type(exc).__name__}"[:200]},
                            status_code=500)
    try:
        return templates.TemplateResponse(request=request, name="error.html",
            context={"request": request, "code": 500,
                     "message": f"{type(exc).__name__}: {exc}"[:300],
                     "status": bot_status()}, status_code=500)
    except Exception:
        return HTMLResponse("<h3>خطأ 500</h3><p dir=\"rtl\">حصل خطأ غير متوقع. راجع نافذة التشغيل للتفاصيل.</p>",
                            status_code=500)


def user_session(req):
    return req.session.get("user")


def csrf_token(req):
    token = req.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        req.session["csrf_token"] = token
    return token


def verify_csrf(req, token):
    expected = req.session.get("csrf_token", "")
    if not token or not expected or not secrets.compare_digest(token, expected):
        raise HTTPException(403, "CSRF token غير صالح. أعد تحميل الصفحة وحاول مرة أخرى.")


def require_user(req):
    u = user_session(req)
    if not u:
        raise HTTPException(401, "سجّل الدخول عبر Discord أولاً")
    return u


def verify_guild_access(request, guild_id):
    """التحقق من صلاحية إدارة سيرفر: مدير السيرفر، أو مالك تطبيق البوت نفسه.
    بهذا يستطيع مالك البوت إدارة كل السيرفرات الموجودة في البوت من الداشبورد."""
    user = request.session.get("user") or {}
    allowed = {g["id"] for g in request.session.get("guilds", [])}
    owner_id = OWNER_ID_CACHE["id"]
    is_owner = bool(owner_id) and str(user.get("id", "")) == str(owner_id)
    if str(guild_id) not in allowed and not is_owner:
        _schedule_owner_fetch()
        raise HTTPException(403, "ليس لديك صلاحية Administrator لهذا السيرفر")
    guild = bot.get_guild(int(guild_id))
    if not guild:
        raise HTTPException(404, "البوت غير موجود في هذا السيرفر أو غير متصل")
    return guild


@web.get("/ping")
async def ping_probe():
    """نبضة فحص بدون تسجيل دخول — تخدم مراقبة التشغيل 24/7 (UptimeRobot و Render health check).
    ما تنكشف بالـ require_user لأنها لازم تكون متاحة للخدمات الخارجية دايماً."""
    return JSONResponse({"ok": True, "bot": "XG ROB RUN",
                         "uptime_seconds": int(time.time() - START_TIME)})


@web.get("/", response_class=HTMLResponse)
async def home(request: Request):
    if not user_session(request):
        setup_needed = (not TOKEN) or TOKEN.startswith("PASTE_")
        return templates.TemplateResponse(request=request, name="login.html",
                                          context={"request": request, "status": bot_status(),
                                                   "setup_needed": setup_needed})
    return RedirectResponse("/dashboard", status_code=303)


@web.get("/login")
async def login(request: Request):
    if not CLIENT_ID or not CLIENT_SECRET:
        return HTMLResponse("أكمل DISCORD_CLIENT_ID و DISCORD_CLIENT_SECRET في ملف .env", status_code=400)
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    params = {"client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "response_type": "code",
              "scope": "identify guilds", "state": state}
    return RedirectResponse("https://discord.com/oauth2/authorize?" + urlencode(params))


@web.get("/callback")
async def callback(request: Request, code: str = "", state: str = ""):
    if not code or not secrets.compare_digest(state, request.session.pop("oauth_state", "")):
        return HTMLResponse("OAuth state غير صالح. ارجع وسجّل الدخول مجدداً.", status_code=400)
    async with httpx.AsyncClient(timeout=20) as client:
        token_resp = await client.post("https://discord.com/api/oauth2/token",
                                       data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                                             "grant_type": "authorization_code", "code": code,
                                             "redirect_uri": REDIRECT_URI},
                                       headers={"Content-Type": "application/x-www-form-urlencoded"})
        if token_resp.status_code != 200:
            try:
                oauth_error = token_resp.json()
            except ValueError:
                oauth_error = {}
            error_code = str(oauth_error.get("error", "unknown_error"))[:80]
            error_description = str(oauth_error.get("error_description", "لم يرسل Discord تفاصيل إضافية."))[:300]
            return HTMLResponse(
                "فشل تبادل رمز تسجيل الدخول مع Discord.<br>"
                f"رمز الخطأ: {error_code}<br>التفاصيل: {error_description}<br>"
                "تحقق من Client ID و Client Secret و Redirect URI، ثم أعد تسجيل الدخول.",
                status_code=400)
        access = token_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {access}"}
        user = (await client.get("https://discord.com/api/users/@me", headers=headers)).json()
        guilds = (await client.get("https://discord.com/api/users/@me/guilds", headers=headers)).json()
    request.session["user"] = {"id": user["id"], "username": user.get("global_name") or user["username"],
                               "avatar": user.get("avatar")}
    request.session["access_token"] = access
    request.session["refresh_token"] = token_resp.json().get("refresh_token", "")
    request.session["guilds_fetched_at"] = time.time()
    request.session["guilds"] = [g for g in guilds if int(g.get("permissions", "0")) & 0x8]
    return RedirectResponse("/dashboard", status_code=303)


@web.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@web.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    """الداشبورد الرئيسي — قايمة حية لكل سيرفرات البوت:
    أي سيرفر يدخل عليه البوت أو يطلع منه يظهر فوراً هنا مع سجل الدخول/الخروج."""
    u = require_user(request)
    # تجديد سيرفرات الجلسة من ديسكورد مباشرة (كل دقيقة كحد أقصى) + جلب مالك التطبيق
    await refresh_session_guilds(request)
    _schedule_owner_fetch()
    owner_id = OWNER_ID_CACHE["id"]
    is_owner = bool(owner_id) and str(u["id"]) == str(owner_id)
    my_guilds = {g["id"] for g in request.session.get("guilds", [])}

    # ===== سيرفرات البوت الحالية (مصدر الحقيقة: bot.guilds) =====
    bot_servers = []
    total_members = 0
    if bot.is_ready():
        for g in bot.guilds:
            members = g.member_count or 0
            total_members += members
            can_manage = is_owner or str(g.id) in my_guilds
            bot_servers.append({
                "id": str(g.id), "name": g.name,
                "icon": g.icon.replace(size=128).url if g.icon else "",
                "members": members, "can_manage": can_manage,
                "joined_at": "", "new": False, "live": True,
            })
    else:
        # البوت غير متصل — نعرض آخر حالة معروفة من جدول التتبع حتى لا تختفي السيرفرات
        for row in bot_guilds_all():
            can_manage = is_owner or row["guild_id"] in my_guilds
            icon_hash = row.get("icon") or ""
            bot_servers.append({
                "id": row["guild_id"], "name": row.get("name") or "سيرفر",
                "icon": (f"https://cdn.discordapp.com/icons/{row['guild_id']}/{icon_hash}.png?size=128"
                         if icon_hash else ""),
                "members": row.get("members") or 0, "can_manage": can_manage,
                "joined_at": row.get("joined_at") or "", "new": False, "live": False,
            })
        total_members = sum(item["members"] for item in bot_servers)
    # أوقات دخول البوت لكل سيرفر من جدول التتبع + ترتيب الأحدث دخولاً أولاً
    joined_map = {row["guild_id"]: row["joined_at"] for row in bot_guilds_all()}
    for item in bot_servers:
        if not item["joined_at"]:
            item["joined_at"] = joined_map.get(item["id"], "")
    bot_servers.sort(key=lambda x: x["joined_at"] or "", reverse=True)

    # ===== سجل حركة البوت (دخول / خروج / تغيير اسم أو صورة) =====
    raw_events = bot_events_recent(15)
    bot_events = []
    for ev in raw_events:
        stamp = str(ev.get("created", ""))
        try:
            shown = datetime.fromisoformat(stamp).strftime("%m-%d %H:%M")
        except ValueError:
            shown = stamp[5:16]
        bot_events.append({
            "action": ev.get("action", ""), "name": ev.get("name", ""),
            "detail": ev.get("detail", ""), "members": ev.get("members", 0),
            "created": shown, "guild_id": ev.get("guild_id", ""),
        })

    # ===== سيرفرات يملك المستخدم صلاحيتها لكن البوت غير موجود فيها =====
    bot_ids = {item["id"] for item in bot_servers}
    available = []
    for g in request.session.get("guilds", []):
        if g["id"] in bot_ids:
            continue
        icon_url = (f"https://cdn.discordapp.com/icons/{g['id']}/{g.get('icon')}.png?size=128"
                    if g.get("icon") else "")
        available.append({"id": g["id"], "name": g.get("name") or "سيرفر", "icon": icon_url})

    st = bot_status()
    return templates.TemplateResponse(
        request=request, name="dashboard.html",
        context={"request": request, "user": u, "bot_servers": bot_servers,
                 "bot_events": bot_events, "other_guilds": available,
                 "is_owner": is_owner, "total_members": total_members,
                 "csrf": csrf_token(request), "status": st})


# ---------------------------------------------------------------------------
# إعدادات البوت الشخصية — تغيير اسم البوت وصورته من الداشبورد مباشرة
# ---------------------------------------------------------------------------

_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._]{2,32}$")


def _parse_discord_patch_error(status_code, payload):
    """يحول رد خطأ ديسكورد إلى رسالة عربية واضحة."""
    if status_code == 429:
        retry = 0
        try:
            retry = int(payload.get("retry_after", 0))
        except (ValueError, TypeError, AttributeError):
            retry = 0
        minutes = max(1, round(retry / 60)) if retry else 60
        return f"ديسكورد يحدّد تغيير الاسم مرتين كل ساعة تقريباً — حاول مرة أخرى بعد {minutes} دقيقة."
    errors = {}
    try:
        errors = payload.get("errors", {}) or {}
    except (AttributeError, TypeError):
        errors = {}
    messages = []

    def walk(node, path=""):
        if isinstance(node, dict):
            if "_errors" in node and isinstance(node["_errors"], list):
                for e in node["_errors"]:
                    messages.append(str(e.get("message", ""))[:120])
            for k, v in node.items():
                if k != "_errors":
                    walk(v, path + "/" + str(k))
    walk(errors)
    if messages:
        return "ديسكورد رفض الطلب: " + " · ".join(messages)
    if status_code == 400:
        return "ديسكورد رفض القيمة — تأكد أن اسم المستخدم حروف إنجليزية/أرقام/نقطة/شرطة سفلية فقط."
    return f"فشل الاتصال مع ديسكورد (رمز {status_code})."


@web.get("/bot-settings", response_class=HTMLResponse)
async def bot_settings_page(request: Request):
    """صفحة تغيير اسم البوت وصورته — يصلها أي مستخدم مسجل بالداشبورد."""
    u = require_user(request)
    _schedule_owner_fetch()
    st = bot_status()
    display_name = ""
    username = ""
    avatar_url = ""
    try:
        if bot.user:
            username = bot.user.name
            display_name = getattr(bot.user, "global_name", None) or bot.user.name
            avatar_url = bot.user.display_avatar.replace(size=256).url
    except Exception:
        pass
    return templates.TemplateResponse(
        request=request, name="bot_settings.html",
        context={"request": request, "user": u, "csrf": csrf_token(request),
                 "status": st, "bot_username": username, "bot_display_name": display_name,
                 "bot_avatar": avatar_url})


@web.post("/bot-settings/profile")
async def bot_settings_profile(request: Request, csrf: str = Form("")):
    """تغيير اسم البوت — اسم العرض (أي أحرف ويظهر بالسيرفرات) واسم المستخدم (الـ @handle)."""
    require_user(request)
    verify_csrf(request, csrf)
    form = await request.form()
    new_username = str(form.get("username", "")).strip()
    new_display = str(form.get("display_name", "")).strip()
    if not new_username and not new_display:
        raise HTTPException(400, "اكتب اسماً جديداً للبوت أولاً")
    if new_username and not _USERNAME_RE.match(new_username):
        raise HTTPException(400,
                            "اسم المستخدم يقبل حروف إنجليزية وأرقام و _ و . فقط (2-32). "
                            "لو تريد اسم عربي أو بمسافات، استخدم خانة اسم العرض.")
    if new_display and len(new_display) > 32:
        raise HTTPException(400, "اسم العرض لا يتجاوز 32 حرفاً")
    if not TOKEN:
        raise HTTPException(400, "توكن البوت غير موجود في ملف .env")
    payload = {}
    if new_username:
        payload["username"] = new_username
    if new_display:
        payload["display_name"] = new_display
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.patch("https://discord.com/api/v10/users/@me",
                                  json=payload, headers={"Authorization": f"Bot {TOKEN}"})
    if resp.status_code == 200:
        changed = []
        if new_username:
            changed.append(f"اسم المستخدم → {new_username}")
        if new_display:
            changed.append(f"اسم العرض → {new_display}")
        detail = "، ".join(changed)
        bot_event_add("", "البوت", "rename", detail)
        log_event("", "bot_profile_updated", detail)
        print(f"[XG] ✅ تم تغيير اسم البوت: {detail}")
        return RedirectResponse("/bot-settings?renamed=1", status_code=303)
    try:
        payload_err = resp.json()
    except ValueError:
        payload_err = {}
    raise HTTPException(400, _parse_discord_patch_error(resp.status_code, payload_err))


@web.post("/bot-settings/avatar")
async def bot_settings_avatar(request: Request, image: UploadFile = File(...), csrf: str = Form("")):
    """تغيير صورة البوت (الأفاتار) — رفع مباشر إلى ديسكورد."""
    require_user(request)
    verify_csrf(request, csrf)
    if image.content_type not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        raise HTTPException(400, "ارفع صورة PNG أو JPG أو GIF أو WEBP فقط")
    data = await image.read(10 * 1024 * 1024 + 1)
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "حجم الصورة يجب ألا يتجاوز 10 ميغابايت (حد ديسكورد)")
    signatures = {
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/gif": data.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if not signatures.get(image.content_type, False):
        raise HTTPException(400, "محتوى الملف لا يطابق نوع الصورة")
    if not TOKEN:
        raise HTTPException(400, "توكن البوت غير موجود في ملف .env")
    import base64 as _b64
    data_uri = f"data:{image.content_type};base64," + _b64.b64encode(data).decode("ascii")
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.patch("https://discord.com/api/v10/users/@me",
                                  json={"avatar": data_uri},
                                  headers={"Authorization": f"Bot {TOKEN}"})
    if resp.status_code == 200:
        bot_event_add("", "البوت", "avatar", "تم تغيير صورة البوت")
        log_event("", "bot_avatar_updated", "تم تغيير صورة البوت من الداشبورد")
        print("[XG] ✅ تم تغيير صورة البوت")
        return RedirectResponse("/bot-settings?avatar=1", status_code=303)
    raise HTTPException(400, _parse_discord_patch_error(resp.status_code, {}))


@web.post("/bot-settings/avatar-reset")
async def bot_settings_avatar_reset(request: Request, csrf: str = Form("")):
    """إزالة صورة البوت — يعود للصورة الافتراضية."""
    require_user(request)
    verify_csrf(request, csrf)
    if not TOKEN:
        raise HTTPException(400, "توكن البوت غير موجود في ملف .env")
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.patch("https://discord.com/api/v10/users/@me",
                                  json={"avatar": None},
                                  headers={"Authorization": f"Bot {TOKEN}"})
    if resp.status_code == 200:
        bot_event_add("", "البوت", "avatar", "تم إزالة صورة البوت")
        log_event("", "bot_avatar_removed", "تم إزالة صورة البوت")
        return RedirectResponse("/bot-settings?avatar=1", status_code=303)
    raise HTTPException(400, _parse_discord_patch_error(resp.status_code, {}))


@web.get("/guild/{guild_id}", response_class=HTMLResponse)
async def guild_page(request: Request, guild_id: str):
    u = require_user(request)
    guild = verify_guild_access(request, guild_id)
    logs = db().execute("SELECT event,detail,created FROM logs WHERE guild_id=? ORDER BY id DESC LIMIT 12",
                        (guild_id,)).fetchall()
    active = enabled_modules_for(guild_id)
    online_members = sum(1 for m in guild.members if m.status is not discord.Status.offline) \
        if guild.chunked else "—"
    st = bot_status()
    status_modules = [
        ("moderator", "Moderation", "🛡️"), ("automod", "AutoMod", "🚨"),
        ("protect", "Anti-Nuke", "🔰"), ("leveling", "Levels", "📈"),
        ("welcome", "Welcome", "👋"), ("self_roles", "Self Roles", "🧩"),
        ("colors", "Colors", "🎨"), ("reaction_roles", "Reaction Roles", "⚡"),
        ("auto_roles", "Auto Roles", "🎭"), ("logs", "Logging", "📋"),
        ("status_ticket", "Tickets", "🎫"), ("suggestions", "Suggestions", "💡"),
        ("giveaways", "Giveaways", "🎉"), ("custom_commands", "Custom Cmds", "⌨️"),
        ("starboard", "Starboard", "⭐"), ("embed", "Embeds", "📝"),
    ]
    quick_toggles = []
    for key, label, icon, hint in (
            ("welcome", "رسائل الترحيب", "👋", "ترحيب بالأعضاء الجدد تلقائياً"),
            ("automod", "Auto Moderation", "🚨", "الرقابة التلقائية ومكافحة السبام"),
            ("logs", "السجلات", "📋", "تسجيل الأحداث في الرومات المحددة"),
            ("protect", "Anti-Nuke Protection", "🔰", "الحماية من التخريب والحظر الجماعي")):
        cfg = get_module_settings(guild_id, key)
        quick_toggles.append({"key": key, "label": label, "icon": icon, "hint": hint,
                              "on": str(cfg.get("enabled", "off")) == "on"})
    return templates.TemplateResponse(
        request=request, name="sections/overview.html",
        context={"request": request, "user": u, "guild": guild,
                 "members": guild.member_count or "—", "online": online_members,
                 "channels": len(guild.channels), "role_count": len(guild.roles),
                 "boosts": guild.premium_subscription_count or 0,
                 "latency": st["latency_ms"] if st["ready"] else "—",
                 "status_modules": status_modules, "active_modules": active,
                 "quick_toggles": quick_toggles, "logs": logs,
                 "csrf": csrf_token(request), "status": st})


# خريطة لون كرت النظام في صفحة الأنظمة (بنمط ProBot)
MOD_CARD_COLORS = {
    "general_commands": "mi-purple", "welcome": "mi-blue", "auto_roles": "mi-purple", "self_roles": "mi-cyan",
    "colors": "mi-pink", "reaction_roles": "mi-yellow", "leveling": "mi-green",
    "tmp_responder": "mi-orange", "logs": "mi-blue", "moderator": "mi-red",
    "automod": "mi-red", "anti_raid": "mi-orange", "protect": "mi-green",
    "status_ticket": "mi-cyan", "suggestions": "mi-yellow", "giveaways": "mi-pink",
    "custom_commands": "mi-purple", "embed": "mi-blue", "starboard": "mi-yellow",
    "vip": "mi-purple", "temperature": "mi-cyan", "setup_server": "mi-orange",
    "server_settings": "mi-blue", "quality": "mi-pink", "panel_logs": "mi-green",
    "premium": "mi-yellow", "twitch": "mi-purple", "youtube": "mi-red",
    "kick": "mi-green", "overwolf": "mi-blue",
}
# الاسم العربي القصير الذي يظهر تحت اسم النظام في الكرت
MOD_CARD_SUBS = {
    "general_commands": "مفاتيح تشغيل أوامر السلاش", "welcome": "رسائل الترحيب والوداع", "auto_roles": "رتب تلقائية للأعضاء الجدد",
    "self_roles": "رتب ذاتية الاختيار", "colors": "رتب الألوان",
    "reaction_roles": "رتب بالتفاعلات", "leveling": "نظام المستويات",
    "tmp_responder": "الرد التلقائي", "logs": "16 نوع سجل",
    "moderator": "الإشراف والتحذيرات", "automod": "الرقابة التلقائية",
    "anti_raid": "حماية من الرائد", "protect": "حماية Anti-Nuke",
    "status_ticket": "نظام التذاكر", "suggestions": "الاقتراحات",
    "giveaways": "المسابقات", "custom_commands": "أوامر مخصصة",
    "embed": "بانى الرسائل", "starboard": "أرشيف النجوم", "vip": "حماية رتب VIP",
    "temperature": "قناة درجة الحرارة", "setup_server": "بناء السيرفر",
    "server_settings": "إعدادات عامة", "quality": "اللون الافتراضي",
    "panel_logs": "سجل اللوحة", "premium": "ميزات Premium",
    "twitch": "تنبيهات البث", "youtube": "تنبيهات الفيديو",
    "kick": "تنبيهات Kick", "overwolf": "تكامل Overwolf",
}


def module_toggle_key(module_key):
    """مفتاح التشغيل المخزن لكل نظام: tickets_enabled للتذاكر، enabled لغيرها، وNone للأنظمة بدون مفتاح."""
    module = MODULE_BY_KEY.get(module_key)
    if not module:
        return None
    if module_key == "status_ticket":
        return "tickets_enabled"
    return "enabled" if any(f[0] == "enabled" for f in module[5]) else None


@web.get("/guild/{guild_id}/modules", response_class=HTMLResponse)
async def modules_page(request: Request, guild_id: str):
    """صفحة الأنظمة بنمط ProBot: كروت مع مفاتيح تشغيل حقيقية لكل نظام."""
    u = require_user(request)
    guild = verify_guild_access(request, guild_id)
    saved = request.query_params.get("saved") == "1"
    groups_cards = []
    for group_name, keys in MODULE_GROUP_KEYS:
        cards = []
        for key in keys:
            module = MODULE_BY_KEY.get(key)
            if not module:
                continue
            toggle_key = module_toggle_key(key)
            settings = get_module_settings(guild_id, key)
            on = bool(toggle_key) and str(settings.get(toggle_key, "off")) == "on"
            sub = MOD_CARD_SUBS.get(key, "نظام")
            cards.append({
                "key": key, "name": module[1], "icon": module[2],
                "desc": module[4], "external": module[3] == "external",
                "mi": MOD_CARD_COLORS.get(key, "mi-blue"), "sub": sub,
                "search": f"{module[1]} {sub} {module[4]}",
                "on": on, "toggle": bool(toggle_key),
                "page": SECTION_REDIRECTS.get(key, key),
            })
        if cards:
            groups_cards.append((group_name, cards))
    return templates.TemplateResponse(
        request=request, name="sections/modules.html",
        context={"request": request, "user": u, "guild": guild,
                 "groups_cards": groups_cards, "csrf": csrf_token(request),
                 "status": bot_status(), "saved": saved,
                 "active_modules": enabled_modules_for(guild_id)})


# صفحات مدمجة بنمط ProBot: صفحة واحدة تجمع عدة أنظمة
MERGED_PAGES = {
    "protection": {"template": "sections/protection.html", "members": ["protect", "anti_raid", "vip"]},
    "server_management": {"template": "sections/server_management.html",
                          "members": ["server_settings", "quality", "panel_logs", "setup_server"]},
    "integrations": {"template": "sections/integrations.html",
                     "members": ["premium", "twitch", "youtube", "kick", "overwolf"]},
}
# خطة الحفظ المدمج: (مفتاح النظام الفرعي، بادئة الحقول في النموذج) — البادئة تمنع تعارض الأسماء
MERGED_SAVE = {
    "protection": [("protect", ""), ("anti_raid", "raid_"), ("vip", "vip_")],
    "server_management": [("server_settings", ""), ("quality", "quality_"),
                          ("panel_logs", "panel_logs_"), ("setup_server", "setup_")],
    "integrations": [("premium", "premium_"), ("twitch", "twitch_"), ("youtube", "youtube_"),
                     ("kick", "kick_"), ("overwolf", "overwolf_")],
}
# أسماء قوالب الأقسام المخصصة لكل نظام
SECTION_TEMPLATES = {
    "welcome": "sections/welcome.html", "moderator": "sections/moderation.html",
    "automod": "sections/automod.html", "leveling": "sections/leveling.html",
    "tmp_responder": "sections/auto_reply.html", "custom_commands": "sections/custom_commands.html",
    "embed": "sections/embeds.html", "status_ticket": "sections/tickets.html",
    "suggestions": "sections/suggestions.html", "giveaways": "sections/giveaways.html",
    "starboard": "sections/starboard.html", "auto_roles": "sections/auto_roles.html",
    "self_roles": "sections/self_roles.html", "reaction_roles": "sections/reaction_roles.html",
    "colors": "sections/colors.html", "logs": "sections/logs.html",
    "general_commands": "sections/general_commands.html",
}
SECTION_REDIRECTS = {
    "protect": "protection", "anti_raid": "protection", "vip": "protection",
    "server_settings": "server_management", "quality": "server_management",
    "panel_logs": "server_management", "setup_server": "server_management",
    "premium": "integrations", "twitch": "integrations", "youtube": "integrations",
    "kick": "integrations", "overwolf": "integrations",
}


def xg_data_json(guild):
    return json.dumps({
        "roles": [{"id": str(r.id), "name": r.name} for r in guild.roles if not r.is_default()],
        "channels": [{"id": str(c.id), "name": c.name} for c in guild.text_channels],
        "categories": [{"id": str(c.id), "name": c.name} for c in guild.categories],
    }, ensure_ascii=False)


@web.get("/guild/{guild_id}/module/{module_key}", response_class=HTMLResponse)
async def module_page(request: Request, guild_id: str, module_key: str):
    u = require_user(request)
    guild = verify_guild_access(request, guild_id)
    saved = request.query_params.get("saved") == "1"
    ctx = {"request": request, "user": u, "guild": guild, "channels": None,
           "categories": None, "roles": None, "csrf": csrf_token(request),
           "status": bot_status(), "saved": saved,
           "active_modules": enabled_modules_for(guild_id)}
    guild_data = xg_data_json(guild)

    # صفحات مدمجة: حماية / إدارة السيرفر / التكاملات
    if module_key in MERGED_PAGES:
        page = MERGED_PAGES[module_key]
        ctx["channels"] = [{"id": str(c.id), "name": c.name} for c in guild.text_channels]
        ctx["categories"] = [{"id": str(c.id), "name": c.name} for c in guild.categories]
        ctx["roles"] = [{"id": str(r.id), "name": r.name} for r in guild.roles if not r.is_default()]
        merged = {"protect": "settings", "anti_raid": "anti_raid_settings",
                  "vip": "vip_settings", "server_settings": "settings",
                  "quality": "quality_settings", "panel_logs": "panel_logs_settings",
                  "setup_server": "setup_settings", "premium": "premium_settings",
                  "twitch": "twitch_settings", "youtube": "youtube_settings",
                  "kick": "kick_settings", "overwolf": "overwolf_settings"}
        extras = {}
        for member_key in page["members"]:
            ctx[merged[member_key]] = get_module_settings(guild_id, member_key)
            extras.update(xg_web.build_module_extras(bot, guild, member_key))
        if module_key == "server_management":
            ctx["backups"] = extras.get("backups", [])
            ctx["managed"] = extras.get("managed", {"category": 0, "channel": 0})
            ctx["templates"] = extras.get("templates", {})
            ctx["wipe_counts"] = extras.get(
                "wipe_counts", {"voice": 0, "text": 0, "cats_empty": 0, "roles": 0,
                                "can_channels": False, "can_roles": False})
        if module_key == "protection":
            ctx["protect_logs"] = extras.get("protect_logs", [])
        ctx["xg_json"] = json.dumps({"roles": [], "channels": [], "categories": []})
        return templates.TemplateResponse(request=request, name=page["template"], context=ctx)

    module = MODULE_BY_KEY.get(module_key)
    if not module:
        raise HTTPException(404, "النظام غير معروف")
    if module_key in SECTION_REDIRECTS:
        return RedirectResponse(f"/guild/{guild_id}/module/{SECTION_REDIRECTS[module_key]}"
                                + ("?saved=1" if saved else ""), status_code=303)
    ctx["settings"] = get_module_settings(guild_id, module_key)
    ctx["channels"] = [{"id": str(c.id), "name": c.name} for c in guild.text_channels]
    ctx["categories"] = [{"id": str(c.id), "name": c.name} for c in guild.categories]
    ctx["roles"] = [{"id": str(r.id), "name": r.name} for r in guild.roles if not r.is_default()]
    ctx["module"] = module
    ctx["xg_json"] = guild_data
    extras = xg_web.build_module_extras(bot, guild, module_key)
    ctx.update(extras)
    ctx["extras"] = extras
    template = SECTION_TEMPLATES.get(module_key, "sections/_generic.html")
    return templates.TemplateResponse(request=request, name=template, context=ctx)


@web.post("/guild/{guild_id}/settings")
async def settings(request: Request, guild_id: str, welcome_enabled: str = Form("off"),
                   welcome_channel: str = Form("👋・welcome"), anti_spam: str = Form("off"),
                   csrf: str = Form("")):
    require_user(request)
    verify_csrf(request, csrf)
    allowed = {g["id"] for g in request.session.get("guilds", [])}
    if guild_id not in allowed:
        raise HTTPException(403, "Forbidden")
    g = bot.get_guild(int(guild_id))
    if not g:
        raise HTTPException(404, "Bot not in guild")
    if welcome_channel not in [c.name for c in g.text_channels]:
        raise HTTPException(400, "قناة الترحيب غير موجودة")
    save_config(guild_id, welcome_enabled == "on", welcome_channel, anti_spam == "on")
    log_event(guild_id, "settings_updated", "Dashboard settings updated")
    return RedirectResponse(f"/guild/{guild_id}", status_code=303)


@web.post("/guild/{guild_id}/create-game-roles")
async def create_game_roles(request: Request, guild_id: str, csrf: str = Form("")):
    require_user(request)
    verify_csrf(request, csrf)
    allowed = {g["id"] for g in request.session.get("guilds", [])}
    if guild_id not in allowed:
        raise HTTPException(403, "Forbidden")
    g = bot.get_guild(int(guild_id))
    if not g:
        raise HTTPException(404, "Bot not in guild")

    async def ensure_roles():
        for game, name in GAME_ROLE_NAMES.items():
            if not discord.utils.get(g.roles, name=name):
                await g.create_role(name=name, colour=discord.Colour(0x5865F2), reason="Dashboard game roles")
    await run_on_bot_loop(ensure_roles())
    log_event(guild_id, "roles_created", "Game roles ensured from dashboard")
    return RedirectResponse(f"/guild/{guild_id}", status_code=303)


@web.post("/guild/{guild_id}/module/general_commands/command")
async def general_command_toggle(request: Request, guild_id: str):
    """مفتاح تشغيل فوري لأمر واحد (AJAX) — بنمط ProBot: حفظ حقيقي فوري."""
    require_user(request)
    verify_csrf(request, request.headers.get("x-csrf-token", ""))
    verify_guild_access(request, guild_id)
    body = await request.form()
    cmd_key = str(body.get("key", ""))
    on = str(body.get("state", "")).lower() in ("on", "true", "1")
    if cmd_key not in {k for k, _, _ in GENERAL_COMMANDS}:
        raise HTTPException(400, "أمر غير معروف")
    settings = get_module_settings(guild_id, "general_commands")
    items = []
    seen = set()
    for item in parse_json_list(settings.get("commands_json", "[]"), max_items=100):
        if isinstance(item, dict) and item.get("key"):
            seen.add(str(item["key"]))
            items.append(item)
    for k, lbl, d in GENERAL_COMMANDS:
        if k not in seen:
            items.append({"key": k, "label": lbl, "desc": d, "on": "1"})
    for item in items:
        if str(item.get("key")) == cmd_key:
            item["on"] = "1" if on else "0"
    settings["commands_json"] = json.dumps(items, ensure_ascii=False)
    save_module_settings(guild_id, "general_commands", settings)
    log_event(guild_id, "general_command_toggled", f"/{cmd_key} -> {'ON' if on else 'OFF'}")
    return JSONResponse({"ok": True, "key": cmd_key, "on": on})


@web.get("/guild/{guild_id}/welcome-preview", response_class=HTMLResponse)
async def welcome_preview(request: Request, guild_id: str):
    """معاينة حية لصورة الترحيب (PNG) — نفس محرك الصور المستخدم عند دخول الأعضاء."""
    import io as _io
    require_user(request)
    guild = verify_guild_access(request, guild_id)
    wc = get_module_settings(guild_id, "welcome")
    text = str(request.query_params.get("text", wc.get("img_text", "Welcome to {server}")))
    template = str(request.query_params.get("template", wc.get("img_template", "aurora")))
    if template not in ("aurora", "sunset", "emerald", "midnight"):
        template = "aurora"
    text = text.replace("{server}", guild.name).replace("{user}", "New Member") \
                .replace("{memberCount}", str(guild.member_count or 0))[:60]
    avatar_bytes = None
    try:
        if guild.icon:
            avatar_bytes = await guild.icon.replace(size=256, format="png").read()
    except (discord.HTTPException, discord.NotFound, ValueError):
        avatar_bytes = None
    png = render_welcome_image(bg_path=None, template=template, avatar_bytes=avatar_bytes,
                               username="New Member", server_name=guild.name,
                               member_count=guild.member_count or 0, text=text,
                               show_avatar=str(wc.get("show_avatar", "on")) == "on",
                               show_count=str(wc.get("show_count", "on")) == "on")
    if not png:
        # Pillow غير مثبت أو فشل التوليد — نعرض صورة توضيحية بدل صورة مكسورة
        note = ("Pillow غير مثبت — صور الترحيب متعطلة مؤقتاً\\n"
                "شغّل: py -m pip install Pillow ثم أعد تشغيل البوت")
        svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='1000' height='400'>"
               "<rect width='100%' height='100%' fill='#1e2030'/>"
               "<text x='50%' y='45%' fill='#d0d3e0' font-size='30' text-anchor='middle' "
               "font-family='sans-serif'>" + note.split("\\n")[0] + "</text>"
               "<text x='50%' y='60%' fill='#8a90a5' font-size='22' text-anchor='middle' "
               "font-family='sans-serif'>" + note.split("\\n")[1] + "</text></svg>")
        return Response(content=svg, media_type="image/svg+xml",
                        headers={"Cache-Control": "no-store"})
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "no-store"})


@web.post("/guild/{guild_id}/welcome-image")
async def upload_welcome_image(request: Request, guild_id: str, image: UploadFile = File(...),
                               csrf: str = Form("")):
    require_user(request)
    verify_csrf(request, csrf)
    guild = verify_guild_access(request, guild_id)
    if image.content_type not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        raise HTTPException(400, "ارفع صورة PNG أو JPG أو GIF أو WEBP فقط")
    data = await image.read(5 * 1024 * 1024 + 1)
    if not data or len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "حجم الصورة يجب ألا يتجاوز 5 ميغابايت")
    signatures = {
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/gif": data.startswith((b"GIF87a", b"GIF89a")),
        "image/webp": len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }
    if not signatures.get(image.content_type, False):
        raise HTTPException(400, "محتوى الملف لا يطابق نوع الصورة")
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}[image.content_type]
    upload_dir = os.path.join(ROOT, "static", "uploads", str(guild.id))
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"welcome.{ext}"
    for old_ext in ("png", "jpg", "gif", "webp"):
        old_path = os.path.join(upload_dir, f"welcome.{old_ext}")
        if os.path.exists(old_path):
            os.remove(old_path)
    with open(os.path.join(upload_dir, filename), "wb") as f:
        f.write(data)
    cfg = get_module_settings(guild_id, "welcome")
    cfg["image_url"] = f"/static/uploads/{guild.id}/{filename}"
    save_module_settings(guild_id, "welcome", cfg)
    log_event(guild_id, "welcome_image_uploaded", f"Welcome image updated ({ext})")
    return RedirectResponse(f"/guild/{guild_id}/module/welcome?saved=1", status_code=303)


@web.post("/guild/{guild_id}/welcome-image-clear")
async def clear_welcome_image(request: Request, guild_id: str, csrf: str = Form("")):
    """إزالة الخلفية المرفوعة — يعود محرك القوالب الجاهزة."""
    require_user(request)
    verify_csrf(request, csrf)
    guild = verify_guild_access(request, guild_id)
    upload_dir = os.path.join(ROOT, "static", "uploads", str(guild.id))
    for old_ext in ("png", "jpg", "gif", "webp"):
        old_path = os.path.join(upload_dir, f"welcome.{old_ext}")
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass
    cfg = get_module_settings(guild_id, "welcome")
    cfg["image_url"] = ""
    save_module_settings(guild_id, "welcome", cfg)
    log_event(guild_id, "welcome_image_removed", "Custom welcome background removed")
    return RedirectResponse(f"/guild/{guild_id}/module/welcome?saved=1", status_code=303)


@web.post("/guild/{guild_id}/publish-ticket-panel")
async def publish_ticket_panel(request: Request, guild_id: str, csrf: str = Form("")):
    require_user(request)
    verify_csrf(request, csrf)
    guild = verify_guild_access(request, guild_id)
    cfg = get_module_settings(guild_id, "status_ticket")
    if str(cfg.get("tickets_enabled", "on")) != "on":
        raise HTTPException(400, "فعّل نظام التذاكر أولاً ثم انشر اللوحة")
    channel_id = str(cfg.get("ticket_panel_channel_id", ""))
    channel = guild.get_channel(int(channel_id)) if channel_id.isdigit() else None
    if not isinstance(channel, discord.TextChannel):
        raise HTTPException(400, "اختر قناة لوحة التذاكر واحفظ الإعدادات أولاً")

    async def publish():
        await channel.send("**مركز التذاكر | XG ROB RUN**\nاختر نوع الطلب من القائمة لفتح تذكرة خاصة:",
                           view=TicketView(guild.id))
    await run_on_bot_loop(publish())
    log_event(guild_id, "ticket_panel_published", f"Ticket panel published in #{channel.name}")
    return RedirectResponse(f"/guild/{guild_id}/module/status_ticket?saved=1&panel=1", status_code=303)


def _convert_field_value(kind, raw, submitted, default, guild, valid_channels, valid_categories, valid_roles):
    """يحوّل قيمة حقل وارد من النموذج إلى قيمة آمنة محفوظة — مشتركة بين الحفظ العادي والمدمج."""
    if kind == "toggle":
        return "on" if str(raw).lower() in ("on", "true", "1", "yes") else "off"
    if kind == "number":
        try:
            return str(max(0, int(raw)))
        except (ValueError, TypeError):
            return str(default)
    if kind == "channel":
        return str(raw) if str(raw) in valid_channels else ""
    if kind == "category":
        return str(raw) if str(raw) in valid_categories else ""
    if kind == "roles":
        return ",".join(rid for rid in submitted if rid in valid_roles) if submitted else ""
    if kind == "color":
        return str(raw).strip() if re.fullmatch(r"#[0-9a-fA-F]{6}", str(raw).strip()) else str(default)
    if kind == "mode":
        return "select" if str(raw) == "select" else "buttons"
    if kind == "punishment":
        return str(raw) if str(raw) in ("timeout", "kick", "ban", "none") else str(default)
    if kind == "template":
        return str(raw) if str(raw) in ("aurora", "sunset", "emerald", "midnight") else str(default)
    if kind == "commands_list":
        try:
            parsed = json.loads(str(raw))
            if not isinstance(parsed, list):
                raise ValueError("قائمة غير صحيحة")
            valid_keys = {k for k, _, _ in GENERAL_COMMANDS}
            cleaned, seen = [], set()
            for item in parsed:
                if not isinstance(item, dict):
                    continue
                cmd_key = str(item.get("key", ""))
                if cmd_key not in valid_keys or cmd_key in seen:
                    continue
                seen.add(cmd_key)
                meta = next((x for x in GENERAL_COMMANDS if x[0] == cmd_key), None)
                cleaned.append({"key": cmd_key,
                                "label": str(item.get("label", meta[1] if meta else cmd_key))[:100],
                                "desc": str(item.get("desc", meta[2] if meta else ""))[:200],
                                "on": "1" if str(item.get("on", "1")) == "1" else "0"})
            for cmd_key, lbl, d in GENERAL_COMMANDS:
                if cmd_key not in seen:
                    cleaned.append({"key": cmd_key, "label": lbl, "desc": d, "on": "1"})
            return json.dumps(cleaned, ensure_ascii=False)
        except (ValueError, TypeError, json.JSONDecodeError):
            return json.dumps([{"key": k, "label": lbl, "desc": d, "on": "1"}
                               for k, lbl, d in GENERAL_COMMANDS], ensure_ascii=False)
    if kind == "language":
        return "en" if str(raw) == "en" else "ar"
    if kind == "timezone":
        return str(raw) if str(raw) in ("Europe/Stockholm", "Europe/London", "UTC",
                                         "Europe/Berlin", "Asia/Riyadh", "Asia/Dubai",
                                         "Africa/Cairo", "Asia/Baghdad") else str(default)
    if kind == "ticket_types":
        try:
            parsed = json.loads(str(raw))
            if not isinstance(parsed, list) or len(parsed) > 25:
                raise ValueError("يجب إدخال قائمة من 1 إلى 25 نوع تذكرة")
            cleaned = []
            seen = set()
            for item in parsed:
                if not isinstance(item, dict):
                    raise ValueError("كل نوع تذكرة يجب أن يكون كائناً")
                ticket_key = re.sub(r"[^a-zA-Z0-9_-]", "", str(item.get("key", "")))[:32]
                lbl = str(item.get("label", "تذكرة"))[:100].strip()
                if not ticket_key or not lbl or ticket_key in seen:
                    raise ValueError("تأكد من وجود مفتاح واسم فريد لكل نوع تذكرة")
                seen.add(ticket_key)
                category_id = str(item.get("category_id", ""))
                if category_id not in valid_categories:
                    category_id = ""

                def clean_role_ids(raw_ids):
                    if not isinstance(raw_ids, list):
                        return []
                    return [str(rid) for rid in raw_ids if str(rid) in valid_roles][:20]
                cleaned.append({"key": ticket_key, "label": lbl,
                                "emoji": str(item.get("emoji", "🎫"))[:32],
                                "category_id": category_id,
                                "staff_role_ids": clean_role_ids(item.get("staff_role_ids", [])),
                                "notify_role_ids": clean_role_ids(item.get("notify_role_ids", [])),
                                "message": str(item.get("message", "أهلاً بك! اشرح طلبك هنا."))[:1500]})
            return json.dumps(cleaned, ensure_ascii=False)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise HTTPException(400, f"إعدادات أنواع التذاكر غير صحيحة: {str(exc)[:180]}")
    if kind == "self_roles":
        return xg_web.validate_complex_field(guild, "self_roles_json", raw)
    if kind == "colors_list":
        return xg_web.validate_complex_field(guild, "colors_json", raw)
    if kind == "reaction_roles":
        return xg_web.validate_complex_field(guild, "reaction_roles_json", raw)
    if kind == "custom_commands":
        return xg_web.validate_complex_field(guild, "custom_commands_json", raw)
    return str(raw)[:4000]


@web.post("/guild/{guild_id}/module/{module_key}")
async def save_module(request: Request, guild_id: str, module_key: str, csrf: str = Form("")):
    require_user(request)
    verify_csrf(request, csrf)
    verify_guild_access(request, guild_id)
    guild = verify_guild_access(request, guild_id)
    form = await request.form()
    full_save = "full_save" in form
    valid_channels = {str(c.id) for c in guild.text_channels}
    valid_categories = {str(c.id) for c in guild.categories}
    valid_roles = {str(r.id) for r in guild.roles if not r.is_default()}

    # صفحات مدمجة: حفظ عدة أنظمة من نموذج واحد (بادئات الحقول عند التكرار)
    if module_key in MERGED_SAVE:
        for mod_key, prefix in MERGED_SAVE[module_key]:
            sub = MODULE_BY_KEY.get(mod_key)
            if not sub:
                continue
            values = dict(get_module_settings(guild_id, mod_key))
            for key, label, kind, default in sub[5]:
                form_key = (prefix + key) if prefix else key
                submitted = form.getlist(form_key)
                if not submitted:
                    if full_save:
                        raw, sub_list = default, []
                    else:
                        continue
                else:
                    raw, sub_list = submitted[-1], submitted
                values[key] = _convert_field_value(kind, raw, sub_list, default, guild,
                                                   valid_channels, valid_categories, valid_roles)
            save_module_settings(guild_id, mod_key, values)
        log_event(guild_id, "module_settings_updated", f"{module_key} merged settings updated")
        return RedirectResponse(f"/guild/{guild_id}/module/{module_key}?saved=1", status_code=303)

    module = MODULE_BY_KEY.get(module_key)
    if not module:
        raise HTTPException(404, "النظام غير معروف")
    # حفظ جزئي آمن: الحقول المرسلة فقط تتغير، والبقية تبقى كما هي —
    # أما النموذج الكامل (فيه full_save) فيعيد كل الحقول للقيم الافتراضية عند غيابها.
    values = dict(get_module_settings(guild_id, module_key))
    for key, label, kind, default in module[5]:
        submitted = form.getlist(key)
        if not submitted:
            if full_save:
                raw, submitted_list = default, []
            else:
                continue
        else:
            raw, submitted_list = submitted[-1], submitted
        values[key] = _convert_field_value(kind, raw, submitted_list, default, guild,
                                           valid_channels, valid_categories, valid_roles)
    save_module_settings(guild_id, module_key, values)
    log_event(guild_id, "module_settings_updated", f"{module[1]} settings updated")
    return RedirectResponse(f"/guild/{guild_id}/module/{module_key}?saved=1", status_code=303)


@web.post("/guild/{guild_id}/module/{module_key}/toggle")
async def module_toggle(request: Request, guild_id: str, module_key: str):
    """مفتاح تشغيل/إيقاف فوري من صفحة الأنظمة (AJAX) — حفظ حقيقي في قاعدة البيانات."""
    require_user(request)
    verify_csrf(request, request.headers.get("x-csrf-token", ""))
    guild = verify_guild_access(request, guild_id)
    module = MODULE_BY_KEY.get(module_key)
    if not module:
        raise HTTPException(404, "النظام غير معروف")
    toggle_key = module_toggle_key(module_key)
    if not toggle_key:
        raise HTTPException(400, "هذا النظام بدون مفتاح تشغيل — عدّل إعداداته من صفحته")
    body = await request.form()
    on = str(body.get("state", "")).lower() in ("on", "true", "1")
    settings = get_module_settings(guild_id, module_key)
    settings[toggle_key] = "on" if on else "off"
    save_module_settings(guild_id, module_key, settings)
    log_event(guild_id, "module_toggled",
              f"{module[1]} -> {'ON' if on else 'OFF'} (فوري من صفحة الأنظمة)")
    return JSONResponse({"ok": True, "key": module_key, "enabled": on,
                         "toggle_key": toggle_key})


# مسارات الأنظمة الجديدة: نشر اللوحات، الإحصائيات، إنهاء المسابقات
web.include_router(xg_web.make_router(bot=bot, templates=templates, require_user=require_user,
                                      verify_csrf=verify_csrf, csrf_token=csrf_token,
                                      run_on_bot_loop=run_on_bot_loop,
                                      bot_status=bot_status,
                                      owner_getter=_owner_id_cached))


def run_web():
    uvicorn.run(web, host=HOST, port=PORT, log_level="info")


def _fatal(title: str, text: str, code: int = 88):
    """خطأ تشغيل قاتل بحل واضح:
    - يكتب ملف STARTUP_ERROR.txt بجانب البوت (مقروء حتى لو الكونسول مخفي)
    - يعرض نافذة رسالة على ويندوز (تظهر حتى مع التشغيل المخفي بالـ VBS)
    - يوقف البرنامج بالكود 88 حتى يتوقف التشغيل الدائم عن إعادة المحاولة بلا نهاية."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(os.path.join(ROOT, "STARTUP_ERROR.txt"), "a", encoding="utf-8") as err_file:
            err_file.write(f"\n[{stamp}] {title}\n{text}\n" + "=" * 60 + "\n")
    except OSError:
        pass
    print("=" * 60)
    print(f"XG ROB RUN — {title}")
    print(text)
    print("=" * 60)
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, "XG ROB RUN — " + title, 0x10)
    except Exception:
        pass
    raise SystemExit(code)


# ---------------------------------------------------------------------------
# قفل النسخة الواحدة (Single Instance Lock)
# تشغيل نسختين من البوت بنفس التوكن في نفس الوقت يخلي ديسكورد يضيّع الاتصال
# والأحداث، فتطلع رسالة "The application did not respond" لكل الأوامر.
# هذا القفل يحجز منفذ محلي مخصص (8079) — العملية الثانية توقف فوراً برسالة واضحة.
# ---------------------------------------------------------------------------
LOCK_PORT = int(os.getenv("XG_INSTANCE_LOCK_PORT", "8079"))
_INSTANCE_LOCK_SOCKET = None


def acquire_instance_lock() -> bool:
    """يحجز منفذ القفل للعملية الحالية. يرجع False إذا في نسخة ثانية شغالة."""
    global _INSTANCE_LOCK_SOCKET
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt":
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        except OSError:
            pass
    try:
        sock.bind(("127.0.0.1", LOCK_PORT))
        sock.listen(1)
        _INSTANCE_LOCK_SOCKET = sock  # لازم يظل محفوظاً حتى يظل الحجز شغال
        return True
    except OSError:
        try:
            sock.close()
        except OSError:
            pass
        return False


# ---------------------------------------------------------------------------
# منع النوم التلقائي للجهاز ما دام البوت شغال (ويندوز فقط)
# ---------------------------------------------------------------------------

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_computer_awake():
    """يطلب من ويندوز ما يدخل وضع النوم/السبات ما دامت هذي العملية شغالة.

    - ما يحتاج صلاحيات مدير.
    - الشاشة تكدر تطفى عادي (ما نستخدم ES_DISPLAY_REQUIRED).
    - لما يوقف البوت بـ STOP_24_7.bat، ويندوز يرجع ينام عادي بعد وقته.
    - على لينكس/ماك ما نسوي شي (يعتمد على systemd وإعدادات النظام).
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        res = ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        if res:
            print("[XG] keep-awake ON — الجهاز ما بينام تلقائياً ما دام البوت شغال (الشاشة تكدر تطفى عادي).")
            return True
        print("[XG] keep-awake: SetThreadExecutionState ma qabal.")
        return False
    except Exception as exc:
        print(f"[XG] keep-awake unavailable: {exc}")
        return False


if __name__ == "__main__":
    # 0) قفل النسخة الواحدة — أول شيء قبل أي تشغيل
    if not acquire_instance_lock():
        _fatal("فيه نسخة ثانية من البوت شغالة الحين",
               "النسخة كلها لازم تكون شغالة نسخة وحدة بنفس المجلد والتوكن.\n"
               "تشغيل نسختين بنفس الوقت يخلي ديسكورد يضيّع الاتصال وكل الأوامر\n"
               "ترجع رسالة (The application did not respond) بدون أي رد.\n\n"
               "الحل:\n"
               "1) شغّل STOP_24_7.bat لإيقاف النسخة الخفية القديمة\n"
               "2) إذا انشغلت نافذة (تشغيل مرئي.bat) قديمة أغلقها\n"
               "3) شغّل نسخة وحدة فقط: شغل البوت 24 ساعة.vbs أو تشغيل مرئي.bat")
    # 1) منع نوم الجهاز ما دام البوت شغال — حتى ما يطفي البوت بالسليب/السبات
    keep_computer_awake()
    # 1.5) فحص وإصلاح مكتبات الصوت انعمل قبل أسطر كثير فوق (استيراد xg_selfheal بأول الملف)
    #      لأنه لازم يشتغل قبل استيراد discord حتى ما تُحمّل davey الغلط بالذاكرة.
    # شغّل الداشبورد أولاً — تبقى مفتوحة حتى لو التوكن ناقص أو ظهرت نافذة خطأ،
    # حتى ما يطلع للمستخدم صفحة (Connection Refused) أبداً.
    threading.Thread(target=run_web, daemon=True).start()
    for _ in range(50):  # انتظر المنفذ يفتح فعلاً (حتى 5 ثواني)
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            probe.close()
            break
        probe.close()
        time.sleep(0.1)
    if not TOKEN or TOKEN.startswith("PASTE_"):
        _fatal("التوكن مفقود في ملف .env",
               "البوت ما يقدر يشتغل بدون التوكن.\n"
               "1) افتح discord.com/developers/applications → تطبيق البوت → Bot\n"
               "2) اضغط Reset Token وانسخ التوكن كاملاً\n"
               "3) افتح ملف .env بالمفكرة واكتب التوكن بعد DISCORD_BOT_TOKEN=\n"
               "4) احفظ الملف ثم شغّل البوت من جديد (شغل البوت 24 ساعة.vbs)")
    if not CLIENT_ID:
        CLIENT_ID = _client_id_from_token(TOKEN)
    if not CLIENT_SECRET:
        print("[تنبيه] DISCORD_CLIENT_SECRET غير موجود في .env — البوت سيعمل ويدخل السيرفر عادي، "
              "لكن تسجيل الدخول للوحة التحكم لن يعمل حتى تضيف Client Secret.")
    try:
        bot.run(TOKEN)
    except discord.errors.LoginFailure:
        _fatal("التوكن غير صالح (Invalid Token)",
               "ديسكورد رفض التوكن الموجود في ملف .env.\n"
               "الحل:\n"
               "1) افتح discord.com/developers/applications → تطبيق البوت → Bot\n"
               "2) اضغط Reset Token وانسخ التوكن الجديد كاملاً (بدون مسافات)\n"
               "3) حدّث التوكن في ملف .env أمام DISCORD_BOT_TOKEN=\n"
               "4) احفظ ثم شغّل البوت من جديد")
    except discord.errors.PrivilegedIntentsRequired:
        _fatal("المفاتيح المميزة (Intents) غير مفعّلة — هذا سبب عدم دخول البوت للسيرفر",
               "البوت يحتاج صلاحيات مميزة إجبارية من موقع ديسكورد:\n"
               "1) افتح discord.com/developers/applications واختر تطبيق البوت\n"
               "2) من القائمة الجانبية اضغط Bot\n"
               "3) فعّل SERVER MEMBERS INTENT (المفتاح يصير أخضر/أزرق)\n"
               "4) فعّل MESSAGE CONTENT INTENT\n"
               "5) اضغط Save Changes ثم شغّل البوت من جديد\n"
               "بدون الخطوتين 3 و 4 لن يدخل البوت أي سيرفر أبداً.")
    except discord.errors.HTTPException as exc:
        _fatal("خطأ اتصال مع ديسكورد",
               f"ديسكورد رفض الاتصال: {exc}\n"
               "انتظر دقيقتين ثم شغّل البوت من جديد "
               "(قد يحدث لو شغّلت البوت بنفس التوكن من مكانين بنفس الوقت).")
