# -*- coding: utf-8 -*-
"""XG ROB RUN — Server setup system (النسخة العربية الكاملة).

يوفر:
- /setup            : بناء ديسكورد عربي كامل — فئات وروومات نصية وصوتية ورتب وسجلات
                      مربوطة تلقائياً بأنظمة البوت + نشر القوانين والمعلومات
- /setup clean=True : نفس البناء مع حذف كل الفئات والرومات القديمة غير العربية
                      (بعد تأكيد المالك ونسخة احتياطية تلقائية)
- /setup-restart    : إعادة بناء السيرفر من الرومات التي أنشأها البوت سابقاً
- /setup-backup     : حفظ نسخة احتياطية JSON من هيكل السيرفر والإعدادات
- /setup-restore    : استعادة الهيكل والإعدادات من نسخة احتياطية
- /wipe             : تفريغ السيرفر بالكامل — حذف كل الرومات (نصية/صوتية/فئات)
                      وكل الرتب القابلة للحذف حتى يعيد المالك بناء الكوميونتي من جديد
                      (نسخة احتياطية تلقائية + تأكيد + روم "العام" للتقرير النهائي)
- الداشبورد         : حذف انتقائي بالأزرار — رومات صوتية أو رومات كتابية أو فئات فاضية
                      أو رتب، حسب اختيار المالك (wipe_selective + selective_counts)
"""
import asyncio
import json
import os
import time
import traceback
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from xg_core import (
    GAMES, GAME_EMOJI, GAME_ROLE_NAMES, SETUP_TEMPLATES, MODULE_TITLE_AR,
    get_module_settings, save_module_settings, log_event, db, quality_color,
    DEFAULT_EMBED_COLOR,
)
from xg_roles import GameView, build_self_roles_panel, build_colors_panel

BACKUP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups")

# ---------------------------------------------------------------------------
# Permission presets
# ---------------------------------------------------------------------------

def P(**flags):
    return discord.Permissions(**flags)

OWNER_PERMS = P(manage_guild=True, manage_roles=True, manage_channels=True, manage_webhooks=True,
                manage_messages=True, manage_threads=True, kick_members=True, ban_members=True,
                moderate_members=True, view_audit_log=True, manage_nicknames=True,
                move_members=True, mute_members=True, deafen_members=True)
ADMIN_PERMS = P(manage_channels=True, manage_messages=True, kick_members=True, ban_members=True,
                moderate_members=True, view_audit_log=True, manage_nicknames=True,
                move_members=True, mute_members=True)
MOD_PERMS = P(manage_messages=True, moderate_members=True, view_audit_log=True,
              move_members=True, mute_members=True)
BOT_PERMS = P(view_channel=True, send_messages=True, read_message_history=True,
              embed_links=True, attach_files=True)
MEMBER_PERMS = P(view_channel=True, send_messages=True, read_message_history=True, connect=True,
                 speak=True, add_reactions=True, attach_files=True, embed_links=True,
                 use_external_emojis=True, create_public_threads=True, send_messages_in_threads=True)
RESTRICTED_PERMS = P(view_channel=True, read_message_history=True, connect=True)
MUTE_PERMS = P(view_channel=True, read_message_history=True, connect=True, send_messages=False,
               speak=False, add_reactions=False, attach_files=False, embed_links=False,
               stream=False, create_public_threads=False, send_messages_in_threads=False)
VOICE_ALLOW = dict(view_channel=True, connect=True, speak=True, read_message_history=True)
VOICE_DENY = dict(view_channel=False, connect=False)

# الاسم العربي لكل لعبة (يُستخدم بأسماء رومات شات الألعاب)
GAME_AR = {
    "Roblox": "روبلوكس", "Minecraft": "ماينكرافت", "Fortnite": "فورتنايت",
    "FiveM": "فايف-ام", "GTA V": "جي-تي-اي", "Steam": "ستيم",
    "Valorant": "فالورانت", "PUBG": "ببجي", "Call of Duty": "كول-اوف-ديوتي",
    "CS2": "سي-اس-2", "Among Us": "امونق-اس", "EA SPORTS FC": "فيفا",
}

TEMPLATE_CHOICES = [app_commands.Choice(name=f"{v}", value=k) for k, v in SETUP_TEMPLATES.items()]

