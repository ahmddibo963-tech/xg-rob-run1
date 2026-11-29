# -*- coding: utf-8 -*-
"""XG ROB RUN — نظام روم الأذكار.

شنو يسوي؟
- يسوي روم باسم "🕌・أذكار" بالسيرفر إذا ما موجودة (او يستخدم روم أذكار موجود).
- يرسل فيه ذكر أو دعاء من السنة والقرآن كل فترة تحددها (الافتراضي: كل ساعة).
- الروم مقفل للكتابة — بس البوت يرسل فيه، حتى تظل نظيفة ومتنساها.

الأوامر:
- /adhkar-room    : يسوي روم الأذكار ويختارها (او تحدد روم من عندك)
- /adhkar-interval: تغير الفترة بين كل ذكر (من 5 دقايق إلى 24 ساعة)
- /adhkar-now     : يرسل ذكر الحين للتجربة

الضبط كله موجود بعد بالداشبورد → نظام "روم الأذكار".
"""
import random
import time
import traceback
from collections import defaultdict, deque
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from xg_core import (DEFAULT_EMBED_COLOR, get_module_settings,
                     save_module_settings, log_event)

ADHKAR_CHANNEL_NAME = "🕌・أذكار"

# ---------------------------------------------------------------------------
# الأذكار — كلها من القرآن والسنة الصحيحة مع المصدر
# ---------------------------------------------------------------------------

