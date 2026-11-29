# -*- coding: utf-8 -*-
"""XG ROB RUN — أداة فحص البوت (تشخيص عدم دخول البوت للسيرفر)
تشغّلها من ملف: فحص البوت.bat — أو من الكونسول: py check_bot.py
تفحص: ملف .env، التوكن، معرّف التطبيق، المفاتيح المميزة (Intents)،
وتجرب اتصال حقيقي مع ديسكورد، وتطبع رابط الدعوة الصحيح مع الحلول.
"""
import asyncio
import base64
import logging
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv  # noqa: E402
import httpx  # noqa: E402
import discord  # noqa: E402
from urllib.parse import urlencode  # noqa: E402

logging.basicConfig(level=logging.CRITICAL)

W = 62
OUTPUT = []


def p(text=""):
    print(text)
    OUTPUT.append(text)


def hr(title):
    p("")
    p("=" * W)
    p(" " + title)
    p("=" * W)


PROBLEMS = []


def bad(msg, fix=None):
    p("  [X] " + msg)
    if fix:
        for line in fix.splitlines():
            p("      " + line)
    PROBLEMS.append(msg)


def warn(msg):
    p("  [!] " + msg)


def ok(msg):
    p("  [√] " + msg)


def cid_from_token(token):
    try:
        part = token.split(".")[0]
        part += "=" * (-len(part) % 4)
        return str(int.from_bytes(base64.urlsafe_b64decode(part), "big"))
    except Exception:
        return ""


load_dotenv(os.path.join(ROOT, ".env"), override=True)
TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "").strip()
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
PLACEHOLDER = TOKEN.startswith("PASTE_") or "PASTE" in TOKEN.upper()

p("")
p("  XG ROB RUN — فحص شامل لسبب عدم دخول البوت للسيرفر")

# ---------------------------------------------------------------------------
hr("0) فحص المتطلبات الأساسية (بدونها البوت ما يشتغل)")
CORE_MODULES = ["discord", "fastapi", "uvicorn", "httpx", "jinja2", "dotenv", "itsdangerous"]
missing = []
for mod in CORE_MODULES:
    try:
        __import__(mod)
    except Exception:
        missing.append(mod)
if missing:
    bad(f"مكتبات ناقصة: {', '.join(missing)} — هذا يوقف البوت فوراً (سبب Connection Refused)",
        "افتح CMD في مجلد البوت واكتب:\n"
        "py -m pip install -r requirements.txt --upgrade\n"
        "ثم أعد تشغيل البوت")
else:
    ok("كل المتطلبات الأساسية مثبتة")
try:
    import PIL  # noqa: F401
    ok("مكتبة Pillow مثبتة — صور الترحيب تعمل")
except Exception:
    warn("مكتبة Pillow غير مثبتة — كل شيء يعمل عدا ميزة صور الترحيب")
    p("      (لتفعيلها: py -m pip install --upgrade Pillow)")

# ---------------------------------------------------------------------------
hr("1) فحص ملف .env و التوكن")
if not os.path.isfile(os.path.join(ROOT, ".env")):
    bad("ملف .env غير موجود في مجلد البوت",
        "افتح مجلد البوت وانسخ ملف .env.example وسمّه .env ثم املأ القيم")
else:
    ok("ملف .env موجود في مجلد البوت")
if not TOKEN or PLACEHOLDER:
    bad("التوكن غير مكتوب في .env (لا يزال نص العينة أو فارغ)",
        "1) افتح discord.com/developers/applications → تطبيق البوت → Bot\n"
        "2) اضغط Reset Token وانسخ التوكن كاملاً\n"
        "3) ضعه في .env: DISCORD_BOT_TOKEN=الملصوق_هنا\n"
        "4) احفظ الملف ثم أعد الفحص")
else:
    ok("التوكن مكتوب في .env")

