# -*- coding: utf-8 -*-
"""XG ROB RUN — نظام الموسيقى والقرآن الصوتي.

يوفر:
- /play     : شغل أغنية من بحث يوتيوب أو ساوندكلاود أو رابط مباشر (مع fallback تلقائي)
- /quran    : تلاوة قرآن بسبعة قراء مع تتمة تلقائية للسور
- /pause /resume /skip /stop /leave /volume /loop /queue
- أزرار تحكم حية على رسالة "يعمل الآن" (إيقاف مؤقت/تخطي/إيقاف/تكرار)
- خروج تلقائي من الروم إذا فضى

يعتمد على: PyNaCl + davey (صوت ديسكورد — إجبارية مع discord.py 2.6+) + ffmpeg (النظام أو باكج imageio-ffmpeg) + yt-dlp.
"""
import asyncio
import io
import re
import shutil
import subprocess
import time
import traceback
from collections import deque
from datetime import datetime

import discord
from discord import FFmpegPCMAudio, PCMVolumeTransformer
from discord import app_commands
from discord.ext import commands

from xg_core import get_module_settings, save_module_settings, log_event, DEFAULT_EMBED_COLOR

# هل مكتبة yt-dlp متوفرة؟ (بدونها: يوتيوب/ساوندكلاود ما يشتغلون، لكن القرآن والروابط
# المباشرة mp3 يشتغلون عادي — والبوت كله يشتغل والأوامر تظهر)
try:
    from yt_dlp import YoutubeDL  # noqa: F401
    YTDLP_OK = True
except Exception:
    YTDLP_OK = False

# هل مكتبة الصوت davey متوفرة؟ (discord.py 2.6+ يطلبها للصوت — بدونها: RuntimeError عند connect)
try:
    import davey  # noqa: F401
    DAVEY_OK = True
except Exception:
    DAVEY_OK = False


def davey_version_tuple():
    """نسخة davey المثبتة كأرقام — مثلاً (0, 1, 7) — أو (0, 0) إذا ما تنعرف."""
    try:
        import importlib.metadata as _md
        v = (_md.version("davey") or "").strip()
        if v and v[0].isdigit():
            return tuple(int(p) for p in v.split(".")[:3])
    except Exception:
        pass
    return (0, 0)


def davey_incompatible() -> bool:
    """davey 0.2.0 وأحدث غير متوافقة مع discord.py 2.6 و 2.7.1 — مشكلة DAVE المشهورة:
    البوت يدخل الروم ويطلع "يتحكي" ورسالة "يعمل الآن" تطلع طبيعي، بس كل الإطارات
    الصوتية انترسلت بتشفير ما يقدر ديسكورد يفكه — محد يسمع ولا صوت لأي أحد.
    السبب: discord.py تعلن davey>=0.1.0 بلا حد أعلى، والنسخة 0.2.0 نقلت توليد
    مفاتيح التشفير لوظيفة جديدة ما تنادي منها. الحل الموثق من مطوري discord.py
    (Issues #10557 و #10549): davey>=0.1.6,<0.2.0.
    """
    return davey_version_tuple() >= (0, 2)


def discord_version_tuple():
    try:
        return tuple(int(p) for p in discord.__version__.split(".")[:2])
    except Exception:
        return (0, 0)


# discord.py 2.7+ يقرأ أخطاء ffmpeg من stderr ويمررها للكولباك مع السبب الحقيقي.
# قبل 2.7 نمرر مجرى BytesIO حتى نلتقط الرسالة يدوياً (من غيره: الصوت يطيح بصمت)
FFMPEG_STDERR_BUF = discord_version_tuple() >= (2, 7)

# فاحص الصمت — إذا ffmpeg ما قطع ولو بايت صوت بهالمدة نوقف ونشرح السبب
# بدل ما نضل نشتغل "شغال" وصمت تام.
WATCHDOG_DELAY = 12.0

# ---------------------------------------------------------------------------
# القرآن — قراء وروابط CDN ثابتة (mp3quran.net) تم اختبارها فعلياً
# ---------------------------------------------------------------------------

QURAN_CDN = "https://cdn.mp3quran.net/audio/"

RECITERS = [
    ("maher", "ماهر المعيقلي", "maher-muaiqly/r1"),
    ("yasser", "ياسر الدوسري", "yasser-dosari/r1"),
    ("afasy", "مشاري العفاسي", "mishary-alafasy/r2"),
    ("s_gmd", "سعد الغامدي", "saad-ghamdi/r1"),
    ("basit", "عبد الباسط عبد الصمد", "abdulbasit-abdulsamad/r3"),
    ("islam", "إسلام صبحي", "islam-sobhi/r1"),
    ("minshawi", "محمد صديق المنشاوي", "muhammad-minshawi/r1"),
]

RECITER_PATH = {key: path for key, _ar, path in RECITERS}
RECITER_NAME = {key: ar for key, ar, _path in RECITERS}

SURAH_NAMES = (
    "الفاتحة", "البقرة", "آل عمران", "النساء", "المائدة", "الأنعام", "الأعراف", "الأنفال",
    "التوبة", "يونس", "هود", "يوسف", "الرعد", "إبراهيم", "الحجر", "النحل", "الإسراء",
    "الكهف", "مريم", "طه", "الأنبياء", "الحج", "المؤمنون", "النور", "الفرقان", "الشعراء",
    "النمل", "القصص", "العنكبوت", "الروم", "لقمان", "السجدة", "الأحزاب", "سبأ", "فاطر",
    "يس", "الصافات", "ص", "الزمر", "غافر", "فصلت", "الشورى", "الزخرف", "الدخان", "الجاثية",
    "الأحقاف", "محمد", "الفتح", "الحجرات", "ق", "الذاريات", "الطور", "النجم", "القمر",
    "الرحمن", "الواقعة", "الحديد", "المجادلة", "الحشر", "الممتحنة", "الصف", "الجمعة",
    "المنافقون", "التغابن", "الطلاق", "التحريم", "الملك", "القلم", "الحاقة", "المعارج",
    "نوح", "الجن", "المزمل", "المدثر", "القيامة", "الإنسان", "المرسلات", "النبأ",
    "النازعات", "عبس", "التكوير", "الانفطار", "المطففين", "الانشقاق", "البروج", "الطارق",
    "الأعلى", "الغاشية", "الفجر", "البلد", "الشمس", "الليل", "الضحى", "الشرح", "التين",
    "العلق", "القدر", "البينة", "الزلزلة", "العاديات", "القارعة", "التكاثر", "العصر",
    "الهمزة", "الفيل", "قريش", "الماعون", "الكوثر", "الكافرون", "النصر", "المسد",
    "الإخلاص", "الفلق", "الناس",
)


def quran_url(reciter_key: str, surah_num: int) -> str:
    path = RECITER_PATH.get(reciter_key, RECITERS[0][2])
    return f"{QURAN_CDN}{path}/{int(surah_num):03d}.mp3"


def quran_title(reciter_key: str, surah_num: int) -> str:
    name = SURAH_NAMES[surah_num - 1] if 1 <= surah_num <= len(SURAH_NAMES) else str(surah_num)
    return f"سورة {name} — {RECITER_NAME.get(reciter_key, reciter_key)} 📖"


# ---------------------------------------------------------------------------
# ffmpeg — يختار أول نسخة تشتغل فعلاً (النظام ثم imageio-ffmpeg)
# ---------------------------------------------------------------------------

_FFMPEG_STATE = {"exe": None, "checked": False, "reconnect_ok": False}


def _ffmpeg_supports_reconnect(exe) -> bool:
    """هل نسخة ffmpeg هذه تفهم خيارات إعادة الاتصال (-reconnect_on_*)؟

    الخيارات هاي انضافت بـ ffmpeg 4.4 — والأقدم منها يموت فوراً برسالة
    "Option reconnect not found" حتى مع روابط الشبكة، والنتيجة: البوت يطلع
    "شغال" وينطفئ المقطع فوراً بدون صوت وبدون رسالة خطأ مفهومة.
    نفحص رقم النسخة: 4.4 وأحدث → نستخدم الخيارات، أقدم/مجهول → نطيحها.
    """
    try:
        proc = subprocess.run([exe, "-hide_banner", "-version"],
                              capture_output=True, timeout=10)
        m = re.search(r"ffmpeg version (\d+)\.(\d+)",
                      proc.stdout.decode("utf-8", errors="replace"))
        if not m:
            return False
        return (int(m.group(1)), int(m.group(2))) >= (4, 4)
    except Exception:
        return False