ADHKAR = [
    ("سُبْحَانَ اللَّهِ وَبِحَمْدِهِ، سُبْحَانَ اللَّهِ الْعَظِيمِ",
     "رواه البخاري ومسلم — كلمتان خفيفتان على اللسان ثقيلتان في الميزان"),
    ("لَا إِلَهَ إِلَّا اللَّهُ وَحْدَهُ لَا شَرِيكَ لَهُ، لَهُ الْمُلْكُ وَلَهُ الْحَمْدُ، وَهُوَ عَلَى كُلِّ شَيْءٍ قَدِيرٌ",
     "رواه البخاري ومسلم — من قالها في يوم مائة مرة كانت له عدل عشر رقاب"),
    ("سُبْحَانَ اللَّهِ وَالْحَمْدُ لِلَّهِ وَلَا إِلَهَ إِلَّا اللَّهُ وَاللَّهُ أَكْبَرُ",
     "رواه مسلم — البقيات الصالحات"),
    ("لَا حَوْلَ وَلَا قُوَّةَ إِلَّا بِاللَّهِ",
     "رواه البخاري ومسلم — كنز من كنوز الجنة"),
    ("أَسْتَغْفِرُ اللَّهَ وَأَتُوبُ إِلَيْهِ",
     "رواه البخاري — كان النبي ﷺ يستغفر في اليوم أكثر من سبعين مرة"),
    ("اللَّهُمَّ صَلِّ وَسَلِّمْ عَلَى نَبِيِّنَا مُحَمَّدٍ",
     "رواه مسلم — من صلى عليّ صلاة صلى الله عليه بها عشرا"),
    ("سُبْحَانَ اللَّهِ وَبِحَمْدِهِ عَدَدَ خَلْقِهِ، وَرِضَا نَفْسِهِ، وَزِنَةَ عَرْشِهِ، وَمِدَادَ كَلِمَاتِهِ",
     "رواه مسلم — ثلاث كلمات أثقل في الميزان من ذكر الدهر"),
    ("لَا إِلَهَ إِلَّا أَنْتَ سُبْحَانَكَ إِنِّي كُنْتُ مِنَ الظَّالِمِينَ",
     "رواه الترمذي — دعوة يونس عليه السلام: ما دعا بها مسلم في شيء إلا استجاب الله له"),
    ("لَا إِلَهَ إِلَّا اللَّهُ الْعَظِيمُ الْحَلِيمُ، لَا إِلَهَ إِلَّا اللَّهُ رَبُّ الْعَرْشِ الْعَظِيمِ، لَا إِلَهَ إِلَّا اللَّهُ رَبُّ السَّمَاوَاتِ وَرَبُّ الْأَرْضِ وَرَبُّ الْعَرْشِ الْكَرِيمِ",
     "رواه البخاري ومسلم — دعاء الكرب"),
    ("اللَّهُمَّ أَنْتَ رَبِّي لَا إِلَهَ إِلَّا أَنْتَ، خَلَقْتَنِي وَأَنَا عَبْدُكَ، وَأَنَا عَلَى عَهْدِكَ وَوَعْدِكَ مَا اسْتَطَعْتُ، أَعُوذُ بِكَ مِنْ شَرِّ مَا صَنَعْتُ، أَبُوءُ لَكَ بِنِعْمَتِكَ عَلَيَّ وَأَبُوءُ بِذَنْبِي فَاغْفِرْ لِي فَإِنَّهُ لَا يَغْفِرُ الذُّنُوبَ إِلَّا أَنْتَ",
     "رواه البخاري — سيد الاستغفار"),
    ("اللَّهُمَّ إِنِّي أَعُوذُ بِكَ مِنَ الْكُفْرِ وَالْفَقْرِ، وَأَعُوذُ بِكَ مِنْ عَذَابِ الْقَبْرِ، لَا إِلَهَ إِلَّا أَنْتَ",
     "رواه أبو داود — تقال ثلاث مرات"),
    ("اللَّهُمَّ عَافِنِي فِي بَدَنِي، اللَّهُمَّ عَافِنِي فِي سَمْعِي، اللَّهُمَّ عَافِنِي فِي بَصَرِي، لَا إِلَهَ إِلَّا أَنْتَ",
     "رواه أبو داود — تقال ثلاث مرات"),
    ("اللَّهُمَّ أَنْتَ السَّلَامُ وَمِنْكَ السَّلَامُ تَبَارَكْتَ يَا ذَا الْجَلَالِ وَالْإِكْرَامِ",
     "رواه مسلم"),
    ("الْحَمْدُ لِلَّهِ حَمْدًا كَثِيرًا طَيِّبًا مُبَارَكًا فِيهِ",
     "رواه مسلم — تطمر الجبال"),
    ("اللَّهُ أَكْبَرُ كَبِيرًا، وَالْحَمْدُ لِلَّهِ كَثِيرًا، وَسُبْحَانَ اللَّهِ بُكْرَةً وَأَصِيلًا",
     "رواه أبو داود"),
    ("اللَّهُمَّ إِنِّي أَسْأَلُكَ الْعَافِيَةَ فِي الدُّنْيَا وَالْآخِرَةِ، اللَّهُمَّ إِنِّي أَسْأَلُكَ الْعَفْوَ وَالْعَافِيَةَ فِي دِينِي وَدُنْيَايَ وَأَهْلِي وَمَالِي",
     "رواه أبو داود"),
    ("اللَّهُمَّ أَعِنِّي عَلَى ذِكْرِكَ وَشُكْرِكَ وَحُسْنِ عِبَادَتِكَ",
     "رواه أبو داود — وصية النبي ﷺ لمعاذ رضي الله عنه"),
    ("اللَّهُمَّ إِنِّي أَسْأَلُكَ الْهُدَى وَالتُّقَى وَالْعَفَافَ وَالْغِنَى",
     "رواه مسلم"),
    ("اللَّهُمَّ اهْدِنِي وَسَدِّدْنِي",
     "رواه مسلم — ادعُ بالهدى والسداد"),
    ("اللَّهُمَّ إِنِّي أَعُوذُ بِكَ مِنْ زَوَالِ نِعْمَتِكَ، وَتَحَوُّلِ عَافِيَتِكَ، وَفُجَاءَةِ نِقْمَتِكَ، وَجَمِيعِ سَخَطِكَ",
     "رواه مسلم"),
    ("رَضِيتُ بِاللَّهِ رَبًّا، وَبِالْإِسْلَامِ دِينًا، وَبِمُحَمَّدٍ ﷺ رَسُولًا",
     "رواه أبو داود — من قالها ثلاثاً كان حقا على الله أن يرضيه يوم القيامة"),
    ("بِسْمِ اللَّهِ الَّذِي لَا يَضُرُّ مَعَ اسْمِهِ شَيْءٌ فِي الْأَرْضِ وَلَا فِي السَّمَاءِ وَهُوَ السَّمِيعُ الْعَلِيمُ",
     "رواه أبو داود والترمذي — من قالها ثلاثاً لم يضره شيء"),
    ("أَعُوذُ بِكَلِمَاتِ اللَّهِ التَّامَّاتِ مِنْ شَرِّ مَا خَلَقَ",
     "رواه مسلم — حِصن لا يضره شيء"),
    ("يَا حَيُّ يَا قَيُّومُ بِرَحْمَتِكَ أَسْتَغِيثُ، أَصْلِحْ لِي شَأْنِي كُلَّهُ وَلَا تَكِلْنِي إِلَى نَفْسِي طَرْفَةَ عَيْنٍ",
     "رواه النسائي بإسناد صحيح"),
    ("أَصْبَحْنَا وَأَصْبَحَ الْمُلْكُ لِلَّهِ، وَالْحَمْدُ لِلَّهِ، لَا إِلَهَ إِلَّا اللَّهُ وَحْدَهُ لَا شَرِيكَ لَهُ، لَهُ الْمُلْكُ وَلَهُ الْحَمْدُ وَهُوَ عَلَى كُلِّ شَيْءٍ قَدِيرٌ",
     "رواه مسلم — من أذكار الصباح والمساء"),
    ("اللَّهُمَّ بِكَ أَصْبَحْنَا وَبِكَ أَمْسَيْنَا، وَبِكَ نَحْيَا وَبِكَ نَمُوتُ، وَإِلَيْكَ النُّشُورُ",
     "رواه الترمذي — من أذكار الصباح والمساء"),
    ("اللَّهُمَّ إِنِّي أَعُوذُ بِكَ مِنَ الْعَجْزِ وَالْكَسَلِ وَالْجُبْنِ وَالْهَرَمِ وَالْبُخْلِ، وَأَعُوذُ بِكَ مِنْ عَذَابِ الْقَبْرِ وَفِتْنَةِ الْمَحْيَا وَالْمَمَاتِ",
     "رواه مسلم"),
    ("اللَّهُمَّ إِنِّي أَسْأَلُكَ عِلْمًا نَافِعًا، وَرِزْقًا طَيِّبًا، وَعَمَلًا مُتَقَبَّلًا",
     "رواه ابن ماجه — يقال إذا أصبح"),
    ("اللَّهُمَّ إِنِّي أَعُوذُ بِكَ مِنَ الْهَمِّ وَالْحَزَنِ، وَالْعَجْزِ وَالْكَسَلِ، وَالْبُخْلِ وَالْجُبْنِ، وَضَلَعِ الدَّيْنِ، وَغَلَبَةِ الرِّجَالِ",
     "رواه البخاري"),
    ("اللَّهُمَّ لَكَ الْحَمْدُ أَنْتَ نُورُ السَّمَاوَاتِ وَالْأَرْضِ وَمَنْ فِيهِنَّ، وَلَكَ الْحَمْدُ أَنْتَ حَافِظُ السَّمَاوَاتِ وَالْأَرْضِ وَمَنْ فِيهِنَّ",
     "رواه مسلم — من أذكار الصباح والمساء"),
    ("اللَّهُمَّ صَلِّ عَلَى مُحَمَّدٍ وَعَلَى آلِ مُحَمَّدٍ، كَمَا صَلَّيْتَ عَلَى إِبْرَاهِيمَ وَعَلَى آلِ إِبْرَاهِيمَ، إِنَّكَ حَمِيدٌ مَجِيدٌ",
     "رواه البخاري — الصلاة الإبراهيمية"),
    ("حَسْبُنَا اللَّهُ وَنِعْمَ الْوَكِيلُ",
     "قوله تعالى في آل عمران 173 — ورواه مسلم عن أم سلمة"),
    ("مَنْ قَالَ: سُبْحَانَ اللَّهِ وَبِحَمْدِهِ، فِي يَوْمٍ مِائَةَ مَرَّةٍ، حُطَّتْ خَطَايَاهُ وَلَوْ كَانَتْ مِثْلَ زَبَدِ الْبَحْرِ",
     "رواه البخاري"),
    ("مَنْ قَالَ: سُبْحَانَ اللَّهِ، وَالْحَمْدُ لِلَّهِ، وَلَا إِلَهَ إِلَّا اللَّهُ، وَاللَّهُ أَكْبَرُ، فِي يَوْمٍ مِائَةَ مَرَّةٍ، كُتِبَتْ لَهُ، وَلَمْ يُقَالَ لَهُ بِأَفْضَلَ مِنْهَا سِوَى مَنْ عَمِلَ مِثْلَهُ",
     "رواه مسلم"),
    ("رَبَّنَا آتِنَا فِي الدُّنْيَا حَسَنَةً وَفِي الْآخِرَةِ حَسَنَةً وَقِنَا عَذَابَ النَّارِ",
     "قرآن الكريم — البقرة 201"),
    ("رَبَّنَا لَا تُزِغْ قُلُوبَنَا بَعْدَ إِذْ هَدَيْتَنَا وَهَبْ لَنَا مِنْ لَدُنْكَ رَحْمَةً إِنَّكَ أَنْتَ الْوَهَّابُ",
     "قرآن الكريم — آل عمران 8"),
    ("رَبِّ اشْرَحْ لِي صَدْرِي وَيَسِّرْ لِي أَمْرِي",
     "قرآن الكريم — طه 25-26"),
    ("رَبَّنَا هَبْ لَنَا مِنْ أَزْوَاجِنَا وَذُرِّيَّاتِنَا قُرَّةَ أَعْيُنٍ وَاجْعَلْنَا لِلْمُتَّقِينَ إِمَامًا",
     "قرآن الكريم — الفرقان 74"),
    ("وَمَا تَوْفِيقِي إِلَّا بِاللَّهِ عَلَيْهِ تَوَكَّلْتُ وَإِلَيْهِ أُنِيبُ",
     "قرآن الكريم — هود 88"),
    ("أَسْتَغْفِرُ اللَّهَ الْعَظِيمَ الَّذِي لَا إِلَهَ إِلَّا هُوَ الْحَيُّ الْقَيُّومُ وَأَتُوبُ إِلَيْهِ",
     "من قالها إذ أذقته المصيبة أو أذنبته ذنباً واتوب إليه غفر لها — رواه أبو داود"),
]