# كل قالب: رتب (اسم، لون، صلاحيات، hoist) ثم تصنيفات وقنوات — كل الرومات بالعربي
TEMPLATES = {
    "gaming": {
        "label": "القيمنق الكامل عربي",
        "roles": [
            ("👑 المالك", 0xF1C40F, OWNER_PERMS, True),
            ("⚜️ نائب المالك", 0xE67E22, ADMIN_PERMS, True),
            ("🛡️ أدمن", 0xE74C3C, ADMIN_PERMS, True),
            ("🔨 مشرف", 0x3498DB, MOD_PERMS, True),
            ("🤖 البوتات", 0x95A5A6, BOT_PERMS, False),
            ("💎 مميز VIP", 0x9B59B6, MEMBER_PERMS, False),
            ("🎮 قيمر", 0x2ECC71, MEMBER_PERMS, False),
            ("🟢 عضو", 0x1ABC9C, MEMBER_PERMS, False),
            ("🔇 مكتوم", 0x992D22, MUTE_PERMS, False),
            ("🆕 عضو جديد", 0x7F8C8D, RESTRICTED_PERMS, False),
        ] + [(GAME_ROLE_NAMES[g], 0x5865F2, MEMBER_PERMS, False) for g in GAMES],
        "staff_names": ["👑 المالك", "⚜️ نائب المالك", "🛡️ أدمن", "🔨 مشرف"],
        "admin_names": ["👑 المالك", "⚜️ نائب المالك", "🛡️ أدمن"],
        "member_role": "🟢 عضو",
        "categories": [
            ("🏠・البداية", "public", [
                ("📜・قوانين-السيرفر", "text", "readonly"),
                ("ℹ️・معلومات-السيرفر", "text", "readonly"),
                ("📢・إعلانات-السيرفر", "text", "readonly"),
                ("🎉・الترحيب", "text", "readonly"),
                ("👋・الوداع", "text", "readonly"),
                ("🤝・تعارف-وضيفات", "text", "public"),
                ("🎭・لوحة-الرتب", "text", "public"),
            ]),
            ("💬・الشات العام", "public", [
                ("💬・الشات-العام", "text", "public"),
                ("📸・صور-وفديوهات", "text", "public"),
                ("😂・نكت-وميمز", "text", "public"),
                ("🤖・أوامر-البوت", "text", "public"),
                ("🕌・أذكار-والدعاء", "text", "public"),
            ]),
            ("🎮・القيمنق", "public", [
                ("🎮・شات-القيمنق", "text", "public"),
                ("🎬・كليبات-ومقاطع", "text", "public"),
                ("👥・دورك-على-فريق", "text", "public"),
                ("🏆・إنجازات-اللاعبين", "text", "public"),
            ] + [(f"{GAME_EMOJI[g]}・شات-{GAME_AR.get(g, g)}", "text", "public") for g in GAMES]),
            ("🎁・الفعاليات", "public", [
                ("🎁・هدايا-السيرفر", "text", "public"),
                ("🎉・فعاليات-ومسابقات", "text", "public"),
                ("📣・تنبيهات-البث", "text", "public"),
            ]),
            ("📊・الاقتراحات", "public", [
                ("💡・اقتراحات-السيرفر", "text", "public"),
                ("🚨・شكاوى-الأعضاء", "text", "public"),
                ("⭐・نجوم-السيرفر", "text", "public"),
            ]),
            ("🎫・التذاكر والدعم", "public", [
                ("🎫・التقديم-والدعم", "text", "public"),
            ]),
            ("🛡️・الإدارة", "staff", [
                ("🧠・شات-الإدارة", "text", "staff"),
                ("📋・قرارات-الإدارة", "text", "staff"),
            ]),
            ("📑・السجلات", "logs", [
                ("🧾・سجل-الإشراف", "text", "admin"),
                ("🚨・سجل-الأمان", "text", "admin"),
                ("🎫・سجل-التذاكر", "text", "admin"),
                ("💬・سجل-الرسائل", "text", "admin"),
                ("🚪・سجل-الدخول-والخروج", "text", "admin"),
                ("🎙️・سجل-الصوت", "text", "admin"),
                ("📊・سجل-الرتب-والرومات", "text", "admin"),
                ("⛔・سجل-الحظر-والطرد", "text", "admin"),
            ]),
            ("🔊・رومات الصوت", "public", [
                ("🔊・اللوبي", "voice", "public"),
                ("🎮 روم قيمنق ١", "voice", "public"),
                ("🎮 روم قيمنق ٢", "voice", "public"),
                ("🎮 روم قيمنق ٣", "voice", "public"),
                ("🎲 روم الروبلوكس", "voice", "role:" + GAME_ROLE_NAMES["Roblox"]),
                ("🎵 روم الموسيقى", "voice", "public"),
                ("☕ جلسة هدوء ١", "voice", "public"),
                ("☕ جلسة هدوء ٢", "voice", "public"),
                ("📺 روم البث", "voice", "public"),
                ("🌡️ درجة الحرارة", "voice", "public"),
                ("😴 روم الاف-كي", "voice", "public"),
            ]),
            ("🔒・رومات الإدارة", "staff", [
                ("👮 اجتماع الإدارة", "voice", "admin"),
                ("🎧 استراحة الإدارة", "voice", "staff"),
                ("🎫 روم الدعم الصوتي", "voice", "staff"),
            ]),
        ],
        "game_panel": "🎭・لوحة-الرتب",
    },
    "roblox": {
        "label": "الروبلوكس عربي",
        "roles": [
            ("👑 المالك", 0xF1C40F, OWNER_PERMS, True),
            ("⚜️ نائب المالك", 0xE67E22, ADMIN_PERMS, True),
            ("🛡️ أدمن", 0xE74C3C, ADMIN_PERMS, True),
            ("🔨 مشرف", 0x3498DB, MOD_PERMS, True),
            ("🛠️ مطور روبلوكس", 0x3498DB, ADMIN_PERMS, True),
            ("🎲 لاعب روبلوكس", 0x5865F2, MEMBER_PERMS, False),
            ("💎 مميز VIP", 0x9B59B6, MEMBER_PERMS, False),
            ("🟢 عضو", 0x1ABC9C, MEMBER_PERMS, False),
            ("🔇 مكتوم", 0x992D22, MUTE_PERMS, False),
            ("🆕 عضو جديد", 0x7F8C8D, RESTRICTED_PERMS, False),
            ("🤖 البوتات", 0x95A5A6, BOT_PERMS, False),
        ],
        "staff_names": ["👑 المالك", "⚜️ نائب المالك", "🛡️ أدمن", "🔨 مشرف", "🛠️ مطور روبلوكس"],
        "admin_names": ["👑 المالك", "⚜️ نائب المالك", "🛡️ أدمن"],
        "member_role": "🟢 عضو",
        "categories": [
            ("🏠・البداية", "public", [
                ("📜・قوانين-السيرفر", "text", "readonly"),
                ("ℹ️・معلومات-السيرفر", "text", "readonly"),
                ("📢・إعلانات-السيرفر", "text", "readonly"),
                ("🎉・الترحيب", "text", "readonly"),
                ("👋・الوداع", "text", "readonly"),
                ("🎭・لوحة-الرتب", "text", "public"),
            ]),
            ("🎲・الروبلوكس", "public", [
                ("🎲・شات-الروبلوكس", "text", "public"),
                ("📸・صور-الروبلوكس", "text", "public"),
                ("👥・دورك-على-فريق", "text", "public"),
                ("🐛・بلاغات-الأخطاء", "text", "public"),
                ("🏆・إنجازات-اللاعبين", "text", "public"),
            ]),
            ("💬・الشات العام", "public", [
                ("💬・الشات-العام", "text", "public"),
                ("📸・صور-وفديوهات", "text", "public"),
                ("😂・نكت-وميمز", "text", "public"),
                ("🤖・أوامر-البوت", "text", "public"),
                ("🕌・أذكار-والدعاء", "text", "public"),
            ]),
            ("🎁・الفعاليات", "public", [
                ("🎁・هدايا-السيرفر", "text", "public"),
                ("🎉・فعاليات-ومسابقات", "text", "public"),
                ("📣・تنبيهات-البث", "text", "public"),
            ]),
            ("📊・الاقتراحات", "public", [
                ("💡・اقتراحات-السيرفر", "text", "public"),
                ("🚨・شكاوى-الأعضاء", "text", "public"),
                ("⭐・نجوم-السيرفر", "text", "public"),
            ]),
            ("🎫・التذاكر والدعم", "public", [
                ("🎫・التقديم-والدعم", "text", "public"),
            ]),
            ("🛡️・الإدارة", "staff", [
                ("🧠・شات-الإدارة", "text", "staff"),
                ("📋・قرارات-الإدارة", "text", "staff"),
            ]),
            ("📑・السجلات", "logs", [
                ("🧾・سجل-الإشراف", "text", "admin"),
                ("🚨・سجل-الأمان", "text", "admin"),
                ("🎫・سجل-التذاكر", "text", "admin"),
                ("💬・سجل-الرسائل", "text", "admin"),
                ("🚪・سجل-الدخول-والخروج", "text", "admin"),
                ("⛔・سجل-الحظر-والطرد", "text", "admin"),
            ]),
            ("🔊・رومات الصوت", "public", [
                ("🔊・اللوبي", "voice", "public"),
                ("🎲 روم روبلوكس ١", "voice", "role:🎲 لاعب روبلوكس"),
                ("🎲 روم روبلوكس ٢", "voice", "role:🎲 لاعب روبلوكس"),
                ("🛠️ روم المطورين", "voice", "role:🛠️ مطور روبلوكس"),
                ("🎵 روم الموسيقى", "voice", "public"),
                ("☕ جلسة هدوء", "voice", "public"),
                ("🌡️ درجة الحرارة", "voice", "public"),
                ("😴 روم الاف-كي", "voice", "public"),
            ]),
        ],
        "game_panel": None,
    },
    "military": {
        "label": "العسكري عربي",
        "roles": [
            ("🎖️ القائد", 0xF1C40F, OWNER_PERMS, True),
            ("🔰 نائب القائد", 0xE67E22, ADMIN_PERMS, True),
            ("🪖 ضابط", 0xE74C3C, ADMIN_PERMS, True),
            ("🥋 رقيب", 0x3498DB, MOD_PERMS, True),
            ("⚔️ جندي", 0x2ECC71, MEMBER_PERMS, False),
            ("🔇 مكتوم", 0x992D22, MUTE_PERMS, False),
            ("🆕 مجند", 0x7F8C8D, RESTRICTED_PERMS, False),
            ("🤖 البوتات", 0x95A5A6, BOT_PERMS, False),
        ],
        "staff_names": ["🎖️ القائد", "🔰 نائب القائد", "🪖 ضابط", "🥋 رقيب"],
        "admin_names": ["🎖️ القائد", "🔰 نائب القائد", "🪖 ضابط"],
        "member_role": "⚔️ جندي",
        "categories": [
            ("🏰・المقر", "public", [
                ("📜・قوانين-العسكر", "text", "readonly"),
                ("📢・أوامر-القائد", "text", "readonly"),
                ("🎉・الترحيب", "text", "readonly"),
                ("👋・الوداع", "text", "readonly"),
                ("💬・شات-الجنود", "text", "public"),
                ("🕌・أذكار-والدعاء", "text", "public"),
                ("📝・التسجيل-والتجنيد", "text", "public"),
            ]),
            ("🎯・العمليات", "public", [
                ("🗺️・تقارير-الدوريات", "text", "role:⚔️ جندي"),
                ("🔧・الخدمات-والتجهيز", "text", "role:⚔️ جندي"),
                ("🏆・إنجازات-العسكر", "text", "public"),
            ]),
            ("🔊・الصوتيات", "public", [
                ("🎓 ساحة التدريب", "voice", "public"),
                ("🥾 دورية ١", "voice", "role:⚔️ جندي"),
                ("🥾 دورية ٢", "voice", "role:⚔️ جندي"),
                ("🎖️ روم القيادة", "voice", "admin"),
                ("😴 روم الاف-كي", "voice", "public"),
            ]),
            ("🛡️・القيادة", "staff", [
                ("🔒・شات-القيادة", "text", "staff"),
                ("📋・قرارات-القيادة", "text", "staff"),
                ("📁・ملفات-الأفراد", "text", "admin"),
            ]),
            ("📑・السجلات", "logs", [
                ("🧾・سجل-الإشراف", "text", "admin"),
                ("🚨・سجل-الأمان", "text", "admin"),
                ("💬・سجل-الرسائل", "text", "admin"),
                ("🚪・سجل-الدخول-والخروج", "text", "admin"),
                ("⛔・سجل-الحظر-والطرد", "text", "admin"),
            ]),
        ],
        "game_panel": None,
    },
    "community": {
        "label": "المجتمع عربي",
        "roles": [
            ("👑 المالك", 0xF1C40F, OWNER_PERMS, True),
            ("⚜️ نائب المالك", 0xE67E22, ADMIN_PERMS, True),
            ("🛡️ أدمن", 0xE74C3C, ADMIN_PERMS, True),
            ("🔨 مشرف", 0x3498DB, MOD_PERMS, True),
            ("💎 مميز VIP", 0x9B59B6, MEMBER_PERMS, False),
            ("🎨 فنان", 0xE91E63, MEMBER_PERMS, False),
            ("🎤 عشاق الموسيقى", 0x9B59B6, MEMBER_PERMS, False),
            ("🟢 عضو", 0x1ABC9C, MEMBER_PERMS, False),
            ("🔇 مكتوم", 0x992D22, MUTE_PERMS, False),
            ("🆕 عضو جديد", 0x7F8C8D, RESTRICTED_PERMS, False),
            ("🤖 البوتات", 0x95A5A6, BOT_PERMS, False),
        ],
        "staff_names": ["👑 المالك", "⚜️ نائب المالك", "🛡️ أدمن", "🔨 مشرف"],
        "admin_names": ["👑 المالك", "⚜️ نائب المالك", "🛡️ أدمن"],
        "member_role": "🟢 عضو",
        "categories": [
            ("🏠・البداية", "public", [
                ("📜・قوانين-السيرفر", "text", "readonly"),
                ("ℹ️・معلومات-السيرفر", "text", "readonly"),
                ("📢・إعلانات-السيرفر", "text", "readonly"),
                ("🎉・الترحيب", "text", "readonly"),
                ("👋・الوداع", "text", "readonly"),
                ("🤝・تعارف-وضيفات", "text", "public"),
                ("🎭・لوحة-الرتب", "text", "public"),
            ]),
            ("💬・المجتمع", "public", [
                ("💬・الشات-العام", "text", "public"),
                ("📸・صور-وفديوهات", "text", "public"),
                ("😂・نكت-وميمز", "text", "public"),
                ("🎨・معرض-الفن", "text", "public"),
                ("🎵・ركن-الموسيقى", "text", "public"),
                ("🍔・طبخ-واكل", "text", "public"),
                ("🤖・أوامر-البوت", "text", "public"),
                ("🕌・أذكار-والدعاء", "text", "public"),
            ]),
            ("📊・الاقتراحات", "public", [
                ("💡・اقتراحات-السيرفر", "text", "public"),
                ("🚨・شكاوى-الأعضاء", "text", "public"),
                ("🗳️・تصويتات", "text", "public"),
                ("⭐・نجوم-السيرفر", "text", "public"),
            ]),
            ("🎁・الفعاليات", "public", [
                ("🎁・هدايا-السيرفر", "text", "public"),
                ("🎉・فعاليات-ومسابقات", "text", "public"),
                ("📣・تنبيهات-البث", "text", "public"),
            ]),
            ("🎫・التذاكر والدعم", "public", [
                ("🎫・التقديم-والدعم", "text", "public"),
            ]),
            ("🛡️・الإدارة", "staff", [
                ("🧠・شات-الإدارة", "text", "staff"),
                ("📋・قرارات-الإدارة", "text", "staff"),
            ]),
            ("📑・السجلات", "logs", [
                ("🧾・سجل-الإشراف", "text", "admin"),
                ("🚨・سجل-الأمان", "text", "admin"),
                ("🎫・سجل-التذاكر", "text", "admin"),
                ("💬・سجل-الرسائل", "text", "admin"),
                ("🚪・سجل-الدخول-والخروج", "text", "admin"),
                ("⛔・سجل-الحظر-والطرد", "text", "admin"),
            ]),
            ("🔊・الصوتيات", "public", [
                ("🔊・اللوبي", "voice", "public"),
                ("🎵 روم الموسيقى", "voice", "public"),
                ("☕ جلسة هدوء ١", "voice", "public"),
                ("☕ جلسة هدوء ٢", "voice", "public"),
                ("📺 روم البث", "voice", "public"),
                ("🌡️ درجة الحرارة", "voice", "public"),
                ("😴 روم الاف-كي", "voice", "public"),
            ]),
            ("🔒・رومات الإدارة", "staff", [
                ("👮 اجتماع الإدارة", "voice", "admin"),
                ("🎧 استراحة الإدارة", "voice", "staff"),
            ]),
        ],
        "game_panel": None,
    },
}