# ---------------------------------------------------------------------------
bot_name = ""
if TOKEN and not PLACEHOLDER:
    hr("2) التأكد من صحة التوكن مع ديسكورد مباشرة")
    try:
        resp = httpx.get("https://discord.com/api/v10/users/@me",
                         headers={"Authorization": "Bot " + TOKEN}, timeout=15)
        if resp.status_code == 401:
            bad("التوكن غير صالح — ديسكورد رفضه (401)",
                "1) افتح discord.com/developers/applications → تطبيق البوت → Bot\n"
                "2) اضغط Reset Token وانسخ التوكن الجديد كاملاً (بدون مسافات)\n"
                "3) حدّث التوكن في ملف .env ثم شغّل البوت من جديد\n"
                "ملاحظة: لو نسخت التوكن جزء ناقص أو فيه فراغ بالأول/الآخر بيطلع هذا الخطأ")
        elif resp.status_code == 429:
            warn("ديسكورد يحد من الطلبات حالياً — انتظر دقيقة وأعد الفحص")
        elif resp.status_code >= 500:
            warn("خدمات ديسكورد فيها مشكلة مؤقتة — أعد الفحص بعد قليل")
        elif resp.status_code == 200:
            data = resp.json()
            bot_name = str(data.get("username", "?"))
            ok(f"التوكن صحيح — البوت اسمه: {bot_name} (ID: {data.get('id')})")
        else:
            warn(f"رد غير متوقع من ديسكورد: {resp.status_code}")
    except httpx.HTTPError as exc:
        warn(f"تعذر الوصول إلى ديسكورد من هذا الجهاز ({type(exc).__name__}) — تحقق من الإنترنت")

# ---------------------------------------------------------------------------
decoded = ""
if TOKEN and not PLACEHOLDER:
    hr("3) فحص معرّف التطبيق (Client ID)")
    decoded = cid_from_token(TOKEN)
    if not CLIENT_ID:
        bad("DISCORD_CLIENT_ID غير مكتوب في .env",
            f"المعرّف الصحيح المستخرج من التوكن: {decoded}\n"
            f"ضعه في .env: DISCORD_CLIENT_ID={decoded}")
    elif decoded and decoded != CLIENT_ID:
        bad(f"المعرّف في .env ({CLIENT_ID}) لا يطابق معرّف التوكن ({decoded})",
            "معرّف غلط يعني رابط دعوة يضيف بوت ثاني أو صفحة خطأ!\n"
            f"عدّل في .env: DISCORD_CLIENT_ID={decoded}")
    else:
        ok(f"معرّف التطبيق صحيح: {CLIENT_ID}")
    if not CLIENT_SECRET or CLIENT_SECRET.startswith("PASTE"):
        warn("DISCORD_CLIENT_SECRET غير مكتوب — البوت سيدخل السيرفر عادي، "
             "لكن تسجيل دخول لوحة التحكم لن يعمل حتى تضيف Secret من Developer Portal → Bot → Reset Secret")