ADHKAR_CATEGORY_HINTS = ("الشات العام", "المجتمع", "المقر")


def build_adhkar_embed(text: str, source: str) -> discord.Embed:
    emb = discord.Embed(title="🕌 ذكر من روم الأذكار",
                        description=text, color=DEFAULT_EMBED_COLOR)
    if source:
        emb.add_field(name="المصدر", value=source, inline=False)
    emb.set_footer(text="XG ROB RUN — لا تنسَ ذكر الله 🌙")
    return emb


# ---------------------------------------------------------------------------
# النص الكبير — ديسكورد ما يدعم تغيير حجم الخط بالرسائل العادية، بس يدعم
# عناوين ماركداون (# نص كبير جداً / ## نص كبير / -# نص ثانوي صغير).
# فنرسل الذكر نفسه كعنوان كبير بدل نص الـ embed الصغير.
# ---------------------------------------------------------------------------

# أقصى طول لكل سطر عنوان — ديسكورد يحسم العناوين الطويلة، فنقسم النص
# لأسطر قصيرة عند حدود الكلمات حتى يظل كل سطر عنوان كبير يعرض صح.
HEADING_CHUNK = 85


def _split_big_lines(text: str):
    """يقسم النص لأسطر بحيث كل سطر ≤ HEADING_CHUNK حرف (يقطع عند حدود الكلمات)."""
    words = text.split()
    lines = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if len(cand) > HEADING_CHUNK and cur:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines or [""]