def build_ffmpeg_kwargs(exe, url):
    """يبني خيارات ffmpeg بأمان لأي مصدر:

    - خيارات reconnect تمر فقط لروابط http(s) وعلى ffmpeg 4.4+ —
      تمريرها لأي مدخل ثاني يقتل ffmpeg فوراً (وتطلع التشغيلة الوهمية الصامتة).
    - -hide_banner دايماً، و -vn يطيح أي مجرى فيديو حتى يوصل صوت بس.
    """
    before = ""
    if _FFMPEG_STATE.get("reconnect_ok") and str(url or "").lower().startswith(("http://", "https://")):
        before = FFMPEG_BEFORE
    return {
        "executable": exe,
        "before_options": (before + " -hide_banner").strip(),
        "options": "-vn -loglevel error",
    }



def resolve_ffmpeg(force=False):
    """يجرب كل ffmpeg المتوفر بفحص حقيقي ويخزن أول واحد يشتغل."""
    if _FFMPEG_STATE["checked"] and not force:
        return _FFMPEG_STATE["exe"]
    candidates = []
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        candidates.append(get_ffmpeg_exe())
    except Exception:
        pass
    for exe in candidates:
        try:
            proc = subprocess.run(
                [exe, "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=0.3", "-f", "s16le", "-"],
                capture_output=True, timeout=20)
            if proc.stdout and len(proc.stdout) > 10000:
                _FFMPEG_STATE.update(exe=exe, checked=True,
                                     reconnect_ok=_ffmpeg_supports_reconnect(exe))
                return exe
        except Exception:
            continue
    _FFMPEG_STATE.update(exe=None, checked=True, reconnect_ok=False)
    return None


FFMPEG_BEFORE = (" -reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
                 " -reconnect_on_network_error 1 -reconnect_on_http_error 4xx,5xx")


def fmt_dur(seconds):
    if not seconds or seconds <= 0:
        return "—"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ---------------------------------------------------------------------------
# المسار (Track) ومشغل السيرفر (GuildPlayer)
# ---------------------------------------------------------------------------

class Track:
    __slots__ = ("title", "url", "webpage_url", "duration", "requester_id",
                 "source", "thumb", "reciter_key", "surah_num")

    def __init__(self, title, url, webpage_url=None, duration=None, requester_id=None,
                 source="media", thumb=None, reciter_key=None, surah_num=None):
        self.title = (title or "بدون عنوان")[:180]
        self.url = url
        self.webpage_url = webpage_url
        self.duration = duration
        self.requester_id = requester_id
        self.source = source          # media / quran
        self.thumb = thumb
        self.reciter_key = reciter_key
        self.surah_num = surah_num

    def is_quran(self):
        return self.source == "quran"


class AudioMeter(discord.AudioSource):
    """غلاف عدّاد حول مصدر ffmpeg — يحسب البايتات اللي طلعت فعلاً من المصدر.

    الفايدة: إذا العداد بقي صفر بعد فحص فاحص الصمت، معناها ffmpeg ما يطلّع ولو
    بايت صوت (الرابط فيديو بدون صوت أو انقطع) والبوت يطلع "شغال" بس صمت —
    وقتها الفاحص يوقف التشغيل ويشرح السبب بدل الانتظار الوهمي.
    """

    def __init__(self, source: discord.AudioSource):
        self.source = source
        self.bytes_read = 0
        self.chunks = 0

    def read(self):
        data = self.source.read()
        if data:
            self.bytes_read += len(data)
            self.chunks += 1
        return data

    def cleanup(self):
        try:
            self.source.cleanup()
        except Exception:
            pass

    def is_opus(self):
        try:
            return bool(self.source.is_opus())
        except Exception:
            return False