STAFF_ORDER = ["gaming", "roblox", "military", "community"]


def _layout_names(spec):
    """أسماء كل الفئات والرومات داخل القالب — تُستخدم للحماية من الحذف الخاطئ."""
    names = set()
    for cat_name, _access, channel_specs in spec["categories"]:
        names.add(cat_name)
        for ch_name, _kind, _access in channel_specs:
            names.add(ch_name)
    return names


# ---------------------------------------------------------------------------
# Access resolver

def resolve_access(guild, roles, staff_roles, admin_roles, access, voice=False):
    """يبني PermissionOverwrites حسب نوع الوصول المطلوب."""
    everyone = guild.default_role
    ow = {}
    allow_kwargs = VOICE_ALLOW if voice else dict(view_channel=True, send_messages=True, read_message_history=True)
    deny_kwargs = VOICE_DENY if voice else dict(view_channel=False, send_messages=False)

    def grant(role):
        ow[role] = discord.PermissionOverwrite(**allow_kwargs)

    if access == "public":
        ow[everyone] = discord.PermissionOverwrite(**allow_kwargs)
    elif access == "readonly":
        ow[everyone] = discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True)
        for r in staff_roles:
            grant(r)
    elif access == "staff":
        ow[everyone] = discord.PermissionOverwrite(**deny_kwargs)
        for r in staff_roles:
            grant(r)
    elif access == "admin":
        ow[everyone] = discord.PermissionOverwrite(**deny_kwargs)
        for r in admin_roles:
            grant(r)
    elif access == "logs":
        ow[everyone] = discord.PermissionOverwrite(**deny_kwargs)
        for r in admin_roles:
            ow[r] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    elif access.startswith("role:"):
        target_name = access.split(":", 1)[1]
        ow[everyone] = discord.PermissionOverwrite(**deny_kwargs)
        for r in admin_roles:
            grant(r)
        target = roles.get(target_name)
        if target:
            grant(target)
    return ow


# ---------------------------------------------------------------------------
# Backup / restore
# ---------------------------------------------------------------------------

