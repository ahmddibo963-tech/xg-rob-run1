# -*- coding: utf-8 -*-
"""XG ROB RUN — دعم اللغتين العربية والإنجليزية للبوت والداشبورد.

- الداشبورد: النص العربي هو المفتاح، والإنجليزية من القاموس EN. أي نص ليس في القاموس
  يبقى بالعربية (لا تظهر خانات فارغة أبداً).
- البوت: كل رسالة تُكتب باللغتين معاً عبر bot_text(guild_id, "عربي", "English")
  وتُختار حسب إعداد "لغة ردود البوت" في السيرفر.
"""
from __future__ import annotations

from xg_core import guild_language

AR = "ar"
EN_LANG = "en"

LANGUAGES = ((AR, "العربية"), (EN_LANG, "English"))

# ---------------------------------------------------------------------------
# قاموس الداشبورد: النص العربي ← English
# ---------------------------------------------------------------------------
EN = {
 # أسماء الأنظمة
 "الأوامر العامة": "General Commands",
 "الترحيب والمغادرة": "Welcome & Goodbye",
 "الرتب التلقائية": "Auto Roles",
 "الرتب الذاتية": "Self Assign Roles",
 "نظام الألوان": "Colors System",
 "رتب التفاعلات": "Reaction Roles",
 "نظام المستويات": "Leveling System",
 "الرد التلقائي على روابط TMP": "TMP Link Auto Responder",
 "نظام السجلات": "Logs System",
 "الإشراف والتحذيرات": "Moderation & Warnings",
 "المراقبة التلقائية AutoMod": "AutoMod",
 "الحماية من الغارات": "Anti-Raid",
 "الحماية والأمان Anti-Nuke": "Anti-Nuke Protection",
 "نظام التذاكر": "Tickets",
 "الاقتراحات": "Suggestions",
 "المسابقات": "Giveaways",
 "الأوامر المخصصة": "Custom Commands",
 "منشئ الرسائل المنسقة": "Embed Builder",
 "حماية رتب VIP": "VIP Protection",
 "قناة درجة الحرارة": "Temperature Channel",
 "إنشاء السيرفر Setup": "Server Setup",
 "إعدادات السيرفر": "Server Settings",
 "الجودة والألوان": "Quality",
 "سجل لوحة التحكم": "Control Panel Logs",
 "بث Twitch": "Twitch",
 "بث YouTube": "YouTube",
 "بث Kick": "Kick",
 # الفئات
 "الأوامر والرسائل": "Commands & Messages",
 "عام": "General",
 "الرتب والأعضاء": "Roles & Members",
 "الحماية والإشراف": "Protection & Moderation",
 "السجلات": "Logs",
 "التفاعل والمجتمع": "Community",
 "البث والتكاملات": "Streams & Integrations",
 # حالات عامة
 "مفعّل": "Enabled",
 "متوقف": "Disabled",
 "فعّال": "Active",
 "غير متصل": "Offline",
 "نعم": "Yes",
 "لا": "No",
}


def tr(lang, arabic, english=None):
    """نص الداشبورد حسب اللغة: العربي كما هو، والإنجليزي من القاموس أو من البديل المعطى."""
    if lang == EN_LANG:
        if english:
            return english
        return EN.get(arabic, arabic)
    return arabic


def pick(lang, arabic, english):
    """يختار نصاً من زوج جاهز (عربي/إنجليزي)."""
    return english if lang == EN_LANG else arabic


def bot_text(guild_id, arabic, english):
    """رسالة البوت حسب لغة السيرفر (server_settings.language)."""
    try:
        return english if guild_language(guild_id) == EN_LANG else arabic
    except Exception:
        return arabic


def normalize_lang(raw, default=AR) -> str:
    return EN_LANG if str(raw or "").strip().lower().startswith("en") else AR


def missing_translations(texts):
    """النصوص العربية التي ليس لها ترجمة إنجليزية — لفحص اكتمال القاموس."""
    return sorted({t for t in texts if t and t not in EN})