class GuildPlayer:
    """مشغل مستقل لكل سيرفر: قائمة + صوت + وضع القرآن المتواصل."""

    def __init__(self, cog, guild_id, text_channel):
        self.cog = cog
        self.guild_id = guild_id
        self.text_channel = text_channel
        self.queue = deque()
        self.current = None
        self.volume = 0.6
        self.loop_one = False
        self.quran_auto = False
        self.now_msg = None
        self._pending = None
        self._dead = False
        self.leave_task = None
        self._ffmpeg_err = None      # مجرى يلتقط رسائل أخطاء ffmpeg
        self._play_started = 0.0     # وقت بداية التشغيل
        self._fail_attempts = 0      # عداد محاولات إعادة المحاولة برابط جديد
        self._stopping = False       # صحيح إذا التوقف بطلب المستخدم (تخطي/إيقاف)
        self._watchdog_task = None       # مهمة فاحص الصمت للمقطع الحالي
        self._silence_hint_shown = False # تنبيه "الصوت يوصل وانت ما تسمع" مرة وحدة بس
        self._silence_forced_stop = False
        self._active_meter = None

    @property
    def voice(self):
        guild = self.cog.bot.get_guild(self.guild_id)
        vc = guild.voice_client if guild else None
        return vc if (vc and vc.is_connected()) else None

    # ---------- إظهار ----------

    def build_now_embed(self):
        t = self.current
        emb = discord.Embed(title="🎧 يعمل الآن", color=0x9B59B6 if (t and t.is_quran()) else DEFAULT_EMBED_COLOR)
        if t is None:
            emb.description = "لا شيء يعمل حالياً."
            return emb
        if t.is_quran():
            emb.add_field(name="📖 التلاوة", value=t.title, inline=False)
            nxt = (t.surah_num or 0) + 1
            if self.quran_auto and nxt <= 114:
                emb.add_field(name="⏭️ التالي تلقائياً", value=f"سورة {SURAH_NAMES[nxt - 1]}", inline=True)
        else:
            title_line = f"[{t.title}]({t.webpage_url})" if t.webpage_url else t.title
            emb.add_field(name="🎵 الأغنية", value=title_line, inline=False)
            if t.thumb:
                emb.set_thumbnail(url=t.thumb)
        emb.add_field(name="👤 طلبها", value=f"<@{t.requester_id}>" if t.requester_id else "—", inline=True)
        emb.add_field(name="⏱️ المدة", value=fmt_dur(t.duration), inline=True)
        emb.add_field(name="🔊 الصوت", value=self.fmt_volume(), inline=True)
        extra = []
        if self.loop_one:
            extra.append("🔁 تكرار")
        if self.quran_auto:
            extra.append("📖 ختمة تلقائية")
        if self.queue:
            extra.append(f"📜 القائمة: {len(self.queue)}")
        if extra:
            emb.add_field(name="الحالة", value=" | ".join(extra), inline=False)
        emb.set_footer(text="XG ROB RUN — الأزرار تحت تشتغل للكل")
        return emb

    def fmt_volume(self):
        return f"{int(round(self.volume * 100))}%"

    async def announce(self, content=None, embed=None, view=None):
        ch = self.text_channel
        if ch is None:
            return None
        try:
            return await ch.send(content=content, embed=embed, view=view)
        except discord.HTTPException:
            return None

    # ---------- التشغيل ----------

    async def play_track(self, track: Track):
        vc = self.voice
        if vc is None or self._dead:
            return
        exe = resolve_ffmpeg()
        if exe is None:
            await self.announce("❌ ما لقيت نسخة ffmpeg تشتغل على الجهاز.\n"
                                "شغل `فحص البوت.bat` أو ثبت الباكج: `py -m pip install imageio-ffmpeg`")
            return
        self.current = track
        self._stopping = False
        self._play_started = time.monotonic()
        try:
            kwargs = build_ffmpeg_kwargs(exe, track.url)
            if FFMPEG_STDERR_BUF:
                # discord.py 2.7+ يقرأ من هنا أخطاء ffmpeg ويمررها للكولباك مع السبب الحقيقي
                self._ffmpeg_err = io.BytesIO()
                kwargs["stderr"] = self._ffmpeg_err
            meter = AudioMeter(FFmpegPCMAudio(track.url, **kwargs))
            src = PCMVolumeTransformer(meter, volume=self.volume)
            loop = self.cog.bot.loop
            vc.play(src, after=lambda e: loop.create_task(self._track_finished(e)))
            self._active_meter = meter
            self._start_silence_watchdog(meter, track)
        except Exception as exc:
            traceback.print_exc()
            if "opus" in str(exc).lower():
                await self.announce("🔊 مكتبة الصوت **libopus** مو موجودة عالجهاز (تصير غالباً على لينكس/VPS).\n"
                                    "الحل: `sudo apt install libopus0` ثم شغل البوت من جديد. عالويندوز ما تصير لأن discord.py يجيب opus معه.")
            else:
                await self.announce(f"❌ صار خطأ بأول تشغيل: `{str(exc)[:150]}`")
            self.current = None
            return
        await self._publish_now_playing()

    async def play_now(self, track: Track):
        """يقطع اللي شغال ويشغل هذا فوراً."""
        vc = self.voice
        self._pending = track
        self._fail_attempts = 0
        if vc and (vc.is_playing() or vc.is_paused()):
            self._stopping = True
            vc.stop()  # after → _track_finished → يشغل _pending
        else:
            self._pending = None
            await self.play_track(track)

    def _read_ffmpeg_error(self) -> str:
        buf = self._ffmpeg_err
        self._ffmpeg_err = None
        if buf is None:
            return ""
        try:
            return buf.getvalue().decode("utf-8", errors="replace").strip()[:600]
        except Exception:
            return ""

    def _start_silence_watchdog(self, meter, track):
        """يشغّل فاحص الصمت لهذا المقطع — يكشف الصمت الوهمي (تشغيل بدون صوت)."""
        self._cancel_watchdog()
        self._watchdog_task = self.cog.bot.loop.create_task(self._silence_watchdog(meter, track))

    def _cancel_watchdog(self):
        task = self._watchdog_task
        self._watchdog_task = None
        if task is not None:
            try:
                task.cancel()
            except Exception:
                pass

    async def _silence_watchdog(self, meter, track):
        """يفحص بعد WATCHDOG_DELAY ثانية من بداية التشغيل:

        - إذا ffmpeg ما طلّع أي بايت صوت → يوقف المقطع وشرح السبب للمستخدم.
        - إذا الصوت يوصل فعلاً من البوت → تنبيه مرة وحدة إنو إذا ما يسمع المستخدم
          فالسبب غالباً: مكتوم من الإدارة / صوت الروم طافي / نسخ discord.py قديمة.
        """
        try:
            await asyncio.sleep(WATCHDOG_DELAY)
        except asyncio.CancelledError:
            return
        if self._dead or self.current is not track:
            return
        vc = self.voice
        if vc is None or not vc.is_playing():
            return  # موقف مؤقت أو المقطع خلص — ما نحتاج نفحص
        if meter.bytes_read == 0:
            # ffmpeg شغال بس ما طلّع شي — تشغيل وهمي، نوقفه ونشرح
            self._silence_forced_stop = True
            try:
                vc.stop()
            except Exception:
                pass
            return
        if not self._silence_hint_shown:
            self._silence_hint_shown = True
            await self.announce(
                "🎧 البوت يرسل الصوت بشكل سليم هسة — إذا ما تسمع شي جرب هدول بالترتيب:\n"
                "1️⃣ صوت الديسكورد والروم عندك شغال وانت ما انكتمت.\n"
                "2️⃣ البوت **ما عليه ميت** من الإدارة — كلك يمين على اسمه بالروم وشيك.\n"
                "3️⃣ إذا بعد كل هدول ما تسمع: شغّل `STOP_24_7.bat` بعدين `START_24_7.bat` — "
                "النسخ القديمة من discord.py تجيب صمت تام حتى لو كل شي يطلع شغال بالروم.")

    @staticmethod
    def _diagnose(error, stderr_text: str):
        """يحول خطأ ffmpeg/التشغيل لرسالة عربية مفهومة — يرجع None إذا ما في فشل."""
        stderr_text = stderr_text or ""
        err_str = str(error) if error else ""
        low = (stderr_text + " " + err_str).lower().strip()
        if not low:
            return None
        if "403" in low or "forbidden" in low:
            return ("يوتيوب/الموقع رفض رابط الصوت (403 Forbidden) — الروابط تكسر إذا نسخة yt-dlp قديمة. "
                    "شغل `START_24_7.bat` حتى يحدّثها لآخر إصدار")
        if ("option" in low and "not found" in low) or "unrecognized option" in low:
            return ("نسخة ffmpeg على الجهاز قديمة وما تدعم خيارات التشغيل — "
                    "شغل `STOP_24_7.bat` بعدين `START_24_7.bat` حتى يثبّت ffmpeg حديث ويرجع الصوت")
        if "404" in low or "not found" in low:
            return "رابط الصوت انتهت صلاحيته (404) — جرب شغله من جديد"
        if "429" in low or "too many requests" in low:
            return "الموقع حاسبنا طلبات كثيرة (429) — استنى شوية وجرب"
        if "sign in" in low or "confirm you" in low or "not a bot" in low:
            return "يوتيوب يطلب تحقق من إنسان (bot check) — شغل `START_24_7.bat` لتحديث yt-dlp أو استخدم `/quran`"
        if "timed out" in low or "timeout" in low or "connection reset" in low or "unreachable" in low:
            return "النت على جهاز البوت ضعيف وانقطع الاتصال بمصدر الصوت"
        if "invalid data" in low or "error while opening" in low or "moov atom" in low or "format not recognized" in low:
            return "الملف الصوتي وصل تالف/ناقص — جرب أغنية ثانية أو حدّث yt-dlp"
        if "protocol not found" in low or "no such filter" in low or "unknown option" in low:
            return "نسخة ffmpeg على الجهاز ناقصة/قديمة — شغل `فحص البوت.bat` أو `py -m pip install -U imageio-ffmpeg`"
        if error is not None and not stderr_text.strip():
            return f"خطأ تشغيل داخلي: {err_str[:140]}"
        first_line = next((ln for ln in (stderr_text.strip() or err_str).splitlines() if ln.strip()), "")
        return f"خطأ من ffmpeg: {first_line[:160]}" if first_line else None

    async def _track_finished(self, error):
        try:
            if self._dead:
                return
            await asyncio.sleep(0.2)  # يخلي خيط قراءة stderr يخلص يجمع الخطأ كامل
            stderr_text = self._read_ffmpeg_error()
            meter = self._active_meter
            self._active_meter = None
            pending = self._pending
            self._pending = None
            if pending is not None:
                return await self.play_track(pending)

            if (error is None and not stderr_text
                    and (time.monotonic() - self._play_started) < 3.0
                    and meter is not None and meter.bytes_read == 0):
                # موت مفاجئ: المقطع "خلص طبيعياً" خلال أقل من 3 ثوان وبدون أي بايت
                # صوت — ffmpeg انرفض المصدر فوراً. نشرح بدل رسالة "خلصت القائمة" الوهمية.
                print(f"[XG Music] instant death guild={self.guild_id}: ffmpeg rejected the source")
                self.current = None
                await self.announce(
                    "❌ التشغيل انقطع فوراً بعد ما بدأ — ffmpeg على جهازك انرفض المصدر "
                    "(غالباً نسخة قديمة أو خيارات مو مدعومة).\n"
                    "💡 وقّف البوت بـ `STOP_24_7.bat` وشغّل `START_24_7.bat` — يثبّت ffmpeg حديث "
                    "و discord.py و yt-dlp لآخر نسخة ويرجع الصوت.\n"
                    "📖 بين هدني `/quran` يشتغل دايماً.")
                if self.queue:
                    return await self.play_track(self.queue.popleft())
                return

            if self._silence_forced_stop:
                self._silence_forced_stop = False
                self._fail_attempts += 1
                reason = self._diagnose(None, stderr_text) \
                    or "مصدر الصوت ما طلّع أي بايت صوت (ممكن الرابط فيديو بدون صوت أو انقطع)"
                print(f"[XG Music] silence detected guild={self.guild_id}: {reason}")
                cur = self.current
                self.current = None
                if self._fail_attempts <= 1 and cur is not None and not cur.is_quran() and cur.webpage_url:
                    await self.announce(f"⚠️ انقطع الصوت من المصدر — {reason}.\n🔁 نجرب برابط جديد...")
                    tracks = await self.cog._resolve_query(cur.webpage_url, cur.requester_id)
                    if tracks and tracks != "NO_YT_DLP":
                        return await self.play_track(tracks[0])
                self._fail_attempts = 0
                await self.announce(
                    f"❌ وقفنا التشغيل — {reason}.\n"
                    "💡 جرب أغنية ثانية، أو شغل `START_24_7.bat` حتى يحدّث yt-dlp و discord.py.\n"
                    "📖 وبين هدني `/quran` يشتغل دايماً.")
                if self.queue:
                    return await self.play_track(self.queue.popleft())
                return

            if self._stopping:
                # المستخدم طلب تخطي/إيقاف — نكمل عادي بدون تشخيص خطأ
                self._stopping = False
                return await self._advance_or_finish()

            reason = self._diagnose(error, stderr_text)
            if reason is not None:
                self._fail_attempts += 1
                print(f"[XG Music] فشل تشغيل guild={self.guild_id}: {reason} | stderr: {stderr_text[:200]}")
                cur = self.current
                if self._fail_attempts <= 1 and cur is not None and not cur.is_quran() and cur.webpage_url:
                    await self.announce(f"⚠️ انقطع التشغيل — {reason}.\n🔁 جاري إعادة المحاولة برابط جديد...")
                    tracks = await self.cog._resolve_query(cur.webpage_url, cur.requester_id)
                    if tracks and tracks != "NO_YT_DLP":
                        return await self.play_track(tracks[0])
                await self.announce(
                    f"❌ ما كمل التشغيل — {reason}.\n"
                    "💡 الحل الأسرع: وقّف البوت بـ `STOP_24_7.bat` وشغل `START_24_7.bat` مرة ثانية "
                    "— يثبّت أحدث نسخ discord.py و yt-dlp و davey تلقائياً ويرجع الصوت.\n"
                    "📖 وبين هدني جرب `/quran` — يشتغل دايماً بدون مشاكل يوتيوب.")
                self.current = None
                self._fail_attempts = 0
                if self.queue:
                    return await self.play_track(self.queue.popleft())
                return

            await self._advance_or_finish()
        except Exception:
            traceback.print_exc()

    async def _advance_or_finish(self):
        """المنطق الطبيعي بعد انتهاء مقطع: تكرار/قرآن تلقائي/القائمة/النهاية."""
        if self.loop_one and self.current is not None:
            return await self.play_track(self.current)

        was_quran = self.current is not None and self.current.is_quran()
        finished = self.current
        self.current = None

        nxt = None
        done_quran = False
        if self.queue:
            nxt = self.queue.popleft()
        elif self.quran_auto and was_quran and finished is not None:
            # تتمة تلقائية للسورة التالية
            nxt_num = (finished.surah_num or 0) + 1
            if 1 <= nxt_num <= 114:
                nxt = self.make_quran(finished.reciter_key, nxt_num, finished.requester_id)
            else:
                self.quran_auto = False
                done_quran = True
        if nxt is None:
            msg = "📖 ختمت التلاوة كاملة — بارك الله بيك 🌙" if done_quran \
                else "✅ خلصت القائمة. للخروج من الروم اكتب `/leave` أو `/stop`."
            await self.announce(msg)
            return
        await self.play_track(nxt)

    def make_quran(self, reciter_key, surah_num, requester_id):
        return Track(title=quran_title(reciter_key, surah_num), url=quran_url(reciter_key, surah_num),
                     duration=None, requester_id=requester_id, source="quran",
                     reciter_key=reciter_key, surah_num=surah_num)

    async def _publish_now_playing(self):
        view = NowPlayingView(self)
        embed = self.build_now_embed()
        if self.now_msg is not None:
            try:
                await self.now_msg.edit(embed=embed, view=view)
                return
            except discord.HTTPException:
                self.now_msg = None
        self.now_msg = await self.announce(embed=embed, view=view)

    async def destroy(self, disconnect=True):
        self._dead = True
        self._stopping = True
        self.queue.clear()
        self._pending = None
        self.current = None
        self.quran_auto = False
        if self.leave_task is not None:
            self.leave_task.cancel()
            self.leave_task = None
        self._cancel_watchdog()
        vc = self.voice
        if vc is not None:
            try:
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
            except Exception:
                pass
            if disconnect:
                try:
                    await vc.disconnect(force=True)
                except Exception:
                    pass
        if self.now_msg is not None:
            try:
                await self.now_msg.edit(view=None)
            except discord.HTTPException:
                pass
        self.cog.players.pop(self.guild_id, None)