def make_backup(guild, template_key=""):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"backup_{guild.id}_{ts}.json"
    data = {
        "guild": {"id": str(guild.id), "name": guild.name},
        "created": datetime.now(timezone.utc).isoformat(),
        "template": template_key,
        "roles": [{"name": r.name, "id": str(r.id), "color": str(r.colour), "position": r.position}
                  for r in sorted(guild.roles, key=lambda x: x.position)],
        "categories": [{
            "name": c.name, "id": str(c.id),
            "channels": [{"name": ch.name, "id": str(ch.id),
                          "type": "voice" if isinstance(ch, discord.VoiceChannel) else "text",
                          "category_id": str(ch.category_id) if ch.category_id else ""}
                         for ch in c.channels],
        } for c in guild.categories],
        "module_settings": {},
    }
    con = db()
    for row in con.execute("SELECT module_key, settings_json FROM module_settings WHERE guild_id=?",
                           (str(guild.id),)):
        data["module_settings"][row["module_key"]] = json.loads(row["settings_json"])
    con.close()
    path = os.path.join(BACKUP_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return filename


def list_backups(guild_id):
    if not os.path.isdir(BACKUP_DIR):
        return []
    prefix = f"backup_{guild_id}_"
    files = [f for f in sorted(os.listdir(BACKUP_DIR)) if f.startswith(prefix) and f.endswith(".json")]
    return files


# ---------------------------------------------------------------------------
# الحذف الانتقائي من الداشبورد — صوتية / كتابية / فئات فاضية / رتب
# ---------------------------------------------------------------------------

WIPE_KINDS = ("voice", "text", "cats_empty", "roles")

WIPE_KIND_LABEL = {
    "voice": "الرومات الصوتية",
    "text": "الرومات الكتابية",
    "cats_empty": "الفئات الفاضية",
    "roles": "الرتب القابلة للحذف",
}


def _deletable_roles(guild):
    """الرتب التي يستطيع البوت حذفها فعلاً بعد كل الحمايات."""
    me = guild.me
    top_pos = me.top_role.position if me is not None else 10 ** 9
    return [r for r in guild.roles
            if r != guild.default_role and not r.managed and r.position < top_pos]


def selective_counts(guild) -> dict:
    """عدّاد العناصر القابلة للحذف — يظهر داخل بطاقة الحذف الانتقائي بالداشبورد."""
    channels = list(guild.channels)
    voice = [c for c in channels if isinstance(c, (discord.VoiceChannel, discord.StageChannel))]
    text = [c for c in channels if isinstance(c, discord.TextChannel)]
    cats_empty = [c for c in channels
                  if isinstance(c, discord.CategoryChannel) and not c.channels]
    me = guild.me
    return {
        "voice": len(voice),
        "text": len(text),
        "cats_empty": len(cats_empty),
        "roles": len(_deletable_roles(guild)),
        "can_channels": bool(me is not None and me.guild_permissions.manage_channels),
        "can_roles": bool(me is not None and me.guild_permissions.manage_roles),
    }


async def wipe_selective(guild, kind: str) -> dict:
    """حذف انتقائي حسب اختيار المالك من الداشبورد — يرجع إحصائية العملية.

    الأنواع:
      - "voice"     : حذف كل الرومات الصوتية (والستيجات)
      - "text"      : حذف كل الرومات الكتابية
      - "cats_empty": حذف الفئات التي ما فيها أي روم
      - "roles"     : حذف كل الرتب القابلة للحذف (من الأقل للأعلى)

    الحمايات — ما ينحذف أبداً:
      - رتبة @everyone ورتب البوتات/التكاملات (managed — ديسكورد يمنعها أصلاً)
      - رتبة البوت نفسه وكل رتبة أعلى منها أو مساوية لها
      - أول شي ينحفظ: نسخة احتياطية تلقائية داخل مجلد backups/
    """
    if kind not in WIPE_KINDS:
        raise ValueError(f"unknown wipe kind: {kind}")
    label = WIPE_KIND_LABEL[kind]
    backup_file = make_backup(guild, f"wipe-{kind}")
    deleted = 0
    kept = 0

    if kind == "voice":
        # إذا كان البوت شغال بروم صوتي (موسيقى/قرآن) نوقفه بأمان قبل الحذف
        vc = guild.voice_client
        if vc is not None:
            try:
                await vc.disconnect(force=True)
            except Exception:
                pass
        targets = [c for c in guild.channels
                   if isinstance(c, (discord.VoiceChannel, discord.StageChannel))]
        for ch in targets:
            try:
                await ch.delete(reason="XG ROB RUN dashboard: selective wipe (voice)")
                deleted += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                kept += 1

    elif kind == "text":
        targets = [c for c in guild.channels if isinstance(c, discord.TextChannel)]
        for ch in targets:
            try:
                await ch.delete(reason="XG ROB RUN dashboard: selective wipe (text)")
                deleted += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                kept += 1

    elif kind == "cats_empty":
        targets = [c for c in guild.channels
                   if isinstance(c, discord.CategoryChannel) and not c.channels]
        for cat in targets:
            try:
                await cat.delete(reason="XG ROB RUN dashboard: selective wipe (empty categories)")
                deleted += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                kept += 1

    else:  # roles — من الأقل للأعلى حتى يقدر يحذف كل ما يمكن
        me = guild.me
        top_pos = me.top_role.position if me is not None else 10 ** 9
        for role in sorted(guild.roles, key=lambda r: r.position):
            if role == guild.default_role or role.managed or role.position >= top_pos:
                kept += 1
                continue
            try:
                await role.delete(reason="XG ROB RUN dashboard: selective wipe (roles)")
                deleted += 1
                await asyncio.sleep(0.25)
            except (discord.Forbidden, discord.HTTPException):
                kept += 1

    # تنظيف سجل managed_resources من السجلات اللي ما عاد لها وجود فعلي بالسيرفر
    try:
        con = db()
        rows = con.execute("SELECT kind, object_id FROM managed_resources WHERE guild_id=?",
                           (str(guild.id),)).fetchall()
        remove = []
        for row in rows:
            oid = str(row["object_id"])
            if not oid.isdigit():
                continue
            exists = guild.get_channel(int(oid)) is not None or guild.get_role(int(oid)) is not None
            if not exists:
                remove.append((str(guild.id), str(row["kind"]), oid))
        if remove:
            con.executemany("DELETE FROM managed_resources WHERE guild_id=? AND kind=? AND object_id=?",
                            remove)
            con.commit()
        con.close()
    except Exception:
        pass

    log_event(guild.id, "wipe",
              f"Selective wipe from dashboard ({kind}): deleted={deleted}, kept={kept}, backup={backup_file}")
    return {"kind": kind, "label": label, "deleted": deleted, "kept": kept, "backup": backup_file}


# ---------------------------------------------------------------------------
# Setup Cog
# ---------------------------------------------------------------------------

class RestartConfirmView(discord.ui.View):
    def __init__(self, invoker_id):
        super().__init__(timeout=90)
        self.invoker_id = invoker_id
        self.confirmed = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.invoker_id:
            await interaction.response.send_message("هذا التأكيد مخصص لمن نفّذ الأمر فقط.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="تأكيد", style=discord.ButtonStyle.danger, emoji="⚠️")
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = True
        await interaction.response.defer(ephemeral=True)
        self.stop()

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary, emoji="✖️")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.confirmed = False
        await interaction.response.defer(ephemeral=True)
        self.stop()


class SetupCog(commands.Cog):
    """نظام بناء الديسكورد العربي الكامل وإعادة البناء والنسخ الاحتياطي.

    ملاحظة Discord API: لا يمكن دمج أمر مباشر ومجموعة فرعية بالاسم نفسه،
    لذلك /setup أمر مباشر للبناء، وأوامر الإعادة والنسخ الاحتياطي أوامر مستقلة
    بنفس البداية لتظهر معاً في الاكتمال التلقائي.
    """

    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="setup", guild_only=True,
                             description="بناء ديسكورد عربي كامل: فئات وروومات نصية وصوتية ورتب وسجلات مربوطة بالبوت")
    @app_commands.default_permissions(administrator=True)
    @app_commands.choices(template=TEMPLATE_CHOICES)
    @app_commands.describe(template="القالب المستخدم للبناء (افتراضي: القيمنق الكامل عربي)",
                           clean="اكتب True لحذف كل الرومات القديمة غير العربية قبل البناء (تأكيد + نسخة احتياطية)")
    async def setup(self, ctx: commands.Context, template: str = "gaming", clean: bool = False):
        await self._run_setup(ctx, template, restart=False, clean=clean)

    @commands.hybrid_command(name="setup-restart", guild_only=True,
                             description="إعادة بناء رومات البوت القديمة حسب القالب بعد تأكيد المالك ونسخة احتياطية")
    @app_commands.default_permissions(administrator=True)
    @app_commands.choices(template=TEMPLATE_CHOICES)
    @app_commands.describe(template="القالب المستخدم في إعادة البناء")
    async def setup_restart(self, ctx: commands.Context, template: str = "gaming"):
        await self._run_setup(ctx, template, restart=True)

    @commands.hybrid_command(name="setup-backup", guild_only=True,
                             description="حفظ نسخة احتياطية JSON من هيكل السيرفر والإعدادات")
    @app_commands.default_permissions(administrator=True)
    async def setup_backup(self, ctx: commands.Context):
        if not await self._authorize(ctx):
            return
        await ctx.defer(ephemeral=True)
        filename = make_backup(ctx.guild)
        log_event(ctx.guild.id, "setup_backup", f"Backup saved: {filename} by {ctx.author}")
        await ctx.send(f"💾 تم حفظ النسخة الاحتياطية: `{filename}`", ephemeral=True)

    @commands.hybrid_command(name="setup-restore", guild_only=True,
                             description="استعادة الهيكل والإعدادات من نسخة احتياطية")
    @app_commands.default_permissions(administrator=True)
    async def setup_restore(self, ctx: commands.Context, filename: str = ""):
        if not await self._authorize(ctx):
            return
        await ctx.defer(ephemeral=True)
        if not filename:
            files = list_backups(ctx.guild.id)
            if not files:
                return await ctx.send("لا توجد نسخ احتياطية محفوظة لهذا السيرفر.", ephemeral=True)
            listing = "\n".join(f"• `{f}`" for f in files[-8:])
            return await ctx.send(f"حدد اسم الملف في الأمر:\n{listing}\nمثال: `/setup-restore filename:{files[-1]}`",
                                  ephemeral=True)
        path = os.path.join(BACKUP_DIR, os.path.basename(filename))
        if not os.path.isfile(path):
            return await ctx.send("الملف غير موجود. استخدم `/setup-restore` بدون اسم لعرض الملفات المتاحة.",
                                  ephemeral=True)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return await ctx.send("تعذر قراءة ملف النسخة الاحتياطية.", ephemeral=True)
        summary = await self._restore_from_backup(ctx.guild, data)
        log_event(ctx.guild.id, "setup_restore", f"Restored from {filename} by {ctx.author}")
        await ctx.send(f"♻️ تمت الاستعادة من `{filename}`.\n{summary}", ephemeral=True)

    # ------------------------------------------------------------------

    @commands.hybrid_command(name="wipe", guild_only=True,
                             description="تفريغ السيرفر بالكامل: حذف كل الرومات النصية والصوتية والفئات وكل الرتب لإعادة البناء من جديد")
    @app_commands.default_permissions(administrator=True)
    async def wipe(self, ctx: commands.Context):
        """تفريغ كامل للسيرفر — نسخة احتياطية أول، تأكيد المالك، ثم حذف كل شي."""
        if not isinstance(ctx.author, discord.Member) or not ctx.author.guild_permissions.administrator:
            return await ctx.send("هذا الأمر للإدارة فقط.", ephemeral=True)
        guild = ctx.guild
        if not await self._authorize(ctx):
            return
        await ctx.defer(ephemeral=True)
        me = guild.me
        if me is None or not me.guild_permissions.manage_roles or not me.guild_permissions.manage_channels:
            return await ctx.send("البوت يحتاج صلاحية Manage Roles و Manage Channels حتى ينفّذ التفريغ.",
                                  ephemeral=True)

        channels = list(guild.channels)
        cats = [c for c in channels if isinstance(c, discord.CategoryChannel)]
        rooms = [c for c in channels if not isinstance(c, discord.CategoryChannel)]
        deletable = [r for r in guild.roles
                     if not r.managed and r != guild.default_role
                     and r.position < me.top_role.position]

        warn = ("⚠️ **تفريغ السيرفر بالكامل — عملية خطيرة ونهائية**\n"
                f"• 💬🔊 كل الرومات (نصية + صوتية): **{len(rooms)}**\n"
                f"• 🗂️ كل الفئات: **{len(cats)}**\n"
                f"• 🎭 كل الرتب القابلة للحذف: **{len(deletable)}**\n"
                "• 💾 أول شي ينحفظ: نسخة احتياطية تلقائية (ترجعها بأمر `/setup-restore`)\n"
                "• ⛔ ما ينحذف: رتبة البوت ورتب النظام/المحمية (مثل رتب البوتات الثانية)\n\n"
                "⚠️ ملاحظة: الرسائل والبانلات (التذاكر/الرولات) ما تنرجع بالنسخة الاحتياطية — بس الهيكل والإعدادات.\n"
                "بعد التفريغ اكتب `/setup` حتى يبني الديسكورد العربي الكامل من جديد.\n"
                "هل تريد المتابعة؟")
        view = RestartConfirmView(ctx.author.id)
        await ctx.send(warn, view=view, ephemeral=True)
        await view.wait()
        if view.confirmed is not True:
            return await ctx.send("تم الإلغاء — ما انحذف ولا شيء.", ephemeral=True)

        backup_file = make_backup(guild, "wipe")
        progress = await ctx.send("🧹 **بدأ التفريغ...** انحذف الرومات والرتب — لا توقف البوت وانتظر الرسالة النهائية.",
                                  ephemeral=True)
        stats = await self._wipe_all(guild)
        log_event(guild.id, "wipe",
                  f"Full wipe by {ctx.author}: channels={stats['channels']} "
                  f"(cats={stats['categories']}), roles={stats['roles']}, kept={stats['roles_kept']}")
        report = (
            "🧹 **اكتمل التفريغ الكامل للسيرفر**\n"
            f"• 💬🔊 رومات انحذفت: **{stats['channels']}** (منها {stats['categories']} فئة)\n"
            f"• 🎭 رتب انحذفت: **{stats['roles']}**\n"
            f"• ⛔ رتب باقية (محمية/فوق رتبة البوت): **{stats['roles_kept']}**\n"
            f"• 💾 نسخة احتياطية كاملة: `{backup_file}` — ترجع الهيكل القديم بأمر `/setup-restore`.\n\n"
            "🏗️ **الخطوة الجاية:** اكتب `/setup` حتى يبني ديسكورد عربي كامل من جديد.\n"
            "ملاحظة: الرسائل والبانلات القديمة (تذاكر/رولات) ما تنرجع بالنسخة الاحتياطية.")
        # رسالة ephemeral تروح مع حذف الرومات — لهذا ننشئ أول روم ونرسل التقرير فيه
        fresh = None
        try:
            fresh = await guild.create_text_channel("العام",
                                                    reason="XG ROB RUN wipe: first room after full reset")
        except (discord.Forbidden, discord.HTTPException):
            pass
        sent = False
        if fresh is not None:
            try:
                await fresh.send(report)
                sent = True
            except (discord.Forbidden, discord.HTTPException):
                pass
        if not sent:
            try:
                await ctx.send(report, ephemeral=True)
            except (discord.HTTPException, discord.NotFound):
                pass
        try:
            await progress.edit(content="✅ التفريغ اكتمل — التقرير النهائي بالروم **#العام**.")
        except (discord.HTTPException, discord.NotFound):
            pass

    async def _authorize(self, ctx) -> bool:
        """Owner فقط أو المستخدمون المصرح لهم من إعدادات Server Setup."""
        guild = ctx.guild
        authorized = [x.strip() for x in str(get_module_settings(guild.id, "setup_server")
                                             .get("authorized_user_ids", "")).split(",") if x.strip().isdigit()]
        if ctx.author.id == guild.owner_id or ctx.author.id in authorized:
            return True
        await ctx.send("هذا الأمر متاح للـ Owner أو المستخدمين المصرح لهم من لوحة التحكم فقط.", ephemeral=True)
        return False

    async def _run_setup(self, ctx, template, restart=False, clean=False):
        guild = ctx.guild
        if not isinstance(ctx.author, discord.Member) or not ctx.author.guild_permissions.administrator:
            return await ctx.send("هذا الأمر للإدارة فقط.", ephemeral=True)
        if template not in TEMPLATES:
            return await ctx.send("قالب غير معروف. الخويات: القيمنق الكامل / الروبلوكس / المجتمع / العسكري",
                                  ephemeral=True)
        await ctx.defer(ephemeral=True)
        me = guild.me
        if me is None or not me.guild_permissions.manage_roles or not me.guild_permissions.manage_channels:
            return await ctx.send("البوت يحتاج صلاحية Manage Roles وManage Channels، ويجب أن تكون رتبته أعلى من الرتب التي سينشئها.",
                                  ephemeral=True)
        deleted = 0
        backup_file = ""
        if restart or clean:
            if not await self._authorize(ctx):
                return
            view = RestartConfirmView(ctx.author.id)
            label = TEMPLATES[template]["label"]
            if clean:
                warn = ("⚠️ **بناء الديسكورد الكامل مع تنظيف الرومات القديمة**\n"
                        f"القالب: `{label}`\n"
                        "العملية: حفظ نسخة احتياطية تلقائياً → حذف كل الفئات والرومات الحالية "
                        "اللي ما موجودة بالتصميم الجديد → بناء الهيكل العربي الكامل.\n"
                        "الرتب والأعضاء والرسائل ما تنحذف، وروم الأمر هذا محمي من الحذف.\n"
                        "هل تريد المتابعة؟")
            else:
                warn = ("⚠️ **إعادة بناء السيرفر** حسب القالب `" + label + "`\n"
                        "سيتم: حفظ نسخة احتياطية تلقائياً → حذف التصنيفات والرومات التي أنشأها البوت سابقاً "
                        "(المسجلة داخلياً) → إعادة بناء الهيكل الجديد.\n"
                        "الرتب والأعضاء والرسائل لن تُحذف. هل تريد المتابعة؟")
            await ctx.send(warn, view=view, ephemeral=True)
            await view.wait()
            if view.confirmed is not True:
                return await ctx.send("تم الإلغاء — ما انحذف ولا شيء.", ephemeral=True)
            backup_file = make_backup(guild, template)
            if clean:
                deleted += await self._delete_managed(guild)
                protected = {ctx.channel.id}
                for attr in ("system_channel_id", "rules_channel_id", "public_updates_channel_id", "afk_channel_id"):
                    val = getattr(guild, attr, None)
                    if val:
                        protected.add(val)
                deleted += await self._delete_unmanaged(guild, _layout_names(TEMPLATES[template]), protected)
            else:
                deleted += await self._delete_managed(guild)

        progress = await ctx.send(
            "🏗️ **جاري بناء الديسكورد العربي الكامل...**\n"
            "العملية تاخذ من دقيقة إلى دقيقتين — لا توقف البوت وانتظر الرسالة النهائية.",
            ephemeral=True)
        try:
            stats = await self._build(guild, template, progress=progress)
        except discord.Forbidden:
            return await ctx.send("فقد البوت الصلاحية أثناء التنفيذ. تأكد أن رتبة البوت أعلى من الرتب المُدارة.",
                                  ephemeral=True)
        except discord.HTTPException as exc:
            return await ctx.send(f"خطأ من Discord أثناء البناء: {str(exc)[:200]}", ephemeral=True)

        text_map, voice_map, _cat_map, roles_map = self._maps(guild, template)
        admin_roles = [roles_map.get(n) for n in TEMPLATES[template]["admin_names"]]
        admin_roles = [r for r in admin_roles if r]
        member_role = roles_map.get(TEMPLATES[template]["member_role"])

        wired = self._wire_settings(guild, text_map, voice_map, admin_roles, member_role)
        finalize_notes = await self._finalize_guild(guild, text_map, voice_map)
        seed_notes = await self._seed_content(guild, text_map)
        panels = await self._publish_panels(guild, template)
        log_event(guild.id, "setup",
                  f"{'Restart' if restart else 'Clean' if clean else 'Setup'} template={template} by {ctx.author}: {stats}")

        msg = (f"{'♻️ اكتملت إعادة البناء' if restart else '✅ الديسكورد العربي الكامل جاهز!'} "
               f"— قالب **{TEMPLATES[template]['label']}**\n"
               f"• 🗂️ الفئات: {stats['categories']} (كلها بالعربي)\n"
               f"• 💬🔊 الرومات الجديدة (نصية + صوتية): {stats['channels']}\n"
               f"• 🎭 الرتب: {stats['roles']} جديدة + {stats['perms']} تحديث صلاحيات\n")
        if deleted:
            msg += f"• 🗑️ رومات قديمة انحذفت: {deleted}\n"
        if backup_file:
            msg += f"• 💾 نسخة احتياطية: `{backup_file}`\n"
        if wired:
            names = "، ".join(MODULE_TITLE_AR.get(w, w) for w in wired)
            msg += f"• 🔗 أنظمة البوت مربوطة تلقائياً بالرومات: {names}\n"
        if finalize_notes:
            msg += f"• ⚙️ إعدادات السيرفر: {'، '.join(finalize_notes)}\n"
        if seed_notes:
            msg += f"• 📝 {'، '.join(seed_notes)}\n"
        if panels:
            msg += panels + "\n"
        msg += ("\n✅ تأكد أن رتبة البوت أعلى من رتب القالب حتى تشتغل الصلاحيات تمام.\n"
                "💡 لو باقي رومات قديمة بالإنجليزي وتريد تحذفها كلها: شغل `/setup` مرة ثانية مع خيار **clean = True**.")
        try:
            await progress.edit(content=msg)
        except discord.HTTPException:
            await ctx.send(msg, ephemeral=True)

    async def _delete_managed(self, guild) -> int:
        """يحذف التصنيفات والرومات التي أنشأها البوت سابقاً فقط (مع سجل المعرّفات)."""
        con = db()
        rows = con.execute("SELECT kind, object_id, name FROM managed_resources WHERE guild_id=?",
                           (str(guild.id),)).fetchall()
        con.close()
        deleted = 0
        channels = [r for r in rows if r["kind"] == "channel"]
        categories = [r for r in rows if r["kind"] == "category"]
        for row in channels:
            ch = guild.get_channel(int(row["object_id"]))
            if ch:
                try:
                    await ch.delete(reason="XG ROB RUN restart: managed channel cleanup")
                    deleted += 1
                    await asyncio.sleep(0.3)
                except (discord.Forbidden, discord.HTTPException):
                    pass
        for row in categories:
            cat = guild.get_channel(int(row["object_id"]))
            if isinstance(cat, discord.CategoryChannel):
                try:
                    await cat.delete(reason="XG ROB RUN restart: managed category cleanup")
                    deleted += 1
                    await asyncio.sleep(0.3)
                except (discord.Forbidden, discord.HTTPException):
                    pass
        con = db()
        con.execute("DELETE FROM managed_resources WHERE guild_id=?", (str(guild.id),))
        con.commit()
        con.close()
        return deleted

    async def _delete_unmanaged(self, guild, keep_names, protected_ids) -> int:
        """يحذف كل فئة أو روم NOT موجودة بالتصميم الجديد (وضع التنظيف الكامل)."""
        deleted = 0
        channels, categories = [], []
        for ch in list(guild.channels):
            if ch.id in protected_ids:
                continue
            if ch.name in keep_names:
                continue
            if isinstance(ch, discord.CategoryChannel):
                categories.append(ch)
            else:
                channels.append(ch)
        for ch in channels:
            try:
                await ch.delete(reason="XG ROB RUN clean: removing old non-template room")
                deleted += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                pass
        for cat in categories:
            try:
                await cat.delete(reason="XG ROB RUN clean: removing old non-template category")
                deleted += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                pass
        return deleted

    async def _wipe_all(self, guild) -> dict:
        """تفريغ كامل: حذف كل الرومات والفئات وكل الرتب القابلة للحذف.

        ما ينحذف: @everyone، الرتب المحمية (managed — رتب بوتات/تكاملات)،
        ورتبة البوت والرتب أعلى منها (ديسكورد يرفض حذفها).
        يفضّي سجل managed_resources لأن كل شي انحذف.
        يعيد إحصائية: {channels, categories, roles, roles_kept}.
        """
        me = guild.me
        top_pos = me.top_role.position if me is not None else 10 ** 9
        deleted_channels = 0
        deleted_categories = 0
        channels = list(guild.channels)
        rooms = [c for c in channels if not isinstance(c, discord.CategoryChannel)]
        cats = [c for c in channels if isinstance(c, discord.CategoryChannel)]
        for ch in rooms:
            try:
                await ch.delete(reason="XG ROB RUN wipe: full reset")
                deleted_channels += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                pass
        for cat in cats:
            try:
                await cat.delete(reason="XG ROB RUN wipe: full reset")
                deleted_channels += 1
                deleted_categories += 1
                await asyncio.sleep(0.35)
            except (discord.Forbidden, discord.HTTPException):
                pass
        deleted_roles = 0
        kept_roles = 0
        for role in sorted(guild.roles, key=lambda r: r.position):
            if role == guild.default_role or role.managed or role.position >= top_pos:
                kept_roles += 1
                continue
            try:
                await role.delete(reason="XG ROB RUN wipe: full reset")
                deleted_roles += 1
                await asyncio.sleep(0.25)
            except (discord.Forbidden, discord.HTTPException):
                kept_roles += 1
        con = db()
        con.execute("DELETE FROM managed_resources WHERE guild_id=?", (str(guild.id),))
        con.commit()
        con.close()
        return {"channels": deleted_channels, "categories": deleted_categories,
                "roles": deleted_roles, "roles_kept": kept_roles}

    def _record(self, guild_id, kind, obj):
        con = db()
        con.execute("INSERT OR IGNORE INTO managed_resources(guild_id,kind,object_id,name) VALUES(?,?,?,?)",
                    (str(guild_id), kind, str(obj.id), obj.name))
        con.commit()
        con.close()

    def _maps(self, guild, template):
        """خرائط الرومات والفئات والرتب الخاصة بالقالب بعد البناء."""
        keep = _layout_names(TEMPLATES[template])
        text_map, voice_map, cat_map = {}, {}, {}
        for ch in guild.channels:
            if ch.name not in keep:
                continue
            if isinstance(ch, discord.CategoryChannel):
                cat_map[ch.name] = ch
            elif isinstance(ch, discord.VoiceChannel):
                voice_map[ch.name] = ch
            elif isinstance(ch, discord.TextChannel):
                text_map[ch.name] = ch
        roles_map = {r.name: r for r in guild.roles}
        return text_map, voice_map, cat_map, roles_map

    async def _build(self, guild, template, progress=None) -> dict:
        spec = TEMPLATES[template]
        me = guild.me
        stats = {"categories": 0, "channels": 0, "roles": 0, "perms": 0}

        async def upd(text):
            if progress is None:
                return
            try:
                await progress.edit(content=text)
            except discord.HTTPException:
                pass

        # 1) الرتب
        roles = {}
        for name, color, perms, hoist in spec["roles"]:
            role = discord.utils.get(guild.roles, name=name)
            if role is None:
                role = await guild.create_role(name=name, colour=discord.Colour(color), permissions=perms,
                                               hoist=hoist, reason="XG ROB RUN template setup")
                stats["roles"] += 1
                await asyncio.sleep(0.3)
            else:
                await role.edit(colour=discord.Colour(color), permissions=perms, hoist=hoist,
                                reason="XG ROB RUN template permission profile")
                stats["perms"] += 1
                await asyncio.sleep(0.2)
            roles[name] = role

        staff_roles = [roles[n] for n in spec["staff_names"] if n in roles]
        admin_roles = [roles[n] for n in spec["admin_names"] if n in roles]

        # 2) ترتيب الرتب الإدارية تحت رتبة البوت
        try:
            top = me.top_role.position
            order = list(spec["staff_names"]) + [n for n, _, _, h in spec["roles"]
                                                 if not h and n not in spec["staff_names"]]
            for idx, name in enumerate(order):
                if name not in roles:
                    continue
                pos = top - idx - 1
                if pos > 0 and roles[name].position != pos:
                    await roles[name].edit(position=pos, reason="XG ROB RUN role hierarchy")
                    await asyncio.sleep(0.15)
        except (discord.Forbidden, discord.HTTPException):
            pass

        # 3) الفئات والرومات — كلها بالعربي
        total_cats = len(spec["categories"])
        for i, (cat_name, cat_access, channel_specs) in enumerate(spec["categories"], 1):
            await upd(f"🏗️ **بناء الديسكورد العربي الكامل** — جاري تجهيز الفئة `{cat_name}` ({i}/{total_cats})\n"
                      "لا توقف البوت، الرسالة النهائية بتوصلك بعد شوي.")
            category = discord.utils.get(guild.categories, name=cat_name)
            cat_ow = resolve_access(guild, roles, staff_roles, admin_roles, cat_access)
            # البوت لازم يقدر يرسل بكل فئة (لوحات/قوانين/سجلات)
            cat_ow[guild.me] = discord.PermissionOverwrite(
                view_channel=True, send_messages=True, connect=True, speak=True,
                read_message_history=True, manage_channels=True)
            if category is None:
                category = await guild.create_category(cat_name, overwrites=cat_ow,
                                                       reason="XG ROB RUN template category")
                self._record(guild.id, "category", category)
                stats["categories"] += 1
            else:
                await category.edit(overwrites=cat_ow, reason="XG ROB RUN template category permissions")
                stats["perms"] += 1
            await asyncio.sleep(0.3)
            for ch_name, kind, access in channel_specs:
                channel = discord.utils.get(guild.channels, name=ch_name)
                ow = resolve_access(guild, roles, staff_roles, admin_roles, access, voice=(kind == "voice"))
                if channel is None:
                    if kind == "voice":
                        channel = await guild.create_voice_channel(ch_name, category=category, overwrites=ow,
                                                                  reason="XG ROB RUN template voice channel")
                    else:
                        channel = await guild.create_text_channel(ch_name, category=category, overwrites=ow,
                                                                  reason="XG ROB RUN template text channel")
                    self._record(guild.id, "channel", channel)
                    stats["channels"] += 1
                else:
                    await channel.edit(category=category, overwrites=ow,
                                       reason="XG ROB RUN template channel permissions")
                    stats["perms"] += 1
                await asyncio.sleep(0.35)
        await upd("🏗️ البناء انتهى — جاري ربط الأنظمة بالرومات وتجهيز آخر شيء...")
        return stats

    def _wire_settings(self, guild, text_map, voice_map, admin_roles, member_role):
        """يربط أنظمة البوت بالرومات العربية تلقائياً حتى يشتغل كل شي فوراً."""
        wired = []

        def chan(*keywords):
            for kw in keywords:
                for n, ch in text_map.items():
                    if kw in n:
                        return ch
            return None

        def vchan(*keywords):
            for kw in keywords:
                for n, ch in voice_map.items():
                    if kw in n:
                        return ch
            return None

        def save(mod, updates):
            try:
                cfg = get_module_settings(guild.id, mod)
                cfg.update(updates)
                save_module_settings(guild.id, mod, cfg)
                wired.append(mod)
            except Exception:
                pass

        c_welcome = chan("الترحيب")
        c_bye = chan("الوداع")
        if c_welcome or c_bye:
            ups = {}
            if c_welcome:
                ups["channel_id"] = str(c_welcome.id)
            if c_bye:
                ups["goodbye_channel_id"] = str(c_bye.id)
                ups["goodbye_enabled"] = "on"
            save("welcome", ups)

        c_modlog = chan("سجل-الإشراف")
        c_sec = chan("سجل-الأمان")
        log_ups = {}
        if c_modlog:
            log_ups["channel_id"] = str(c_modlog.id)
        c_msg = chan("سجل-الرسائل")
        if c_msg:
            log_ups["message_edit_channel_id"] = str(c_msg.id)
            log_ups["message_delete_channel_id"] = str(c_msg.id)
        c_join = chan("سجل-الدخول-والخروج")
        if c_join:
            log_ups["member_join_channel_id"] = str(c_join.id)
            log_ups["member_leave_channel_id"] = str(c_join.id)
        c_vlog = chan("سجل-الصوت")
        if c_vlog:
            log_ups["voice_channel_id"] = str(c_vlog.id)
        c_ban = chan("سجل-الحظر-والطرد")
        if c_ban:
            log_ups["ban_channel_id"] = str(c_ban.id)
            log_ups["unban_channel_id"] = str(c_ban.id)
            log_ups["kick_channel_id"] = str(c_ban.id)
        c_rch = chan("سجل-الرتب-والرومات")
        if c_rch:
            for k in ("role_create", "role_delete", "role_update", "channel_create",
                      "channel_delete", "channel_update", "nickname", "server"):
                log_ups[f"{k}_channel_id"] = str(c_rch.id)
        if log_ups:
            save("logs", log_ups)

        if c_modlog:
            save("moderator", {"log_channel_id": str(c_modlog.id)})
        if c_sec:
            save("protect", {"protect_log_channel_id": str(c_sec.id)})
            save("anti_raid", {"alert_channel_id": str(c_sec.id)})

        c_support = chan("التقديم-والدعم")
        if c_support:
            ups = {"ticket_panel_channel_id": str(c_support.id)}
            if c_support.category is not None:
                ups["ticket_category_id"] = str(c_support.category.id)
            if admin_roles:
                ups["staff_role_ids"] = ",".join(str(r.id) for r in admin_roles)
            save("status_ticket", ups)

        c_sugg = chan("اقتراحات")
        if c_sugg:
            ups = {"channel_id": str(c_sugg.id)}
            if c_modlog:
                ups["log_channel_id"] = str(c_modlog.id)
            if admin_roles:
                ups["staff_role_ids"] = ",".join(str(r.id) for r in admin_roles)
            save("suggestions", ups)

        c_give = chan("هدايا")
        if c_give:
            save("giveaways", {"channel_id": str(c_give.id)})
        c_star = chan("نجوم")
        if c_star:
            save("starboard", {"channel_id": str(c_star.id), "enabled": "on"})
        c_lvl = chan("إعلانات")
        if c_lvl:
            save("leveling", {"announce_channel_id": str(c_lvl.id)})
        c_panel = chan("لوحة-الرتب")
        if c_panel:
            save("self_roles", {"channel_id": str(c_panel.id)})
        c_bcast = chan("تنبيهات-البث")
        if c_bcast:
            for mod in ("twitch", "youtube", "kick"):
                save(mod, {"channel_id": str(c_bcast.id)})
        c_adhkar = chan("أذكار")
        if c_adhkar:
            save("adhkar", {"channel_id": str(c_adhkar.id)})
        c_temp = vchan("درجة الحرارة")
        if c_temp:
            save("temperature", {"channel_id": str(c_temp.id), "city": "Baghdad"})
        # الموسيقى والقرآن — روم الصوت الافتراضي + تفعيل النظام
        c_music = vchan("روم الموسيقى")
        music_ups = {"default_volume": "60"}
        if c_music is not None:
            music_ups["music_voice_channel_id"] = str(c_music.id)
        save("music", music_ups)
        if member_role is not None:
            save("auto_roles", {"role_ids": str(member_role.id)})
        return wired

    async def _finalize_guild(self, guild, text_map, voice_map):
        """إعدادات السيرفر الرسمية: روم الاف-كي وروم الترحيب والقوانين (بتوفيق)."""
        notes = []
        afk = None
        for n, ch in voice_map.items():
            if "اف-كي" in n or "اف كي" in n:
                afk = ch
                break
        if afk is not None:
            try:
                await guild.edit(afk_channel=afk, afk_timeout=300, reason="XG ROB RUN setup: AFK channel")
                notes.append("روم الاف-كي الرسمي")
            except (discord.Forbidden, discord.HTTPException):
                pass
        welcome = rules = None
        for n, ch in text_map.items():
            if welcome is None and "الترحيب" in n:
                welcome = ch
            if rules is None and "قوانين" in n:
                rules = ch
        try:
            is_community = "COMMUNITY" in (guild.features or [])
            if welcome is not None and is_community and rules is not None:
                await guild.edit(system_channel=welcome, rules_channel=rules, reason="XG ROB RUN setup")
                notes.append("روم الترحيب + روم القوانين الرسمي")
            elif welcome is not None:
                await guild.edit(system_channel=welcome, reason="XG ROB RUN setup")
                notes.append("روم الترحيب الرسمي")
        except (discord.Forbidden, discord.HTTPException):
            pass
        return notes

    async def _seed_content(self, guild, text_map):
        """نشر القوانين والمعلومات بالرومات المخصصة (مرة وحدة فقط)."""
        notes = []
        rules_ch = info_ch = None
        for n, ch in text_map.items():
            if rules_ch is None and "قوانين" in n:
                rules_ch = ch
            if info_ch is None and "معلومات" in n:
                info_ch = ch

        if rules_ch is not None:
            posted = False
            try:
                async for m in rules_ch.history(limit=10):
                    if m.author == self.bot.user:
                        posted = True
                        break
            except discord.HTTPException:
                posted = True
            if not posted:
                rules_list = [
                    "الاحترام واجب بين كل الأعضاء — ممنوع السب والتجريح والتنمر.",
                    "ممنوع الكلام السياسي أو الطائفي أو العنصري — السيرفر للقيمنق والونس.",
                    "ممنوع نشر روابط ودعوات وإعلانات بدون إذن من الإدارة.",
                    "ممنوع السبام أو التكرار أو منشن الإدارة بدون سبب.",
                    "ممنوع أي محتوى 18+ أو صور مزعجة.",
                    "كل روم لغراضه — استخدم الروم المناسب لكل موضوع.",
                    "الاسم والصورة لازم يكونون لائقين.",
                    "الشكاوى والاقتراحات بروماتها المخصصة مو بالشات العام.",
                    "قرارات الإدارة نهائية — عندها مشكلة كلمنا بروم الشكاوى.",
                ]
                desc = "\n".join(f"**{i}.** {r}" for i, r in enumerate(rules_list, 1))
                emb = discord.Embed(title=f"📜 قوانين سيرفر {guild.name}", description=desc,
                                    color=DEFAULT_EMBED_COLOR)
                emb.add_field(name="⚠️ العقوبة", value="تحذير ← كتم ← حظر نهائي حسب المخالفة", inline=False)
                emb.set_footer(text="XG ROB RUN — احترم القوانين والي تلعب زي ما تريد")
                try:
                    await rules_ch.send(embed=emb)
                    notes.append("القوانين منشورة بالروم المخصص")
                except discord.HTTPException:
                    pass

        if info_ch is not None:
            posted = False
            try:
                async for m in info_ch.history(limit=10):
                    if m.author == self.bot.user:
                        posted = True
                        break
            except discord.HTTPException:
                posted = True
            if not posted:
                emb = discord.Embed(title=f"ℹ️ معلومات سيرفر {guild.name}", color=DEFAULT_EMBED_COLOR)
                emb.add_field(name="👑 المالك", value=f"<@{guild.owner_id}>")
                emb.add_field(name="👥 الأعضاء", value=str(guild.member_count or "—"))
                emb.add_field(name="🤖 البوت", value=self.bot.user.mention)
                emb.add_field(
                    name="📋 أهم الرومات",
                    value=("• 🎭・لوحة-الرتب — اختار رتبك\n"
                           "• 🎫・التقديم-والدعم — تذاكر الدعم\n"
                           "• 💡・اقتراحات-السيرفر — اقتراحاتك\n"
                           "• 🎁・هدايا-السيرفر — مسابقات وجوائز\n"
                           "• 💬・الشات-العام — سوالف وتجمعات"),
                    inline=False)
                emb.set_footer(text="XG ROB RUN — البوت شغال 24 ساعة مع لوحة تحكم بالمتصفح")
                try:
                    await info_ch.send(embed=emb)
                    notes.append("معلومات السيرفر منشورة")
                except discord.HTTPException:
                    pass
        return notes

    async def _restore_from_backup(self, guild, data) -> str:
        created_roles = created_channels = 0
        existing_roles = {r.name for r in guild.roles}
        for r in data.get("roles", []):
            if r["name"] not in existing_roles:
                try:
                    color = int(r.get("color", "0").replace("#", ""), 16)
                except (ValueError, TypeError):
                    color = 0x5865F2
                await guild.create_role(name=r["name"], colour=discord.Colour(color),
                                        reason="XG ROB RUN restore")
                created_roles += 1
        cat_by_name = {c.name: c for c in guild.categories}
        for cat in data.get("categories", []):
            category = cat_by_name.get(cat["name"])
            if category is None:
                category = await guild.create_category(cat["name"], reason="XG ROB RUN restore")
                cat_by_name[cat["name"]] = category
                self._record(guild.id, "category", category)
            for ch in cat.get("channels", []):
                if discord.utils.get(guild.channels, name=ch["name"]) is None:
                    if ch.get("type") == "voice":
                        await guild.create_voice_channel(ch["name"], category=category, reason="XG ROB RUN restore")
                    else:
                        await guild.create_text_channel(ch["name"], category=category, reason="XG ROB RUN restore")
                    created_channels += 1
        restored_settings = 0
        for module_key, settings in (data.get("module_settings") or {}).items():
            if isinstance(settings, dict):
                save_module_settings(guild.id, module_key, settings)
                restored_settings += 1
        return (f"• رتب مستعادة: {created_roles}\n• رومات مستعادة: {created_channels}\n"
                f"• وحدات إعدادات مستعادة: {restored_settings}")

    async def _publish_panels(self, guild, template) -> str:
        notes = []
        # لوحة اختيار الألعاب لقالب القيمنق فقط
        if template == "gaming" and TEMPLATES["gaming"]["game_panel"]:
            panel = discord.utils.get(guild.text_channels, name=TEMPLATES["gaming"]["game_panel"])
            if panel:
                async for m in panel.history(limit=30):
                    if m.author == self.bot.user and "اختَر ألعابك" in (m.content or ""):
                        break
                else:
                    await panel.send("**اختَر ألعابك** — اضغط لإضافة/إزالة رتبة اللعبة:", view=GameView())
                    notes.append("• تم نشر لوحة اختيار الألعاب.")
        # لوحة الرتب الذاتية إن كانت مفعّلة ومحددة القناة
        try:
            await build_self_roles_panel(self.bot, guild)
            notes.append("• لوحة الرتب الذاتية محدثة حسب الإعدادات.")
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await build_colors_panel(self.bot, guild)
            notes.append("• لوحة الألوان محدثة حسب الإعدادات.")
        except (discord.Forbidden, discord.HTTPException):
            pass
        # لوحة التذاكر
        ticket_cfg = get_module_settings(guild.id, "status_ticket")
        support_id = str(ticket_cfg.get("ticket_panel_channel_id", ""))
        support = guild.get_channel(int(support_id)) if support_id.isdigit() else \
            discord.utils.get(guild.text_channels, name="🎫・التقديم-والدعم")
        if support and str(ticket_cfg.get("tickets_enabled", "on")) == "on":
            from app import TicketView
            async for m in support.history(limit=15):
                if m.author == self.bot.user and "مركز التذاكر" in (m.content or ""):
                    break
            else:
                await support.send("**مركز التذاكر | XG ROB RUN**\nاختر نوع الطلب من القائمة لفتح تذكرة خاصة:",
                                   view=TicketView(guild.id))
                notes.append("• تم نشر لوحة التذاكر.")
        return "\n".join(notes)


async def setup(bot):
    await bot.add_cog(SetupCog(bot))