def build_big_adhkar_message(text: str, source: str) -> str:
    """يرجع رسالة النص الكبير:
    - الذكر القصير (سطر واحد) كعنوان # الأكبر.
    - الذكر الطويل يتقسم لأسطر عناوين ## كبيرة (أوضح بزمن النص العادي بزمان).
    - المصدر سطر عادي تحت، والتوقيع نص ثانوي صغير (-#).
    """
    lines = _split_big_lines(text)
    if len(lines) == 1:
        big = f"# {lines[0]}"
    else:
        big = "\n".join(f"## {ln}" for ln in lines)
    parts = [big]
    if source:
        parts.append(f"📖 {source}")
    parts.append("-# XG ROB RUN — لا تنسَ ذكر الله 🌙")
    return "\n".join(parts)


class AdhkarCog(commands.Cog):
    """روم الأذكار — يرسل ذكر تلقائي كل فترة بالسيرفر."""

    def __init__(self, bot):
        self.bot = bot
        self._next_send = {}     # guild_id -> time.monotonic() التاريخ القادم للإرسال
        self._recent = defaultdict(lambda: deque(maxlen=10))  # آخر الأذكار المرسلة لكل سيرفر

    # ---------- أدوات ----------

    @staticmethod
    def _interval_seconds(cfg) -> int:
        """الفترة بين الأذكار بالثواني — من الإعدادات، بين 5 دقايق و 24 ساعة."""
        try:
            m = int(str(cfg.get("interval_minutes", "60")).strip() or 60)
        except (ValueError, TypeError):
            m = 60
        m = max(5, min(1440, m))
        return m * 60

    def _pick(self, gid: int):
        """يختار ذكر عشوائي بدون تكرار سريع (يتجاهل آخر 10 أذكار بالسيرفر)."""
        rec = self._recent[gid]
        for _ in range(20):
            i = random.randrange(len(ADHKAR))
            if i not in rec:
                rec.append(i)
                return ADHKAR[i]
        i = random.randrange(len(ADHKAR))
        rec.append(i)
        return ADHKAR[i]

    def _find_channel(self, guild, cfg):
        """يحاول بكل الطرق يلقى روم الأذكار: المحفوظة ← اسم فيه أذكار ← يصفي القوائم."""
        cid = str(cfg.get("channel_id", "")).strip()
        if cid.isdigit():
            ch = guild.get_channel(int(cid))
            if isinstance(ch, discord.TextChannel):
                return ch
        for ch in guild.text_channels:
            if "أذكار" in ch.name:
                return ch
        return None

    async def _ensure_channel(self, guild):
        """يسوي روم الأذكار ويحفظها بالإعدادات — الروم مقفلة للكتابة حتى تظل نظيفة."""
        cat = None
        for c in guild.categories:
            if any(h in c.name for h in ADHKAR_CATEGORY_HINTS):
                cat = c
                break
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(
                view_channel=True, send_messages=False, add_reactions=True),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, embed_links=True),
        }
        try:
            ch = await guild.create_text_channel(
                ADHKAR_CHANNEL_NAME, overwrites=overwrites, category=cat,
                topic="أذكار وأدعية من القرآن والسنة يرسلها البوت تلقائياً 🕌",
                reason="XG ROB RUN: إنشاء روم الأذكار")
        except (discord.Forbidden, discord.HTTPException) as exc:
            print(f"[XG Adhkar] تعذر إنشاء روم الأذكار بـ {guild.name}: {exc}")
            return None
        try:
            cfg = get_module_settings(guild.id, "adhkar")
            cfg["channel_id"] = str(ch.id)
            save_module_settings(guild.id, "adhkar", cfg)
        except Exception:
            traceback.print_exc()
        log_event(guild.id, "adhkar", f"انشأت روم الأذكار #{ch.name}")
        return ch

    def build_embed(self, gid: int) -> discord.Embed:
        text, source = self._pick(gid)
        return build_adhkar_embed(text, source)

    def build_message(self, gid: int) -> str:
        """رسالة الذكر بالنص الكبير — تنرسل بمحتوى الرسالة مباشرة بدل الـ embed."""
        text, source = self._pick(gid)
        return build_big_adhkar_message(text, source)

    # ---------- التشغيل الدوري ----------

    async def cog_load(self):
        self.adhkar_tick.start()

    def cog_unload(self):
        self.adhkar_tick.cancel()

    @tasks.loop(minutes=1)
    async def adhkar_tick(self):
        """كل دقيقة: يشيك على كل سيرفر — إذا وصل وقت ذكره يرسل."""
        try:
            await self.bot.wait_until_ready()
        except Exception:
            return
        now = time.monotonic()
        for guild in list(self.bot.guilds):
            try:
                cfg = get_module_settings(guild.id, "adhkar")
            except Exception:
                continue  # السيرفر ما بعد انسجل بقاعدة البيانات — الدورة الجاية
            if str(cfg.get("enabled", "on")) != "on":
                continue
            nxt = self._next_send.get(guild.id)
            if nxt is None:
                # أول مرة نشوف السيرفر بعد التشغيل — ندي نوم قصير حتى ما نرسل بجحيم الإقلاع
                self._next_send[guild.id] = now + 90
                continue
            if now < nxt:
                continue
            self._next_send[guild.id] = now + self._interval_seconds(cfg)
            ch = self._find_channel(guild, cfg)
            if ch is None:
                ch = await self._ensure_channel(guild)
                if ch is None:
                    continue
            try:
                await ch.send(self.build_message(guild.id))
                log_event(guild.id, "adhkar", "ذكر تلقائي انرسل بروم الأذكار")
            except discord.Forbidden:
                print(f"[XG Adhkar] ما عندي صلاحية إرسال بروم الأذكار بـ {guild.name}")
            except discord.HTTPException as exc:
                print(f"[XG Adhkar] فشل إرسال الذكر بـ {guild.name}: {exc}")

    @adhkar_tick.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()

    # ---------- الأوامر ----------

    async def _admin_ok(self, ctx) -> bool:
        perms = getattr(ctx.author, "guild_permissions", None)
        if perms is not None and (perms.administrator or perms.manage_guild):
            return True
        try:
            await ctx.send("⛔ هاي الأوامر للإدارة بس — تحتاج صلاحية **إدارة السيرفر**.",
                           ephemeral=True)
        except discord.HTTPException:
            pass
        return False

    def _set_cfg(self, guild, **updates):
        cfg = get_module_settings(guild.id, "adhkar")
        cfg.update({k: str(v) for k, v in updates.items()})
        save_module_settings(guild.id, "adhkar", cfg)
        return cfg

    @commands.hybrid_command(name="adhkar-room", guild_only=True,
                             description="يسوي روم الأذكار ويبلش يرسل الأذكار فيها تلقائياً")
    @app_commands.describe(channel="الروم اللي تبي الأذكار توصلها — اتركها فاضية حتى يسوي البوت روم 🕌 لحاله")
    @app_commands.default_permissions(manage_guild=True)
    async def adhkar_room(self, ctx: commands.Context,
                          channel: Optional[discord.TextChannel] = None):
        if not await self._admin_ok(ctx):
            return
        if channel is None:
            cfg = get_module_settings(ctx.guild.id, "adhkar")
            channel = self._find_channel(ctx.guild, cfg) or await self._ensure_channel(ctx.guild)
        if channel is None:
            return await ctx.send("❌ ما قدرت أسوي روم الأذكار — تحتاج البوت صلاحية **إدارة الرومات**.",
                                  ephemeral=True)
        self._set_cfg(ctx.guild, channel_id=channel.id, enabled="on")
        self._next_send[ctx.guild.id] = time.monotonic() + 60
        emb = build_adhkar_embed(*ADHKAR[0])
        emb.title = "🕌 روم الأذكار جاهزة"
        emb.description = (f"أذكار السيرفر راح توصل بروم **#{channel.name}** كل فترة.\n"
                           "⏱️ الفترة الافتراضية: كل ساعة — غيرها بـ `/adhkar-interval`.\n"
                           "🧪 تجربة الحين: استخدم `/adhkar-now`.")
        emb.clear_fields()
        emb.set_footer(text="XG ROB RUN — روّق السيرفر بذكر الله 🌙")
        await ctx.send(embed=emb)
        log_event(ctx.guild.id, "adhkar", f"روم الأذكار انضبطت: #{channel.name} بواسطة {ctx.author}")

    @commands.hybrid_command(name="adhkar-interval", guild_only=True,
                             description="غير الفترة بين كل ذكر واللي بعده")
    @app_commands.describe(minutes="كل كم دقيقة يرسل ذكر — من 5 دقايق إلى 1440 (24 ساعة)")
    @app_commands.default_permissions(manage_guild=True)
    async def adhkar_interval(self, ctx: commands.Context, minutes: int):
        if not await self._admin_ok(ctx):
            return
        if minutes < 5 or minutes > 1440:
            return await ctx.send("❗ الفترة لازم تكون بين **5 دقايق** و **1440 دقيقة (24 ساعة)**.", ephemeral=True)
        self._set_cfg(ctx.guild, interval_minutes=minutes)
        self._next_send[ctx.guild.id] = time.monotonic() + minutes * 60
        await ctx.send(f"⏱️ تمام — من هسة روم الأذكار بترسل ذكر كل **{minutes} دقيقة** إن شاء الله.")
        log_event(ctx.guild.id, "adhkar", f"فترة الأذكار صارت {minutes} دقيقة بواسطة {ctx.author}")

    @commands.hybrid_command(name="adhkar-now", guild_only=True,
                             description="يرسل ذكر الحين بروم الأذكار للتجربة")
    async def adhkar_now(self, ctx: commands.Context):
        cfg = get_module_settings(ctx.guild.id, "adhkar")
        ch = self._find_channel(ctx.guild, cfg)
        if ch is None:
            return await ctx.send("🤷 ما لقيت روم أذكار — شغّل `/adhkar-room` أول حتى يسويها البوت.",
                                  ephemeral=True)
        try:
            await ch.send(self.build_message(ctx.guild.id))
        except discord.Forbidden:
            return await ctx.send("⛔ ما عندي صلاحية الإرسال بهذي الروم — شيك صلاحيات البوت.",
                                  ephemeral=True)
        await ctx.send(f"✅ انرسل ذكر بروم **#{ch.name}** — رو شوفه.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(AdhkarCog(bot))