# ---------------------------------------------------------------------------
# أزرار التحكم على رسالة "يعمل الآن"
# ---------------------------------------------------------------------------

class NowPlayingView(discord.ui.View):
    def __init__(self, player: GuildPlayer):
        super().__init__(timeout=None)
        self.player = player

    async def _alive(self, interaction) -> bool:
        vc = self.player.voice
        if vc is None or self.player._dead:
            await interaction.response.send_message("البوت طالَع من الروم — شغل أغنية أو قرآن من جديد.",
                                                    ephemeral=True)
            return False
        return True

    @discord.ui.button(emoji="⏯️", label="إيقاف/تشغيل", style=discord.ButtonStyle.primary)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._alive(interaction):
            return
        vc = self.player.voice
        if vc.is_paused():
            vc.resume()
            note = "▶️ كملنا التشغيل"
        elif vc.is_playing():
            vc.pause()
            note = "⏸️ وقفنا مؤقتاً"
        else:
            note = "ما شي شغال"
        await interaction.response.edit_message(embed=self.player.build_now_embed(), view=self)
        # رسالة سريعة غير مزعجة
        await interaction.followup.send(note, ephemeral=True)

    @discord.ui.button(emoji="⏭️", label="التالي", style=discord.ButtonStyle.secondary)
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._alive(interaction):
            return
        vc = self.player.voice
        if vc.is_paused():
            vc.resume()
        self.player._stopping = True
        vc.stop()  # after → _track_finished → التالي من القائمة
        await interaction.response.edit_message(embed=self.player.build_now_embed(), view=self)
        await interaction.followup.send("⏭️ جاي التالي...", ephemeral=True)

    @discord.ui.button(emoji="⏹️", label="إيقاف", style=discord.ButtonStyle.danger)
    async def stop(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._alive(interaction):
            return
        await self.player.destroy()
        await interaction.response.edit_message(embed=None, view=None)
        await interaction.followup.send("⏹️ وقفنا كل شي وطيرنا من الروم.", ephemeral=True)

    @discord.ui.button(emoji="🔁", label="تكرار", style=discord.ButtonStyle.secondary)
    async def loop(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._alive(interaction):
            return
        self.player.loop_one = not self.player.loop_one
        state = "مفعّل" if self.player.loop_one else "مطفّي"
        await interaction.response.edit_message(embed=self.player.build_now_embed(), view=self)
        await interaction.followup.send(f"🔁 التكرار صار: {state}", ephemeral=True)

    @discord.ui.button(emoji="📖", label="سورة التالية", style=discord.ButtonStyle.success)
    async def next_surah(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._alive(interaction):
            return
        cur = self.player.current
        if cur is None or not cur.is_quran():
            await interaction.followup.send("📖 ما في تلاوة شغلة الحين.", ephemeral=True)
            return
        nxt_num = (cur.surah_num or 0) + 1
        if nxt_num > 114:
            await interaction.followup.send("📖 وصلنا آخر سورة — هذا ختمة 🌙", ephemeral=True)
            return
        nxt = self.player.make_quran(cur.reciter_key, nxt_num, interaction.user.id)
        await self.player.play_now(nxt)
        await interaction.response.edit_message(embed=self.player.build_now_embed(), view=self)


# ---------------------------------------------------------------------------
# كوج الموسيقى والقرآن
# ---------------------------------------------------------------------------

RECITER_CHOICES = [app_commands.Choice(name=f"{ar}", value=key) for key, ar, _p in RECITERS]
MEDIA_URL_RE = re.compile(r"^https?://", re.I)
DIRECT_AUDIO_RE = re.compile(r"\.(mp3|ogg|wav|m4a|aac|opus|flac)(\?|#|$)", re.I)


class MusicCog(commands.Cog):
    """بوت الموسيقى والقرآن: /play /quran وأدوات التحكم."""

    def __init__(self, bot):
        self.bot = bot
        self.players = {}

    # ---------- أدوات داخلية ----------

    def get_player(self, guild, text_channel) -> GuildPlayer:
        p = self.players.get(guild.id)
        if p is None or p._dead:
            p = GuildPlayer(self, guild.id, text_channel)
            # نرجّع مستوى الصوت المحفوظ من الداشبورد/الأمر حتى يبقى بعد إعادة التشغيل
            try:
                dv = str(get_module_settings(guild.id, "music").get("default_volume", "60"))
                if dv.isdigit() and 0 <= int(dv) <= 200:
                    p.volume = int(dv) / 100.0
            except Exception:
                pass
            self.players[guild.id] = p
        else:
            p.text_channel = text_channel
        return p

    async def _gate(self, ctx) -> bool:
        cfg = get_module_settings(ctx.guild.id, "music")
        if str(cfg.get("enabled", "on")) != "on":
            await ctx.send("🎵 الموسيقى والقرآن مقفلين من الداشبورد (نظام الموسيقى والقرآن).", ephemeral=True)
            return False
        if str(cfg.get("allow_all_members", "on")) != "on":
            perms = getattr(ctx.author, "guild_permissions", None)
            if perms is None or not perms.manage_messages:
                await ctx.send("التشغيل محصور بمن عنده صلاحية إدارة الرسائل — الفعلها من الداشبورد أو خلّ الإدارة تشغل.",
                               ephemeral=True)
                return False
        return True

    def _default_voice_channel(self, guild):
        cfg = get_module_settings(guild.id, "music")
        cid = str(cfg.get("music_voice_channel_id", ""))
        if cid.isdigit():
            ch = guild.get_channel(int(cid))
            if isinstance(ch, (discord.VoiceChannel, discord.StageChannel)):
                return ch
        return None

    async def _no_voice_lib(self, ctx):
        """رسالة عربية واضحة إذا كانت مكتبة الصوت davey ناقصة على جهاز المشغّل."""
        try:
            await ctx.send(
                "🔊 مكتبة الصوت **davey** مو مثبتة عالجهاز — ديسكورد ما يسمح لي أدخل الروم الصوتي بدونها، "
                "وهذا سبب الخطأ `davey library needed in order to use voice`.\n"
                "الحل بخطوة وحدة: شغّل `START_24_7.bat` مرة ثانية ويثبّت كل شي تلقائياً، أو من الكونسول:\n"
                "`py -m pip install -r requirements.txt`\n"
                "بعدها وقّف البوت بـ `STOP_24_7.bat` وشغّله من جديد وبتشتغل الأغاني والقرآن عادي.",
                ephemeral=True)
        except Exception:
            pass

    def _opus_ready(self) -> bool:
        """يتأكد إن مكتبة opus محملة — بدونها البوت يوصل الروم بس الصوت ما يوصل للأشخاص."""
        try:
            if discord.opus.is_loaded():
                return True
            loader = getattr(discord.opus, "_load_default", None)
            if loader is not None:
                try:
                    loader()
                except Exception:
                    pass
            return bool(discord.opus.is_loaded())
        except Exception:
            return False

    def _voice_stack_warning(self) -> str:
        """تحذير عربي إذا النسخ المثبتة هسة معروفة إنها تطلع صوت صامت — وإلا None.

        أشهر سبب لـ"البوت يطلع شغال بس ما تسمع شي" هو نسخ discord.py/davey قديمة
        شغالة بعملية البوت — هاي الرسالة توضح الحل فوراً عند أول /play.
        """
        msgs = []
        if DAVEY_OK and davey_incompatible():
            msgs.append(f"⛔ مكتبة **davey** الشغالة هسة نسخة `{'.'.join(map(str, davey_version_tuple()))}` — "
                        "**غير متوافقة** مع discord.py وهاي السبب الأول للصمت التام: البوت يطلع يتحكي بالروم "
                        "بس الصوت ينرسل بتشفير ما ينفك — **محد يسمع ولو حرف**.\n"
                        "— الحل: شغل `STOP_24_7.bat` بعدين `START_24_7.bat` (يرجعها للنسخة الصحيحة تلقائياً)، "
                        "أو يدوياً: `py -m pip install \"davey>=0.1.6,<0.2.0\"` ثم أعد تشغيل البوت")
        if discord_version_tuple() < (2, 7):
            msgs.append(f"⛔ نسخة **discord.py** الشغالة هسة `{discord.__version__}` قديمة — "
                        "النسخ القديمة تجيب **صمت تام** حتى لو كل شي يطلع شغال بالروم.")
        if not DAVEY_OK:
            msgs.append("⛔ مكتبة **davey** مو محمّلة — الصوت ما يشتغل بدونها مع discord.py 2.6+.")
        if not msgs:
            return None
        msgs.append("💡 الحل بخطوتين: شغّل `STOP_24_7.bat` بعدين `START_24_7.bat` — يحدّث discord.py و davey "
                    "لآخر نسخة ويرجع الصوت. وتبغى فحص كامل؟ اكتب `/audiocheck`.")
        return "\n".join(msgs)

    async def _join_voice(self, ctx):
        vc = ctx.guild.voice_client
        target = None
        author = ctx.author
        if isinstance(author, discord.Member) and author.voice and author.voice.channel:
            target = author.voice.channel
        else:
            target = self._default_voice_channel(ctx.guild)
            if target is None and vc is not None and vc.is_connected():
                target = vc.channel
        if target is None:
            await ctx.send("👀 ادخل روم صوتي أول، أو حدد روم الموسيقى الافتراضي من الداشبورد.", ephemeral=True)
            return None
        if vc is None or not vc.is_connected():
            try:
                vc = await target.connect(self_deaf=True)
            except TypeError:
                try:
                    vc = await target.connect()
                except RuntimeError:
                    await self._no_voice_lib(ctx)
                    return None
            except asyncio.TimeoutError:
                await ctx.send("⌛ التوصيل بالروم الصوتي تأخر — جرب مرة ثانية.")
                return None
            except RuntimeError:
                # RuntimeError: davey library needed in order to use voice
                await self._no_voice_lib(ctx)
                return None
        elif vc.channel is not None and vc.channel.id != target.id:
            try:
                await vc.move_to(target)
            except RuntimeError:
                await self._no_voice_lib(ctx)
                return None
        if not self._opus_ready():
            try:
                await vc.disconnect(force=True)
            except Exception:
                pass
            await ctx.send(
                "🔊 مكتبة الصوت **libopus** مو موجودة على النظام (هاي تصير غالباً على لينكس/VPS).\n"
                "بدونها البوت يوصل الروم بس ما تسمع شي منه. الحل:\n"
                "`sudo apt install libopus0` ثم شغل البوت من جديد.\n"
                "عالويندوز المشكلة ما تصير — discord.py يجيب نسخة opus معه.",
                ephemeral=True)
            return None
        try:
            print(f"[XG Music] voice ready guild={ctx.guild.id} mode={getattr(vc, 'mode', '?')}")
        except Exception:
            pass
        p = self.get_player(ctx.guild, ctx.channel)
        if p.leave_task is not None:
            p.leave_task.cancel()
            p.leave_task = None
        return vc

    def _ydl_sync(self, target):
        from yt_dlp import YoutubeDL
        opts = {
            "format": "bestaudio[acodec!=opus]/bestaudio/best",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
            "socket_timeout": 15,
            "geo_bypass": True,
        }
        with YoutubeDL(opts) as ydl:
            return ydl.extract_info(target, download=False)

    def _entries_from(self, data):
        entries = data.get("entries") if isinstance(data, dict) else None
        if entries:
            return [e for e in entries if e and (e.get("url") or e.get("webpage_url"))]
        if data and (data.get("url") or data.get("webpage_url")):
            return [data]
        return []

    def _tracks_from(self, data, requester_id, limit=15):
        tracks = []
        for e in self._entries_from(data)[:limit]:
            thumb = e.get("thumbnail")
            if not thumb and isinstance(e.get("thumbnails"), list) and e.get("thumbnails"):
                thumb = e["thumbnails"][-1].get("url")
            tracks.append(Track(
                title=e.get("title") or "بدون عنوان",
                url=e.get("url") or e.get("webpage_url"),
                webpage_url=e.get("webpage_url"),
                duration=e.get("duration"),
                requester_id=requester_id,
                thumb=thumb,
            ))
        return tracks

    async def _resolve_query(self, query, requester_id):
        query = query.strip()
        if not query:
            return []
        # 1) رابط ملف صوتي مباشر — يشغّله فوراً بدون yt-dlp
        if MEDIA_URL_RE.match(query) and DIRECT_AUDIO_RE.search(query):
            name = query.rsplit("/", 1)[-1].split("?")[0][:80] or "رابط صوتي مباشر"
            return [Track(title=name, url=query, requester_id=requester_id)]
        # 2) بدون yt-dlp ما نقدر نبحث يوتيوب/ساوندكلاود — نرجّع علامة واضحة للأمر
        if not YTDLP_OK:
            return "NO_YT_DLP"
        loop = asyncio.get_running_loop()
        try:
            data = await loop.run_in_executor(None, self._ydl_sync, query)
            tracks = self._tracks_from(data, requester_id)
            if tracks:
                return tracks
        except Exception as exc:
            last_err = str(exc)
        else:
            last_err = ""
        # 2) بحث يوتيوب ثم fallback ساوندكلاود
        if not MEDIA_URL_RE.match(query):
            for search in (f"ytsearch:{query}", f"scsearch:{query}"):
                try:
                    data = await loop.run_in_executor(None, self._ydl_sync, search)
                    tracks = self._tracks_from(data, requester_id)
                    if tracks:
                        return tracks
                except Exception as exc:
                    last_err = str(exc)
                    continue
        print(f"[XG Music] تعذر تحليل الطلب: {last_err[:200]}")
        return []

    # ---------- الأوامر ----------

    @commands.hybrid_command(name="play", aliases=["p"], guild_only=True,
                             description="شغل أغنية بالروم الصوتي — بحث يوتيوب أو ساوندكلاود أو رابط مباشر")
    @app_commands.describe(query="اسم الأغنية، أو رابط يوتيوب/ساوندكلاود، أو رابط mp3 مباشر")
    async def play(self, ctx: commands.Context, *, query: str):
        if not await self._gate(ctx):
            return
        await ctx.defer()
        tracks = await self._resolve_query(query, ctx.author.id)
        if tracks == "NO_YT_DLP":
            return await ctx.send("📚 مكتبة **yt-dlp** مو مثبتة عالجهاز — بدونها ما نقدر ندوّر يوتيوب/ساوندكلاود.\n"
                                  "الحل: شغّل `START_24_7.bat` مرة وحدة ويثبّت كل شي تلقائياً، أو من الكونسول:\n"
                                  "`py -m pip install -r requirements.txt`\n"
                                  "📎 `/quran` والروابط المباشرة mp3 يشتغلون عادي بدونها.")
        if not tracks:
            return await ctx.send("🤷 ما لقيت شي يطابق بحثك. جرب اسم ثاني، أو رابط مباشر، "
                                  "أو واو — يوتيوب ممكن يحجب المنطقة: استخدم `/quran` للقرآن.")
        vc = await self._join_voice(ctx)
        if vc is None:
            return
        warn = self._voice_stack_warning()
        if warn:
            await ctx.send(warn)
        p = self.get_player(ctx.guild, ctx.channel)
        first = tracks[0]
        if len(tracks) > 1:
            for t in tracks:
                p.queue.append(t)
            await p.play_now(first)
            log_event(ctx.guild.id, "music", f"Playlist queued ({len(tracks)}) by {ctx.author}")
            await ctx.send(f"📜 نضافت {len(tracks)} أغنية للقائمة وبدينا بأول وحدة: **{first.title[:60]}**")
        elif p.voice is not None and (vc.is_playing() or vc.is_paused()) and p.current is not None:
            p.queue.append(first)
            log_event(ctx.guild.id, "music", f"Queued: {first.title} by {ctx.author}")
            await ctx.send(f"📜 انضافت للقائمة (#{len(p.queue)}): **{first.title[:60]}**")
        else:
            log_event(ctx.guild.id, "music", f"Playing: {first.title} by {ctx.author}")
            await p.play_now(first)
            await ctx.send(f"🎧 بدينا: **{first.title[:60]}** {('— ' + fmt_dur(first.duration)) if first.duration else ''}")

    @commands.hybrid_command(name="quran", guild_only=True,
                             description="شغل تلاوة قرآن بالروم الصوتي — 7 قراء وتتمة تلقائية للسور")
    @app_commands.choices(reciter=RECITER_CHOICES)
    @app_commands.describe(reciter="القارئ (افتراضي: ماهر المعيقلي)",
                           surah="رقم السورة من 1 إلى 114 (افتراضي: الفاتحة)",
                           continuous="يلاهي تلقائياً على السورة اللي بعدها (افتراضي: نعم)")
    async def quran(self, ctx: commands.Context, reciter: str = "maher", surah: int = 1,
                    continuous: bool = True):
        if not await self._gate(ctx):
            return
        if surah < 1 or surah > 114:
            return await ctx.send("❗ رقم السورة لازم يكون من 1 إلى 114.", ephemeral=True)
        await ctx.defer()
        reciter_key = reciter if reciter in RECITER_PATH else RECITERS[0][0]
        vc = await self._join_voice(ctx)
        if vc is None:
            return
        warn = self._voice_stack_warning()
        if warn:
            await ctx.send(warn)
        p = self.get_player(ctx.guild, ctx.channel)
        p.queue.clear()
        p.loop_one = False
        p.quran_auto = bool(continuous)
        track = p.make_quran(reciter_key, surah, ctx.author.id)
        log_event(ctx.guild.id, "music", f"Quran {track.title} by {ctx.author}")
        await p.play_now(track)
        msg = f"📖 **{track.title}**\n🔊 من روم: **{vc.channel.name}**"
        msg += "\n🌙 ختمة تلقائية مفعّلة — بعد السورة يلاهي على اللي بعدها حتى سورة الناس." if continuous \
            else "\n⏭️ بعد السورة يوقف. عشان تتمة اكتب `/quran` مع تفعيل التتمة أو زر **سورة التالية**."
        await ctx.send(msg)

    @commands.hybrid_command(name="pause", guild_only=True, description="وقف مؤقت")
    async def pause(self, ctx: commands.Context):
        vc = ctx.guild.voice_client
        if vc and vc.is_playing():
            vc.pause()
            return await ctx.send("⏸️ وقفنا مؤقتاً — كمل بالأزرار أو `/resume`.")
        await ctx.send("ما شي شغال هسة.", ephemeral=True)

    @commands.hybrid_command(name="resume", guild_only=True, description="كمل التشغيل")
    async def resume(self, ctx: commands.Context):
        vc = ctx.guild.voice_client
        if vc and vc.is_paused():
            vc.resume()
            return await ctx.send("▶️ كملنا.")
        await ctx.send("ما شي موقف مؤقتاً.", ephemeral=True)

    @commands.hybrid_command(name="skip", guild_only=True, description="جايل للأغنية أو السورة اللي بعدها")
    async def skip(self, ctx: commands.Context):
        vc = ctx.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()):
            if vc.is_paused():
                vc.resume()
            p = self.players.get(ctx.guild.id)
            if p is not None:
                p._stopping = True
            vc.stop()
            return await ctx.send("⏭️ جاي التالي...")
        await ctx.send("ما شي شغال أطيّله.", ephemeral=True)

    @commands.hybrid_command(name="stop", guild_only=True, description="وقف كل شي وافضي القائمة")
    async def stop(self, ctx: commands.Context):
        p = self.players.get(ctx.guild.id)
        if p is None:
            return await ctx.send("ما شي شغال.", ephemeral=True)
        await p.destroy()
        log_event(ctx.guild.id, "music", f"Stopped by {ctx.author}")
        await ctx.send("⏹️ وقفنا كل شي وفضينا القائمة وطيرنا من الروم.")

    @commands.hybrid_command(name="leave", aliases=["disconnect"], guild_only=True,
                             description="طير البوت من الروم الصوتي")
    async def leave(self, ctx: commands.Context):
        p = self.players.get(ctx.guild.id)
        if p is not None:
            await p.destroy()
        else:
            vc = ctx.guild.voice_client
            if vc and vc.is_connected():
                await vc.disconnect(force=True)
        await ctx.send("👋 طلعت من الروم.")

    @commands.hybrid_command(name="volume", guild_only=True, description="غيّر مستوى صوت الموسيقى (0 إلى 200)")
    @app_commands.describe(percent="النسبة الجديدة من 0 إلى 200 (الافتراضي 60)")
    async def volume(self, ctx: commands.Context, percent: int):
        if percent < 0 or percent > 200:
            return await ctx.send("❗ النسبة لازم تكون بين 0 و 200.", ephemeral=True)
        p = self.players.get(ctx.guild.id)
        if p is None:
            return await ctx.send("ما شي شغال — شغل أغنية أو قرآن أول.", ephemeral=True)
        p.volume = percent / 100.0
        vc = p.voice
        if vc is not None and isinstance(vc.source, PCMVolumeTransformer):
            vc.source.volume = p.volume
        cfg = get_module_settings(ctx.guild.id, "music")
        cfg["default_volume"] = str(percent)
        save_module_settings(ctx.guild.id, "music", cfg)
        note = "\n⚠️ 0% يعني صمت تام — البوت بيطلع شغال بس ما تسمع شي!" if percent == 0 else ""
        await ctx.send(f"🔊 الصوت صار: {percent}%{note}")

    @commands.hybrid_command(name="loop", guild_only=True, description="كرر الأغنية أو التلاوة الحالية")
    async def loop(self, ctx: commands.Context):
        p = self.players.get(ctx.guild.id)
        if p is None or p.current is None:
            return await ctx.send("ما شي شغال.", ephemeral=True)
        p.loop_one = not p.loop_one
        state = "مفعّل ✅" if p.loop_one else "مطفّي"
        await ctx.send(f"🔁 التكرار صار: {state}")

    @commands.hybrid_command(name="queue", aliases=["q"], guild_only=True,
                             description="شوف قائمة التشغيل")
    async def queue(self, ctx: commands.Context):
        p = self.players.get(ctx.guild.id)
        if p is None or (p.current is None and not p.queue):
            return await ctx.send("القائمة فاضية — شغل شي من `/play` أو `/quran`.", ephemeral=True)
        emb = discord.Embed(title="📜 قائمة التشغيل", color=DEFAULT_EMBED_COLOR)
        if p.current is not None:
            emb.add_field(name="🎧 الآن", value=p.current.title[:120], inline=False)
        if p.queue:
            lines = []
            for i, t in enumerate(list(p.queue)[:10], 1):
                icon = "📖" if t.is_quran() else "🎵"
                lines.append(f"**{i}.** {icon} {t.title[:80]} {('(' + fmt_dur(t.duration) + ')') if t.duration else ''}")
            emb.description = "\n".join(lines)
            if len(p.queue) > 10:
                emb.set_footer(text=f"و {len(p.queue) - 10} عنصر ثانين...")
        else:
            emb.description = "ما في شي بالقائمة."
        await ctx.send(embed=emb)

    @commands.hybrid_command(name="nowplaying", aliases=["np"], guild_only=True,
                             description="أعد إظهار رسالة 'يعمل الآن' بأزرار التحكم")
    async def nowplaying(self, ctx: commands.Context):
        p = self.players.get(ctx.guild.id)
        if p is None or p.current is None:
            return await ctx.send("ما شي شغال هسة.", ephemeral=True)
        p.text_channel = ctx.channel
        p.now_msg = None
        await p._publish_now_playing()
        await ctx.send("✅ رسالة التحكم عادت للظهور فوق.", ephemeral=True)

    @commands.hybrid_command(name="audiocheck", aliases=["ac"], guild_only=True,
                             description="فحص شامل لنظام الصوت: davey و opus و ffmpeg و yt-dlp مع اختبار صوت حقيقي")
    async def audiocheck(self, ctx: commands.Context):
        """فحص كل مكوّنات الصوت ويعطي النتيجة بالعربي — يكشف سبب الصمت مباشرة."""
        await ctx.defer(ephemeral=True)
        loop = asyncio.get_running_loop()
        ok_all = True
        lines = []

        # 1) discord.py — نسخ 2.7+ فيها إصلاحات صوت رسمية
        if discord_version_tuple() >= (2, 7):
            lines.append(f"✅ **discord.py** {discord.__version__} — إصلاحات الصوت الرسمية موجودة")
        else:
            ok_all = False
            lines.append(f"⚠️ **discord.py** {discord.__version__} قديمة — النسخ 2.7 وأحدث فيها إصلاحات صوت رسمية.\n— شغل `START_24_7.bat` حتى يحدّثها")

        # 2) davey — التشفير الصوتي المطلوب من ديسكورد
        if DAVEY_OK:
            try:
                import davey as _d
                ver = getattr(_d, "__version__", "؟")
            except Exception:
                ver = "؟"
            if davey_incompatible():
                ok_all = False
                lines.append(f"⛔ **davey** نسخة `{ver}` — **غير متوافقة مع discord.py**: "
                             "البوت يرسل الصوت بس محد يسمع شي (مشكلة DAVE المشهورة #10557)!\n"
                             "— الحل: `py -m pip install \"davey>=0.1.6,<0.2.0\"` ثم أعد تشغيل البوت، "
                             "أو شغل `STOP_24_7.bat` بعدين `START_24_7.bat`")
            else:
                lines.append(f"✅ **davey** (تشفير صوت ديسكورد) إصدار {ver} — متوافقة")
        else:
            ok_all = False
            lines.append("⛔ **davey** مو مثبتة — بدونها ما يصير صوت خالص. الحل: `py -m pip install -U davey`")

        # 3) opus — بدونها البوت يوصل الروم بس الصمت تام
        try:
            ver = str(discord.opus.Encoder.get_opus_version())
            lines.append(f"✅ **opus** {ver} محمّلة")
        except Exception as exc:
            ok_all = False
            lines.append(f"⛔ **opus** ما انحمّلت ({str(exc)[:80]}) — عاللينكس: `sudo apt install libopus0`")

        # 4) ffmpeg
        exe = resolve_ffmpeg(force=True)
        if exe:
            try:
                proc = await loop.run_in_executor(None, lambda: subprocess.run(
                    [exe, "-version"], capture_output=True, timeout=15))
                fver = proc.stdout.decode(errors="replace").splitlines()[0][:90]
            except Exception:
                fver = "ffmpeg"
            lines.append(f"✅ **ffmpeg** يشتغل — `{fver}`")
        else:
            ok_all = False
            lines.append("⛔ **ffmpeg** مو موجود — الحل: `py -m pip install imageio-ffmpeg`")

        # 5) yt-dlp + مقارنة مع أحدث إصدار على PyPI
        if YTDLP_OK:
            from yt_dlp.version import __version__ as yv
            latest = ""
            try:
                import httpx
                r = await loop.run_in_executor(None, lambda: httpx.get(
                    "https://pypi.org/pypi/yt-dlp/json", timeout=8))
                latest = r.json().get("info", {}).get("version", "")
            except Exception:
                pass
            if latest and latest != yv:
                lines.append(f"⚠️ **yt-dlp** نسختك `{yv}` والأحدث `{latest}` — يوتيوب يكسر النسخ القديمة باستمرار.\n— شغل `START_24_7.bat` حتى يحدّثه")
            else:
                lines.append(f"✅ **yt-dlp** `{yv}` {'(أحدث نسخة)' if latest else ''}")
        else:
            ok_all = False
            lines.append("⛔ **yt-dlp** مو مثبتة — يوتيوب ما يشتغل بدونها. الحل: `py -m pip install -U yt-dlp`")

        # 6) اختبار سحب صوت حقيقي — قرآن من CDN مو محجوب
        if exe:
            try:
                proc = await loop.run_in_executor(None, lambda: subprocess.run(
                    [exe, "-hide_banner", "-loglevel", "error", "-reconnect", "1",
                     "-reconnect_streamed", "1", "-i", quran_url("maher", 1), "-t", "2",
                     "-f", "s16le", "-"], capture_output=True, timeout=30))
                got = len(proc.stdout)
                if got > 100000:
                    lines.append(f"✅ اختبار صوت حقيقي (2 ثانية قرآن): نزّل {got // 1024}KB — خط الصوت سليم")
                else:
                    ok_all = False
                    lines.append(f"⛔ اختبار الصوت الحقيقي رجع {got} بايت بس — فيه مشكلة بالنت على جهاز البوت")
            except Exception as exc:
                ok_all = False
                lines.append(f"⛔ اختبار الصوت الحقيقي فشل: `{str(exc)[:120]}`")

        # 7) اختبار يوتيوب الفعلي
        if YTDLP_OK:
            try:
                data = await asyncio.wait_for(loop.run_in_executor(
                    None, self._ydl_sync, "ytsearch:test song"), timeout=40)
                tracks = self._tracks_from(data, 0, limit=1)
                if tracks:
                    lines.append(f"✅ اختبار يوتيوب: انجحت وشگت معلومات **{tracks[0].title[:50]}**")
                else:
                    ok_all = False
                    lines.append("⚠️ يوتيوب رجع بدون نتائج — جرب لاحقاً أو حدّث yt-dlp")
            except Exception as exc:
                ok_all = False
                lines.append(f"⛔ يوتيوب رفض الاتصال: `{str(exc)[:160]}`\n— أغلب الوقت الحل: شغل `START_24_7.bat` لتحديث yt-dlp")

        # 8) حالة البوت الصوتية + مستوى الصوت
        vc = ctx.guild.voice_client
        if vc and vc.is_connected():
            state = "شغال" if vc.is_playing() else ("موقف مؤقتاً" if vc.is_paused() else "طاي بس بلا تشغيل")
            lines.append(f"🔊 البوت هسة داخل روم **{vc.channel.name}** — الحالة: {state}")
        else:
            lines.append("🔇 البوت مو داخل أي روم صوتي هسة")
        p = self.players.get(ctx.guild.id)
        if p is not None:
            lines.append(f"🎚️ مستوى الصوت المحفوظ للسيرفر: {p.fmt_volume()} — إذا 0% هذا سبب الصمت!")

        emb = discord.Embed(
            title="🩺 فحص نظام الصوت — النتيجة",
            description="\n".join(lines) if lines else "ما في شي منفحص.",
            color=0x2ECC71 if ok_all else 0xE74C3C)
        emb.set_footer(text="إذا كلشي ✅ والصوت بعد ما يوصل — شغل START_24_7.bat مرة ثانية حتى يحدّث discord.py و yt-dlp لآخر نسخة")
        await ctx.send(embed=emb, ephemeral=True)

    @commands.hybrid_command(name="fixvoice", aliases=["fv"], guild_only=True,
                             description="فحص وإصلاح مكتبات الصوت تلقائياً + إعادة تشغيل البوت نفسه")
    async def fixvoice(self, ctx: commands.Context):
        """فحص نسخ مكتبات الصوت (discord.py / davey / PyNaCl / yt-dlp / ffmpeg) وإصلاح
        أي نسخة خاطئة تلقائياً ثم إعادة تشغيل البوت نفسه — حتى لو شغال 24/7 بالخلفية.

        هاي الحل النهائي لمشكلة الصمت التام: الإصلاحات القديمة كانت تصحح النسخ على
        القرص بس، والبوت يظل شغال بالنسخة الغلط بالذاكرة (import discord يحمّل davey
        فوراً). هون نصلح ونعيد التشغيل بالعملية نفسها فالنسخ السليمة تنحمّل أكيد.
        """
        await ctx.defer(ephemeral=True)
        import xg_selfheal
        fixes = xg_selfheal.needs_fix()
        versions_now = xg_selfheal.stack_versions_line()
        if not fixes:
            await ctx.send(
                "✅ كل مكتبات الصوت سليمة على البوت هسة:\n"
                f"`{versions_now}`\n\n"
                "إذا الصوت بعد ما يوصل، جرب هدول بالترتيب:\n"
                "1️⃣ كلك يمين على البوت داخل الروم — تأكد إنو **ما عليه ميت** من الإدارة.\n"
                "2️⃣ صوت البوت عندك بالديسكورد مش صفر (كلك يمين على اسمه واختار صوت المستخدم).\n"
                "3️⃣ جرب `/audiocheck` — فحص شامل مع اختبار صوت حقيقي.", ephemeral=True)
            return
        lines = "\n".join(f"— {reason}" for _spec, reason in fixes)
        await ctx.send(
            f"🔧 لقيت {len(fixes)} مشكلة بمكتبات الصوت على جهاز البوت:\n{lines}\n\n"
            "⏳ جاري الإصلاح وإعادة تشغيل البوت تلقائياً — يرجع خلال ثواني بالنسخ السليمة. "
            "(ملحوظة: القوائم الموسيقية تنفضي بعد الإعادة — شغّل أغانيك من جديد).",
            ephemeral=True)
        await asyncio.sleep(2)
        xg_selfheal.audit_and_fix(from_command=True)
        # إذا وصلنا هون فالإصلاح انتهى بدون تغيير (pip فشل — نت مقطوع غالباً)
        still = xg_selfheal.needs_fix()
        if still:
            specs = " ".join(f'"{s}"' for s, _r in still)
            import sys as _sys
            py315 = (_sys.version_info >= (3, 15) and _sys.platform == "win32"
                     and _sys.maxsize > 2 ** 32)
            py315_note = (
                "\n\n⚠️ **جهاز البوت عليه بايثون 3.15** — مكتبة davey ما عندها نسخة جاهزة "
                "(wheel) لبايثون 3.15 ويندوز 64bit ولهاي سبب فشل التثبيت.\n"
                "الحل المضمون (5 دقايق):\n"
                "1️⃣ نزّل **Python 3.13** من https://www.python.org/downloads/release/python-3139/\n"
                "2️⃣ ثبته عادي (Windows installer 64-bit)\n"
                "3️⃣ شغل `STOP_24_7.bat` بعدين `START_24_7.bat` — البوت يختار 3.13 لحاله\n"
                "وراح تشوف بالشاشة `Using Python: py -3.13` والصوت يرجع.\n")
            await ctx.send(
                "❌ الإصلاح التلقائي ما نجح — غالباً النت على جهاز البوت ما يوصل PyPI "
                "أو pip فيه مشكلة.\nالإصلاح اليدوي من الكونسول **بنفس جهاز البوت**:\n"
                f"`py -m pip install {specs}`\n"
                "بعدها: `STOP_24_7.bat` بعدين `START_24_7.bat`."
                + (py315_note if py315 else ""), ephemeral=True)

    # ---------- الخروج التلقائي من الروم الفاضي ----------

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        guild = member.guild
        if member.id == self.bot.user.id:
            # البوت نفسه انطرد أو طلع — نظف المشغل
            if before.channel and after.channel is None:
                p = self.players.get(guild.id)
                if p is not None and p.voice is None:
                    await p.destroy(disconnect=False)
            return
        vc = guild.voice_client
        if vc is None or not vc.is_connected() or vc.channel is None:
            return
        p = self.players.get(guild.id)
        if p is None or p._dead:
            return
        humans = [m for m in vc.channel.members if m.id != self.bot.user.id]
        if humans:
            if p.leave_task is not None:
                p.leave_task.cancel()
                p.leave_task = None
            return
        if p.leave_task is None:
            p.leave_task = self.bot.loop.create_task(self._auto_leave(p))

    async def _auto_leave(self, p: GuildPlayer):
        try:
            await asyncio.sleep(180)
            vc = p.voice
            if vc is None or vc.channel is None:
                return
            humans = [m for m in vc.channel.members if m.id != self.bot.user.id]
            if not humans:
                await p.announce("😴 الروم صار فاضي — طلعت. عيد `/play` أو `/quran` لما تجون.")
                await p.destroy()
        except asyncio.CancelledError:
            pass
        except Exception:
            traceback.print_exc()


async def setup(bot):
    await bot.add_cog(MusicCog(bot))