# ---------------------------------------------------------------------------
if TOKEN and not PLACEHOLDER:
    hr("4) تجربة اتصال حقيقية مع ديسكورد + فحص المفاتيح المميزة (Intents)")
    intents = discord.Intents.default()
    intents.members = True
    intents.message_content = True

    async def gateway_test():
        client = discord.Client(intents=intents)
        task = asyncio.ensure_future(client.start(TOKEN))
        ready = asyncio.ensure_future(client.wait_until_ready())
        result = ("timeout", None, 0)
        try:
            done, _ = await asyncio.wait({task, ready}, timeout=25,
                                         return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                exc = task.exception() if not task.cancelled() else None
                if isinstance(exc, discord.errors.PrivilegedIntentsRequired):
                    result = ("intents", None, 0)
                elif isinstance(exc, discord.errors.LoginFailure):
                    result = ("token", None, 0)
                elif exc is not None:
                    result = ("http", str(exc), 0)
                else:
                    result = ("dropped", None, 0)
            elif ready in done and client.is_ready():
                result = ("ready", client.user, len(client.guilds))
        finally:
            try:
                await asyncio.wait_for(client.close(), timeout=5)
            except Exception:
                pass
            task.cancel()
        return result

    state, info, gcount = "timeout", None, 0
    try:
        state, info, gcount = asyncio.run(asyncio.wait_for(gateway_test(), timeout=40))
    except asyncio.TimeoutError:
        pass
    except Exception as exc:  # noqa: BLE001
        state, info, gcount = "http", str(exc), 0

    if state == "ready":
        ok(f"اتصال ديسكورد يعمل 100% — البوت دخل فعلياً باسم: {info}")
        if gcount == 0:
            bad("البوت قادر على الاتصال لكنه ليس عضواً في أي سيرفر",
                "استخدم رابط الدعوة في الأسفل — افتحه، اختر السيرفر، واضغط Authorize")
        else:
            ok(f"عدد سيرفرات البوت الحالية: {gcount}")
            ok("لو البوت أوفلاين (رمادي) بسيرفر معيّن فهو مو مضاف فيه أو التشغيل مو شغال — "
               "استخدم رابط الدعوة بالأسفل و تأكد من تشغيل شغل البوت 24 ساعة.vbs")
    elif state == "intents":
        bad("المفاتيح المميزة (Privileged Intents) مطفأة — هذا هو السبب الأشهر لعدم دخول البوت!",
            "1) افتح discord.com/developers/applications واختر تطبيق البوت\n"
            "2) من القائمة الجانبية اضغط Bot\n"
            "3) فعّل SERVER MEMBERS INTENT (المفتاح يصير أخضر)\n"
            "4) فعّل MESSAGE CONTENT INTENT\n"
            "5) اضغط Save Changes بالأسفل\n"
            "6) شغّل البوت من جديد — بدون هاتين الخطوتين ما يدخل أي سيرفر أبداً")
    elif state == "token":
        bad("التوكن مرفوض عند الاتصال الحقيقي — أعد نسخ توكن جديد من Developer Portal")
    elif state == "http":
        bad(f"ديسكورد رفض الاتصال: {info}",
            "انتظر دقيقتين ثم أعد الفحص (يحدث لو البوت شغال بنفس التوكن من جهاز آخر)")
    else:
        warn("انتهت مهلة الاتصال بدون رد — تحقق من الإنترنت/الجدار الناري وأعد الفحص")

# ---------------------------------------------------------------------------
hr("5) رابط دعوة البوت الصحيح — انسخه وافتحه بالمتصفح")
perms = discord.Permissions(view_channel=True, send_messages=True, embed_links=True,
                            attach_files=True, read_message_history=True, add_reactions=True,
                            use_external_emojis=True, manage_roles=True, manage_channels=True,
                            manage_messages=True, manage_nicknames=True, kick_members=True,
                            ban_members=True, moderate_members=True, view_audit_log=True,
                            connect=True, speak=True, move_members=True, mute_members=True,
                            deafen_members=True)
cid = CLIENT_ID or decoded
url = ("https://discord.com/oauth2/authorize?" + urlencode(
    {"client_id": cid or "0", "scope": "bot applications.commands",
     "permissions": str(perms.value)}))
p("")
p("  " + url)
p("")
p("  الخطوات: افتح الرابط → اختر سيرفرك من القائمة → اضغط Continue → Authorize")
p("  → أكمل تحقق الإنسان (Captcha) إذا طلب → البوت بيظهر برم السيرفر.")
p("")
p("  لو البوت ظاهر بالسيرفر لكن رمادي (أوفلاين): التشغيل مو شغال —")
p("  شغّل شغل البوت 24 ساعة.vbs (أو START_24_7.bat) وبيصير أخضر خلال ثواني.")

# ---------------------------------------------------------------------------
hr("6) فحص الداشبورد (اللوحة http://127.0.0.1:8080)")
import socket  # noqa: E402
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(2)
port_open = sock.connect_ex(("127.0.0.1", 8080)) == 0
sock.close()
if port_open:
    try:
        resp = httpx.get("http://127.0.0.1:8080", timeout=5)
        ok(f"الداشبورد يعمل الآن (HTTP {resp.status_code}) — افتح http://127.0.0.1:8080 بالمتصفح")
    except Exception:
        ok("المنفذ 8080 مشغول ببرنامج — لو الداشبورد ما ينفتح جرب أغلق البرامج الأخرى")
else:
    bad("الداشبورد مو شغال (Connection Refused مثل اللي بالصورة) — يعني عملية البوت مو عاملة أصلاً",
        "السبب غالباً وحدة من:\n"
        "- المتطلبات الناقصة (شوف البند 0 بالأعلى)\n"
        "- التوكن الناقص (شوف البند 1)\n"
        "- Intents مطفأة (شوف البند 4)\n"
        "لرؤية الخطأ بعينك: شغّل ملف (تشغيل مرئي.bat) بنفس مجلد البوت\n"
        "وبيظهر السبب مباشرة بالكونسول — صوّره وابعتله")

# ---------------------------------------------------------------------------
hr("الخلاصة")
if not PROBLEMS:
    p("  كل الفحوصات سليمة — البوت جاهز. لو ما دخل للسيرفر استخدم رابط الدعوة بالأعلى.")
else:
    p(f"  عدد المشاكل المكتشفة: {len(PROBLEMS)}")
    for item in PROBLEMS:
        p("   - " + item)
p("")

try:
    with open(os.path.join(ROOT, "نتائج_الفحص.txt"), "w", encoding="utf-8") as res_file:
        res_file.write("\n".join(OUTPUT) + "\n")
    p("  (تم حفظ هذه النتائج في ملف: نتائج_الفحص.txt)")
except OSError:
    pass

sys.exit(0 if not PROBLEMS else 1)
