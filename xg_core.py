# -*- coding: utf-8 -*-
"""XG ROB RUN — Core helpers shared by the bot and the dashboard.

طبقة البيانات والإعدادات المشتركة بين البوت ولوحة التحكم.
(أدوات Discord — الصلاحيات والرومات المخفاية والتفاعل — في xg_discord.py)

نفس أسماء الجداول والدوال ومفاتيح الإعدادات في النسخة السابقة، مع:
- إعدادات كل سيرفر تُقرأ من الذاكرة (Cache) وتُكتب في قاعدة البيانات عبر كاتب خلفي،
  فلا تتعطل حلقة أحداث البوت على قرص SQLite أثناء السبام.
- الخبرة والإحصائيات تُجمَّع في الذاكرة وتُحفظ على دفعات.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

log = logging.getLogger("xg.core")

ROOT = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(ROOT, "itsahmed_dashboard.db")

GAMES = ["Roblox", "Minecraft", "Fortnite", "FiveM", "GTA V", "Steam",
         "Valorant", "PUBG", "Call of Duty", "CS2", "Among Us", "EA SPORTS FC"]
GAME_EMOJI = {"Roblox": "🎲", "Minecraft": "⛏️", "Fortnite": "🚌", "FiveM": "🚓", "GTA V": "🚗",
              "Steam": "🖥️", "Valorant": "🎯", "PUBG": "🪖", "Call of Duty": "💥", "CS2": "🔫",
              "Among Us": "🚀", "EA SPORTS FC": "⚽"}
GAME_ROLE_NAMES = {g: f"{GAME_EMOJI[g]} {g}" for g in GAMES}
ROLE_DEFS = [("👑 Owner", 0xF1C40F), ("⚜️ Co-Owner", 0xE67E22), ("🛡️ Admin", 0xE74C3C),
             ("🔨 Moderator", 0x3498DB), ("🤖 Bots", 0x95A5A6), ("💎 VIP", 0x9B59B6),
             ("🎮 Gamer", 0x2ECC71), ("🟢 Member", 0x1ABC9C), ("🆕 New Member", 0x7F8C8D)]
STAFF = {"👑 Owner", "⚜️ Co-Owner", "🛡️ Admin", "🔨 Moderator"}
DEFAULT_EMBED_COLOR = 0x5865F2

# ---------------------------------------------------------------------------
# Module registry — يغذّي القائمة الجانبية وصفحات الإعدادات العامة
# status: active = مربوط بالبوت فعلياً | external = يحتاج خدمة خارجية
# ---------------------------------------------------------------------------

# الأوامر العامة: قائمة أوامر السلاش الحقيقية مع مفتاح تشغيل لكل أمر.
# المفتاح key يطابق اسم الأمر المسجّل في شجرة أوامر البوت.
GENERAL_COMMANDS = [
 ("serverinfo", "معلومات السيرفر", "يعرض عدد الأعضاء والقنوات والرتب"),
 ("warn", "تحذير عضو", "إعطاء تحذير رسمي يسجل في قاعدة البيانات"),
 ("warnings", "عرض التحذيرات", "عرض سجل تحذيرات أي عضو"),
 ("clear_warnings", "حذف التحذيرات", "حذف كل تحذيرات عضو (للإدارة)"),
 ("mute", "كتم عضو", "كتم عضو بمدة محددة بالدقائق"),
 ("unmute", "فك الكتم", "إزالة الكتم عن عضو"),
 ("kick", "طرد عضو", "طرد عضو من السيرفر مع تسجيل السبب"),
 ("ban", "حظر عضو", "حظر عضو من السيرفر مع تسجيل السبب"),
 ("unban", "فك الحظر", "فك الحظر عن عضو محظور"),
 ("clear", "حذف رسائل", "حذف عدد من الرسائل في القناة (1-100)"),
 ("slowmode", "وضع بطيء", "تحديد الفترة بين رسائل العضو بالثواني"),
 ("lock", "قفل الروم", "منع الأعضاء من الكتابة في الروم"),
 ("unlock", "فتح الروم", "السماح بالكتابة في الروم مجدداً"),
 ("lockdown", "إغلاق طوارئ", "قفل أو فتح كل الرومات النصية دفعة واحدة"),
 ("suggest", "إرسال اقتراح", "إرسال اقتراح إلى قناة الاقتراحات"),
 ("color", "اختيار لون", "اختيار لونك من ألوان السيرفر المتاحة"),
 ("rank", "رتبتي والمستوى", "عرض نقاط الخبرة والمستوى"),
 ("leaderboard", "المتصدرون", "عرض أكثر الأعضاء نشاطاً"),
 ("protect-status", "حالة الحماية", "عرض حالة نظام Anti-Nuke Protection"),
 ("protect-whitelist", "قائمة الحماية", "إضافة/إزالة أعضاء من القائمة البيضاء للحماية"),
 ("close_ticket", "إغلاق تذكرة", "إغلاق قناة التذكرة الحالية"),
 ("ticket", "فتح تذكرة", "فتح تذكرة جديدة من أي روم"),
 ("ping", "سرعة البوت", "عرض زمن استجابة البوت وحالته"),
]
GENERAL_COMMAND_LABELS_EN = {
 "serverinfo": "Server info", "warn": "Warn a member", "warnings": "Show warnings",
 "clear_warnings": "Clear warnings", "mute": "Timeout a member", "unmute": "Remove timeout",
 "kick": "Kick a member", "ban": "Ban a member", "unban": "Unban a member",
 "clear": "Purge messages", "slowmode": "Set slowmode", "lock": "Lock channel",
 "unlock": "Unlock channel", "lockdown": "Server lockdown", "suggest": "Suggest",
 "color": "Pick a color", "rank": "Rank card", "leaderboard": "Leaderboard",
 "protect-status": "Protection status", "protect-whitelist": "Protection whitelist",
 "close_ticket": "Close ticket", "ticket": "Open ticket", "ping": "Bot ping",
}
GENERAL_COMMAND_DESCS_EN = {
 "serverinfo": "Shows member, channel and role counts", "warn": "Give an official warning saved in the database",
 "warnings": "Show a member's warning history", "clear_warnings": "Delete all warnings of a member (mods)",
 "mute": "Timeout a member for N minutes", "unmute": "Remove the timeout from a member",
 "kick": "Kick a member with a recorded reason", "ban": "Ban a member with a recorded reason",
 "unban": "Unban a member", "clear": "Delete 1-100 messages in the channel",
 "slowmode": "Set the delay between messages", "lock": "Stop members from typing in the channel",
 "unlock": "Allow typing in the channel again", "lockdown": "Lock or unlock every text channel at once",
 "suggest": "Send a suggestion to the suggestions channel", "color": "Pick your color from the server colors",
 "rank": "Show your XP and level", "leaderboard": "Show the most active members",
 "protect-status": "Show the Anti-Nuke protection status", "protect-whitelist": "Add/remove protected members",
 "close_ticket": "Close the current ticket channel", "ticket": "Open a new ticket from anywhere",
 "ping": "Show bot latency and status",
}
# أوامر لا يتحكم بها مفتاح "الأوامر العامة" (أدوات المالك، أو أوامر آمنة دائماً)
UNTOGGLED_COMMANDS = {"setup", "ping", "wipe"}

PUNISHMENT_VALUES = ("delete", "timeout", "kick", "ban", "none")
MAX_TIMEOUT_MINUTES = 28 * 24 * 60  # الحد الأقصى لصلاحية Timeout في Discord

MODULES = [
 ("general_commands", "General Commands", "⌨️", "active", "الأوامر العامة — تشغيل أو إيقاف أي أمر سلاش في السيرفر", [
  ("enabled", "تفعيل الأوامر العامة", "toggle", "on"),
  ("commands_json", "حالة كل أمر", "commands_list",
   json.dumps([{"key": k, "label": lbl, "desc": d, "on": "1"} for k, lbl, d in GENERAL_COMMANDS],
              ensure_ascii=False))]),
 ("welcome", "Welcome & Goodbye", "👋", "active", "رسائل الترحيب والمغادرة مع صورة ولون", [
  ("enabled", "تفعيل الترحيب", "toggle", "on"),
  ("send_message", "إرسال رسالة عند دخول عضو", "toggle", "on"),
  ("channel_id", "قناة الترحيب", "channel", ""),
  ("message", "نص الترحيب", "textarea", "أهلاً {user} في {server}! 🎮"),
  ("embed_color", "لون رسالة الترحيب", "color", "#5865F2"),
  ("send_image", "إرسال صورة عند دخول عضو", "toggle", "off"),
  ("image_url", "صورة الترحيب المرفوعة (اختياري)", "text", ""),
  ("img_template", "قالب صورة الترحيب", "template", "aurora"),
  ("img_text", "النص داخل الصورة (إنجليزي)", "text", "Welcome to {server}"),
  ("show_avatar", "إظهار صورة العضو داخل الصورة", "toggle", "on"),
  ("show_count", "إظهار عدد الأعضاء داخل الصورة", "toggle", "on"),
  ("goodbye_enabled", "إرسال رسالة عند خروج عضو", "toggle", "off"),
  ("goodbye_channel_id", "قناة المغادرة", "channel", ""),
  ("goodbye_message", "نص المغادرة", "textarea", "وداعاً {user}")]),
 ("auto_roles", "Auto Roles", "🎭", "active", "إسناد رتب تلقائي للأعضاء الجدد", [
  ("enabled", "تفعيل الرتب التلقائية", "toggle", "on"),
  ("role_ids", "الرتب التي تُعطى تلقائياً", "roles", "")]),
 ("self_roles", "Self Assign Roles", "🧩", "active", "نظام كامل للرتب ذاتية الاختيار بالأزرار أو القوائم", [
  ("enabled", "تفعيل النظام", "toggle", "on"),
  ("channel_id", "قناة لوحة الرتب الذاتية", "channel", ""),
  ("mode", "طريقة الاختيار", "mode", "buttons"),
  ("panel_title", "عنوان اللوحة", "text", "اختر رتبك"),
  ("panel_description", "وصف اللوحة", "textarea", "اختر الرتب التي تريدها من القائمة بالأسفل. اضغط مرة لأخذ الرتبة واضغط مجدداً لإزالتها."),
  ("embed_color", "لون اللوحة", "color", "#5865F2"),
  ("image_url", "رابط صورة اللوحة (اختياري)", "text", ""),
  ("self_roles_json", "الرتب المتاحة", "self_roles", "[]")]),
 ("colors", "Colors System", "🎨", "active", "نظام رتب الألوان مع إزالة اللون السابق تلقائياً", [
  ("enabled", "تفعيل النظام", "toggle", "off"),
  ("channel_id", "قناة لوحة الألوان", "channel", ""),
  ("panel_title", "عنوان اللوحة", "text", "قائمة الألوان"),
  ("panel_description", "وصف اللوحة", "textarea", "اختر اللون الذي تريده من القائمة، وسيُزال لونك السابق تلقائياً."),
  ("embed_color", "لون اللوحة", "color", "#EB459E"),
  ("remove_previous", "إزالة اللون السابق عند اختيار لون جديد", "toggle", "on"),
  ("colors_json", "الرتب الملونة", "colors_list", "[]")]),
 ("reaction_roles", "Reaction Roles", "⚡", "active", "رتب تُمنح بإضافة تفاعل على رسالة اللوحة", [
  ("enabled", "تفعيل النظام", "toggle", "off"),
  ("channel_id", "قناة لوحة التفاعلات", "channel", ""),
  ("panel_title", "عنوان اللوحة", "text", "الرتب بالتفاعلات"),
  ("panel_description", "وصف اللوحة", "textarea", "أضف التفاعل المحدد لأخذ الرتبة، وأزله لفقدانها."),
  ("embed_color", "لون اللوحة", "color", "#FEE75C"),
  ("reaction_roles_json", "أزواج التفاعل والرتبة", "reaction_roles", "[]")]),
 ("leveling", "Leveling System", "📈", "active", "نظام الخبرة والمستويات مع إعلان الارتقاء", [
  ("enabled", "تفعيل المستويات", "toggle", "on"),
  ("xp_per_message", "XP لكل رسالة", "number", "5"),
  ("cooldown", "مهلة XP بالثواني", "number", "60"),
  ("announce_channel_id", "قناة إعلان المستوى", "channel", ""),
  ("level_message", "نص إعلان الارتقاء", "textarea", "🎉 مبروك {user}! وصلت إلى المستوى **{level}**")]),
 ("tmp_responder", "TMP Link Auto Responder", "🔗", "active", "الرد التلقائي على روابط TruckersMP", [
  ("enabled", "تفعيل الرد", "toggle", "off"),
  ("trigger", "النص أو الرابط المحفّز", "text", "truckersmp.com"),
  ("response", "نص الرد", "textarea", "أهلاً! هذا رابط TruckersMP الرسمي.")]),
 ("logs", "Logs System", "📋", "active", "16 نوع سجل مستقل مع روم خاص لكل نوع", [
  ("enabled", "تفعيل السجلات", "toggle", "on"),
  ("channel_id", "الروم الافتراضي للسجلات", "channel", ""),
  ("message_edit", "تعديل الرسائل", "toggle", "on"), ("message_edit_channel_id", "روم تعديل الرسائل", "channel", ""),
  ("message_delete", "حذف الرسائل", "toggle", "on"), ("message_delete_channel_id", "روم حذف الرسائل", "channel", ""),
  ("member_join", "دخول الأعضاء", "toggle", "on"), ("member_join_channel_id", "روم دخول الأعضاء", "channel", ""),
  ("member_leave", "مغادرة الأعضاء", "toggle", "on"), ("member_leave_channel_id", "روم مغادرة الأعضاء", "channel", ""),
  ("role_create", "إنشاء الرتب", "toggle", "on"), ("role_create_channel_id", "روم إنشاء الرتب", "channel", ""),
  ("role_delete", "حذف الرتب", "toggle", "on"), ("role_delete_channel_id", "روم حذف الرتب", "channel", ""),
  ("role_update", "تعديل الرتب", "toggle", "on"), ("role_update_channel_id", "روم تعديل الرتب", "channel", ""),
  ("channel_create", "إنشاء الرومات", "toggle", "on"), ("channel_create_channel_id", "روم إنشاء الرومات", "channel", ""),
  ("channel_delete", "حذف الرومات", "toggle", "on"), ("channel_delete_channel_id", "روم حذف الرومات", "channel", ""),
  ("channel_update", "تعديل الرومات", "toggle", "on"), ("channel_update_channel_id", "روم تعديل الرومات", "channel", ""),
  ("voice", "الصوتيات (دخول/خروج/انتقال)", "toggle", "on"), ("voice_channel_id", "روم سجل الصوتيات", "channel", ""),
  ("ban", "حظر الأعضاء", "toggle", "on"), ("ban_channel_id", "روم سجل الحظر", "channel", ""),
  ("unban", "فك الحظر", "toggle", "on"), ("unban_channel_id", "روم سجل فك الحظر", "channel", ""),
  ("kick", "طرد الأعضاء", "toggle", "on"), ("kick_channel_id", "روم سجل الطرد", "channel", ""),
  ("nickname", "تغيير الأسماء", "toggle", "on"), ("nickname_channel_id", "روم سجل الأسماء", "channel", ""),
  ("server", "تغييرات إعدادات السيرفر", "toggle", "on"), ("server_channel_id", "روم سجل السيرفر", "channel", "")]),
 ("moderator", "Moderation & Warnings", "🛡️", "active", "حظر وطرد وكتم وتحذيرات مع سجل كامل", [
  ("enabled", "تفعيل أدوات الإشراف", "toggle", "on"),
  ("log_channel_id", "روم سجل الإشراف", "channel", ""),
  ("warn_limit", "عدد التحذيرات قبل الكتم التلقائي", "number", "3"),
  ("warn_mute_minutes", "مدة الكتم التلقائي بالدقائق", "number", "60"),
  ("dm_on_warn", "إرسال التحذير برسالة خاصة للعضو", "toggle", "on")]),
 ("automod", "AutoMod & Anti-Spam", "🚨", "active", "حماية فورية من السبام والكلمات والروابط والمنشن مع عقاب وتحذير مسجل لكل مخالفة", [
  ("enabled", "تفعيل AutoMod", "toggle", "on"),
  ("anti_spam", "مكافحة السبام", "toggle", "on"),
  ("spam_limit", "عدد الرسائل المسموح", "number", "6"),
  ("spam_window", "الفترة الزمنية بالثواني", "number", "8"),
  ("anti_words", "الكلمات المحظورة", "toggle", "off"),
  ("blocked_words", "كلمات محظورة (افصل بفواصل)", "text", ""),
  ("block_links", "حذف الروابط من غير الإدارة", "toggle", "off"),
  ("link_whitelist", "روابط مسموحة (افصل بفواصل)", "text", ""),
  ("anti_everyone", "منع @everyone و @here عن غير الإدارة", "toggle", "off"),
  ("anti_mentions", "منع المنشن الجماعي", "toggle", "off"),
  ("mention_limit", "أقصى عدد منشن في رسالة واحدة", "number", "5"),
  ("punishment", "العقاب الافتراضي عند المخالفة", "punishment", "timeout"),
  ("timeout_minutes", "مدة الكتم عند المخالفة بالدقائق", "number", "10"),
  ("spam_punishment", "عقاب السبام", "action", "timeout"),
  ("words_punishment", "عقاب الكلمات المحظورة", "action", "timeout"),
  ("links_punishment", "عقاب الروابط", "action", "delete"),
  ("everyone_punishment", "عقاب @everyone والمنشن الجماعي", "action", "delete"),
  ("delete_messages", "حذف الرسالة المخالفة", "toggle", "on"),
  ("warn_on_violation", "تسجيل تحذير عند كل مخالفة", "toggle", "on"),
  ("exempt_mods", "إعفاء الإدارة وأصحاب صلاحية إدارة الرسائل", "toggle", "on"),
  ("exempt_role_ids", "رتب معفاة من AutoMod", "roles", ""),
  ("ignored_channel_ids", "رومات مستثناية من AutoMod", "channels", "")]),
 ("anti_raid", "Anti-Raid", "🧱", "active", "الحماية من الدخول الجماعي المشتبه", [
  ("enabled", "تفعيل الحماية", "toggle", "off"),
  ("join_limit", "حد الدخول", "number", "10"),
  ("window_seconds", "الفترة بالثواني", "number", "10"),
  ("alert_channel_id", "روم تنبيه الغارة", "channel", ""),
  ("lock_on_raid", "قفل الرومات تلقائياً عند اكتشاف الغارة", "toggle", "off")]),
 ("protect", "Anti-Nuke Protection", "🛡️", "active", "حماية شاملة من التخريب: حذف/إنشاء الرومات والرتب، الحظر والطرد الجماعي، بوتات مضافة، Webhooks، والمنشن الجماعي مع عقاب تلقائي", [
  ("enabled", "تفعيل نظام الحماية", "toggle", "on"),
  ("protect_log_channel_id", "روم سجل الحماية", "channel", ""),
  ("punishment", "عقاب المخرب تلقائياً", "punishment", "timeout"),
  ("timeout_minutes", "مدة الكتم عند اكتشاف تخريب بالدقائق", "number", "60"),
  ("strict_delete", "الوضع الصارم: أي حذف روم أو رتبة من غير الموثوقين = تخريب", "toggle", "on"),
  ("alert_owner", "إرسال رسالة خاصة لمالك السيرفر عند التخريب", "toggle", "on"),
  ("anti_channel_delete", "حماية: حذف الرومات", "toggle", "on"),
  ("channel_delete_limit", "أقصى عدد حذف روم مسموح", "number", "3"),
  ("anti_channel_create", "حماية: إنشاء رومات جماعي", "toggle", "on"),
  ("channel_create_limit", "أقصى عدد إنشاء روم مسموح", "number", "6"),
  ("anti_role_delete", "حماية: حذف الرتب", "toggle", "on"),
  ("role_delete_limit", "أقصى عدد حذف رتبة مسموح", "number", "3"),
  ("anti_role_create", "حماية: إنشاء رتب جماعي", "toggle", "on"),
  ("role_create_limit", "أقصى عدد إنشاء رتب مسموح", "number", "6"),
  ("anti_ban", "حماية: الحظر الجماعي", "toggle", "on"),
  ("ban_limit", "أقصى عدد حظر مسموح", "number", "3"),
  ("anti_kick", "حماية: الطرد الجماعي", "toggle", "on"),
  ("kick_limit", "أقصى عدد طرد مسموح", "number", "3"),
  ("anti_webhook", "حماية: إنشاء Webhooks", "toggle", "on"),
  ("anti_bot_add", "حماية: إضافة بوتات غير مصرحة", "toggle", "on"),
  ("anti_everyone", "حماية: منع @everyone عن غير الإدارة", "toggle", "on"),
  ("mass_mention_limit", "أقصى عدد منشن في رسالة واحدة", "number", "8"),
  ("action_window", "نافذة عد العمليات بالثواني", "number", "10"),
  ("whitelist_role_ids", "رتب موثوقة (مستثناة من الحماية)", "roles", ""),
  ("whitelist_user_ids", "معرّفات أعضاء موثوقين (مفصولة بفواصل)", "text", "")]),
 ("status_ticket", "Tickets", "🎫", "active", "نظام تذاكر متعدد الفئات مع رتب دعم", [
  ("tickets_enabled", "تفعيل التذاكر", "toggle", "on"),
  ("ticket_category_id", "التصنيف الافتراضي للتذاكر", "category", ""),
  ("staff_role_ids", "رتب فريق الدعم الافتراضية", "roles", ""),
  ("ticket_panel_channel_id", "قناة نشر لوحة التذاكر", "channel", ""),
  ("max_open", "أقصى عدد تذاكر مفتوحة لكل عضو", "number", "1"),
  ("ticket_types_json", "فئات التذاكر", "ticket_types",
   '[{"key":"support","label":"تذكرة دعم فني","emoji":"🛠️","category_id":"","staff_role_ids":[],"notify_role_ids":[],"message":"أهلاً بك في الدعم الفني. اشرح المشكلة بالتفصيل."}]')]),
 ("suggestions", "Suggestions", "💡", "active", "صندوق اقتراحات مع قبول ورفض من الإدارة", [
  ("enabled", "تفعيل الاقتراحات", "toggle", "on"),
  ("channel_id", "قناة الاقتراحات", "channel", ""),
  ("log_channel_id", "قناة أرشيف القرارات", "channel", ""),
  ("staff_role_ids", "رتب تملك حق القبول والرفض", "roles", ""),
  ("embed_color", "لون الاقتراح", "color", "#5865F2")]),
 ("giveaways", "Giveaways", "🎉", "active", "مسابقات بمدة وفائزين وسحب تلقائي", [
  ("enabled", "تفعيل المسابقات", "toggle", "on"),
  ("channel_id", "قناة المسابقات الافتراضية", "channel", ""),
  ("notify_role_ids", "رتب يتم تنبيهها عند بدء المسابقة", "roles", "")]),
 ("music", "Music & Quran", "🎵", "active", "بوت موسيقى وقرآن بالرومات الصوتية: أغاني من يوتيوب وساوندكلاود وتلاوات قرآن مع أزرار تحكم وقائمة وختمة تلقائية", [
  ("enabled", "تفعيل الموسيقى والقرآن", "toggle", "on"),
  ("default_volume", "مستوى الصوت الافتراضي بالمئة (0-200)", "number", "60"),
  ("music_voice_channel_id", "روم الصوت الافتراضي (لو ما كان العضو بروم)", "channel", ""),
  ("allow_all_members", "السماح لكل الأعضاء بالتشغيل", "toggle", "on")]),
 ("adhkar", "Adhkar Room", "🕌", "active",
  "روم أذكار تلقائي — البوت يرسل ذكر ودعاء بروم الأذكار كل فترة تحددها، ويسوي الروم لحاله إذا ما موجود", [
  ("enabled", "تفعيل روم الأذكار", "toggle", "on"),
  ("interval_minutes", "كل كم دقيقة يرسل ذكر (من 5 إلى 1440)", "number", "60"),
  ("channel_id", "روم الأذكار (فاضي = البوت يسوي روم 🕌・أذكار لحاله)", "channel", "")]),
 ("custom_commands", "Custom Commands", "⌨️", "active", "أوامر مخصصة بالبادئة ترد برسائل جاهزة", [
  ("enabled", "تفعيل الأوامر المخصصة", "toggle", "on"),
  ("commands_json", "تعريف الأوامر", "custom_commands", "[]")]),
 ("embed", "Embed Builder", "📝", "active", "إنشاء رسائل Embed احترافية ونشرها", [
  ("channel_id", "قناة النشر", "channel", ""),
  ("title", "العنوان", "text", ""),
  ("description", "الوصف", "textarea", ""),
  ("color", "اللون", "color", "#5865F2"),
  ("image_url", "رابط صورة (اختياري)", "text", ""),
  ("footer", "نص التذييل (اختياري)", "text", "")]),
 ("starboard", "Starboard", "⭐", "active", "أرشفة الرسائل المميزة عند بلوغ عدد النجوم", [
  ("enabled", "تفعيل Starboard", "toggle", "off"),
  ("channel_id", "قناة Starboard", "channel", ""),
  ("threshold", "عدد ⭐ المطلوب", "number", "3")]),
 ("vip", "VIP Protection", "💎", "active", "تنبيه عند إزالة رتب VIP من أي عضو", [
  ("enabled", "تفعيل الحماية", "toggle", "off"),
  ("role_ids", "رتب VIP المحمية", "roles", "")]),
 ("temperature", "Temperature Channels", "🌡️", "active", "قناة تعرض درجة حرارة مدينة دورياً", [
  ("enabled", "تفعيل النظام", "toggle", "off"),
  ("channel_id", "قناة درجة الحرارة", "channel", ""),
  ("city", "اسم المدينة", "text", "Damascus"),
  ("format", "صيغة الاسم", "text", "🌡️ {temperature}°C")]),
 ("setup_server", "Server Setup", "🏗️", "active", "إنشاء السيرفر كاملاً بقوالب جاهزة وإعادة بناء", [
  ("authorized_user_ids", "معرّفات مستخدمين مصرح لهم بأوامر البناء (غير Owner)", "text", ""),
  ("template", "القالب الافتراضي", "setup_template", "gaming")]),
 ("server_settings", "Server Settings", "⚙️", "active", "إعدادات عامة للبوت في هذا السيرفر", [
  ("prefix", "بادئة الأوامر المخصصة", "text", "!"),
  ("language", "لغة ردود البوت", "language", "ar"),
  ("timezone", "المنطقة الزمنية", "timezone", "Europe/Stockholm")]),
 ("quality", "Quality", "✨", "active", "اللون الافتراضي لرسائل البوت", [
  ("embed_color", "لون Embed الافتراضي", "color", "#5865F2")]),
 ("panel_logs", "Control Panel Logs", "🖥️", "active", "سجل تغييرات لوحة التحكم", [
  ("enabled", "تفعيل سجل اللوحة", "toggle", "on")]),
 ("premium", "Get Premium", "👑", "external", "ميزات الاشتراك المدفوع — غير مربوطة: تحتاج جهة دفع خارجية", [
  ("enabled", "عرض حالة Premium", "toggle", "on")]),
 ("twitch", "Twitch Integration", "🟣", "active", "تنبيه فوري عند بدء البث على Twitch", [
  ("enabled", "تفعيل التكامل", "toggle", "off"), ("channel_id", "قناة التنبيهات", "channel", ""),
  ("username", "اسم قناة Twitch", "text", ""), ("client_id", "Twitch Client ID", "text", ""),
  ("notify_live", "تنبيه عند بدء البث", "toggle", "on"), ("mention_role_ids", "رتب يتم منشنها", "roles", ""),
  ("message", "نص التنبيه", "textarea", "🔴 {user} بث مباشر الآن على Twitch! {url}")]),
 ("youtube", "YouTube Integration", "▶️", "active", "تنبيه فوري عند بدء البث أو نشر فيديو جديد على YouTube", [
  ("enabled", "تفعيل التكامل", "toggle", "off"), ("channel_id", "قناة التنبيهات", "channel", ""),
  ("youtube_channel_id", "رابط قناة YouTube أو @المعرّف أو ID", "text", ""),
  ("notify_live", "تنبيه عند بدء البث", "toggle", "on"), ("notify_videos", "تنبيه عند نشر فيديو جديد", "toggle", "on"),
  ("mention_role_ids", "رتب يتم منشنها", "roles", ""),
  ("message", "نص التنبيه", "textarea", "▶️ {user} بدأ بثاً مباشراً على YouTube! {url}")]),
 ("kick", "Kick Integration", "🟢", "active", "تنبيه فوري عند بدء البث على Kick", [
  ("enabled", "تفعيل التكامل", "toggle", "off"), ("channel_id", "قناة التنبيهات", "channel", ""),
  ("username", "اسم قناة Kick", "text", ""),
  ("notify_live", "تنبيه عند بدء البث", "toggle", "on"), ("mention_role_ids", "رتب يتم منشنها", "roles", ""),
  ("message", "نص التنبيه", "textarea", "🟢 {user} بث مباشر الآن على Kick! {url}")]),
 ("overwolf", "Overwolf", "🎮", "external", "تكامل Overwolf — غير مربوط: يحتاج App ID خارجي", [
  ("enabled", "تفعيل التكامل", "toggle", "off"), ("app_id", "Overwolf App ID", "text", "")]),
]
MODULE_BY_KEY = {m[0]: m for m in MODULES}

# الاسم العربي الكامل لكل نظام (الاسم الإنجليزي هو العنصر الثاني في MODULES)
MODULE_TITLE_AR = {
 "adhkar": "روم الأذكار", "general_commands": "الأوامر العامة", "welcome": "الترحيب والمغادرة", "auto_roles": "الرتب التلقائية",
 "self_roles": "الرتب الذاتية", "colors": "نظام الألوان", "reaction_roles": "رتب التفاعلات",
 "leveling": "نظام المستويات", "tmp_responder": "الرد التلقائي على روابط TMP", "logs": "نظام السجلات",
 "moderator": "الإشراف والتحذيرات", "automod": "المراقبة التلقائية AutoMod", "anti_raid": "الحماية من الغارات",
 "protect": "الحماية والأمان Anti-Nuke", "status_ticket": "نظام التذاكر", "suggestions": "الاقتراحات",
 "giveaways": "المسابقات", "custom_commands": "الأوامر المخصصة", "embed": "منشئ الرسائل المنسقة",
 "music": "الموسيقى والقرآن",
 "starboard": "Starboard", "vip": "حماية رتب VIP", "temperature": "قناة درجة الحرارة",
 "setup_server": "إنشاء السيرفر Setup", "server_settings": "إعدادات السيرفر", "quality": "الجودة والألوان",
 "panel_logs": "سجل لوحة التحكم", "premium": "Premium", "twitch": "بث Twitch", "youtube": "بث YouTube",
 "kick": "بث Kick", "overwolf": "Overwolf",
}
MODULE_DESC_EN = {
 "general_commands": "Turn any slash command on or off for this server",
 "welcome": "Welcome and goodbye messages with image and color",
 "auto_roles": "Give roles automatically to new members",
 "self_roles": "Members pick their own roles from buttons or a select menu",
 "colors": "Color roles: the previous color is removed automatically",
 "reaction_roles": "Roles given by reacting to the panel message",
 "leveling": "XP and levels with level-up announcements",
 "tmp_responder": "Automatic reply to TruckersMP links",
 "logs": "16 independent log types, each with its own channel",
 "moderator": "Ban, kick, timeout and warnings with a full history",
 "automod": "Instant protection from spam, words, links and mass mentions",
 "anti_raid": "Detects, alerts and optionally locks down on mass joins",
 "protect": "Anti-nuke: channel/role deletion, mass bans, webhooks and bots",
 "status_ticket": "Multi-category tickets with support roles",
 "suggestions": "Suggestion box with accept/reject for staff",
 "giveaways": "Giveaways with duration, winners and automatic draw",
 "music": "Voice music player (YouTube/SoundCloud) and Quran recitations with buttons",
 "custom_commands": "Custom prefix commands with ready replies",
 "embed": "Build and publish professional embeds",
 "starboard": "Archive starred messages when they reach the threshold",
 "vip": "Alert when a VIP role is removed from a member",
 "temperature": "A channel that shows a city's temperature",
 "setup_server": "Build the whole server from templates",
 "server_settings": "General bot settings for this server",
 "quality": "Default color of the bot's messages",
 "panel_logs": "Control panel change log",
 "premium": "Paid subscription perks (not connected)",
 "twitch": "Instant alert when a Twitch stream goes live",
 "youtube": "Instant alert when a YouTube live stream or video starts",
 "kick": "Instant alert when a Kick stream goes live",
 "overwolf": "Overwolf integration (not connected)",
}

# تقسيم القائمة الجانبية في الداشبورد حسب الفئات
MODULE_GROUP_KEYS = [
    ("الأوامر والرسائل", ["general_commands", "custom_commands", "embed", "tmp_responder"]),
    ("عام", ["setup_server", "server_settings", "quality", "premium"]),
    ("الرتب والأعضاء", ["self_roles", "colors", "reaction_roles", "auto_roles", "leveling"]),
    ("الحماية والإشراف", ["moderator", "protect", "automod", "anti_raid", "vip"]),
    ("السجلات", ["logs", "panel_logs"]),
    ("التفاعل والمجتمع", ["adhkar", "welcome", "status_ticket", "suggestions", "giveaways", "starboard", "temperature"]),
    ("الموسيقى والقرآن", ["music"]),
    ("البث والتكاملات", ["youtube", "kick", "twitch", "overwolf"]),
]
GROUP_TITLE_EN = {
    "الأوامر والرسائل": "Commands & Messages", "عام": "General", "الرتب والأعضاء": "Roles & Members",
    "الحماية والإشراف": "Protection & Moderation", "السجلات": "Logs", "التفاعل والمجتمع": "Community",
    "الموسيقى والقرآن": "Music & Quran",
    "البث والتكاملات": "Streams & Integrations",
}


def module_groups():
    """يعيد قائمة (اسم الفئة، [أنظمة]) للقائمة الجانبية."""
    groups = []
    for name, keys in MODULE_GROUP_KEYS:
        items = [MODULE_BY_KEY[k] for k in keys if k in MODULE_BY_KEY]
        if items:
            groups.append((name, items))
    return groups


# أنواع السجلات الستة عشر: (مفتاح الحدث، الاسم العربي، إيموجي)
LOG_EVENTS = [
    ("message_edit", "تعديل الرسائل", "✏️"),
    ("message_delete", "حذف الرسائل", "🗑️"),
    ("member_join", "دخول الأعضاء", "📥"),
    ("member_leave", "مغادرة الأعضاء", "📤"),
    ("role_create", "إنشاء الرتب", "➕"),
    ("role_delete", "حذف الرتب", "➖"),
    ("role_update", "تعديل الرتب", "🔧"),
    ("channel_create", "إنشاء الرومات", "🏗️"),
    ("channel_delete", "حذف الرومات", "💨"),
    ("channel_update", "تعديل الرومات", "🔧"),
    ("voice", "الصوتيات", "🔊"),
    ("ban", "الحظر", "🔨"),
    ("unban", "فك الحظر", "♻️"),
    ("kick", "الطرد", "👢"),
    ("nickname", "تغيير الأسماء", "📛"),
    ("server", "إعدادات السيرفر", "🏠"),
]
LOG_EVENT_EN = {
    "message_edit": "Message Edit", "message_delete": "Message Delete", "member_join": "Member Join",
    "member_leave": "Member Leave", "role_create": "Role Create", "role_delete": "Role Delete",
    "role_update": "Role Update", "channel_create": "Channel Create", "channel_delete": "Channel Delete",
    "channel_update": "Channel Update", "voice": "Voice", "ban": "Ban", "unban": "Unban", "kick": "Kick",
    "nickname": "Nickname", "server": "Server Settings",
}

SETUP_TEMPLATES = {"gaming": "القيمنق الكامل عربي", "roblox": "الروبلوكس عربي",
                   "military": "العسكري عربي", "community": "المجتمع عربي"}

# ---------------------------------------------------------------------------
# SQLite layer — كاتب خلفي واحد + قراءة من الذاكرة
# ---------------------------------------------------------------------------

_SCHEMA = (
 """CREATE TABLE IF NOT EXISTS config(
      guild_id TEXT PRIMARY KEY, welcome_enabled INTEGER DEFAULT 1,
      welcome_channel TEXT DEFAULT '👋・welcome', anti_spam INTEGER DEFAULT 1,
      spam_limit INTEGER DEFAULT 6, spam_window INTEGER DEFAULT 8)""",
 """CREATE TABLE IF NOT EXISTS logs(
      id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT, event TEXT, detail TEXT, created TEXT)""",
 """CREATE TABLE IF NOT EXISTS module_settings(
      guild_id TEXT NOT NULL, module_key TEXT NOT NULL, settings_json TEXT NOT NULL DEFAULT '{}',
      updated_at TEXT NOT NULL, PRIMARY KEY(guild_id,module_key))""",
 """CREATE TABLE IF NOT EXISTS member_xp(
      guild_id TEXT NOT NULL, user_id TEXT NOT NULL, xp INTEGER NOT NULL DEFAULT 0,
      level INTEGER NOT NULL DEFAULT 0, last_message REAL NOT NULL DEFAULT 0,
      PRIMARY KEY(guild_id,user_id))""",
 """CREATE TABLE IF NOT EXISTS warnings(
      id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT NOT NULL, user_id TEXT NOT NULL,
      moderator_id TEXT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL)""",
 """CREATE TABLE IF NOT EXISTS giveaways(
      id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT NOT NULL, channel_id TEXT NOT NULL,
      prize TEXT NOT NULL, winners INTEGER NOT NULL DEFAULT 1, end_time REAL NOT NULL,
      host_id TEXT NOT NULL, message_id TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'active')""",
 """CREATE TABLE IF NOT EXISTS suggestions(
      id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT NOT NULL, author_id TEXT NOT NULL,
      content TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', message_id TEXT DEFAULT '',
      channel_id TEXT DEFAULT '', created TEXT NOT NULL)""",
 """CREATE TABLE IF NOT EXISTS starboard_entries(
      guild_id TEXT NOT NULL, source_message_id TEXT NOT NULL, starboard_message_id TEXT NOT NULL,
      PRIMARY KEY(guild_id, source_message_id))""",
 """CREATE TABLE IF NOT EXISTS stats_messages(
      guild_id TEXT NOT NULL, day TEXT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY(guild_id, day))""",
 """CREATE TABLE IF NOT EXISTS managed_resources(
      guild_id TEXT NOT NULL, kind TEXT NOT NULL, object_id TEXT NOT NULL, name TEXT,
      PRIMARY KEY(guild_id, kind, object_id))""",
 """CREATE TABLE IF NOT EXISTS kv(
      guild_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL DEFAULT '{}',
      updated_at TEXT NOT NULL, PRIMARY KEY(guild_id, key))""",
 """CREATE TABLE IF NOT EXISTS bot_guilds(
      guild_id TEXT PRIMARY KEY, name TEXT, icon TEXT DEFAULT '',
      members INTEGER DEFAULT 0, joined_at TEXT, updated_at TEXT)""",
 """CREATE TABLE IF NOT EXISTS bot_guild_events(
      id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id TEXT, name TEXT,
      action TEXT, detail TEXT DEFAULT '', members INTEGER DEFAULT 0, created TEXT)""",
 "CREATE INDEX IF NOT EXISTS idx_logs_guild ON logs(guild_id, id)",
 "CREATE INDEX IF NOT EXISTS idx_warnings_guild ON warnings(guild_id, user_id)",
 "CREATE INDEX IF NOT EXISTS idx_xp_guild ON member_xp(guild_id, xp)",
 "CREATE INDEX IF NOT EXISTS idx_bot_events ON bot_guild_events(id DESC)",
)

_INIT_DONE = False
_INIT_LOCK = threading.Lock()
_LOCK = threading.RLock()          # يقفل كاش الإعدادات وXP والإحصائيات
_LOAD_LOCK = threading.Lock()
_SETTINGS: dict = {}               # (guild_id, module_key) -> dict
_KV: dict = {}                     # (guild_id, key) -> value
_LOADED: set = set()               # السيرفرات التي حُمّلت إعداداتها كاملة
_XP: dict = {}                     # (guild_id, user_id) -> {"xp","level","last","dirty"}
_STATS: dict = {}                  # (guild_id, day) -> عدد الرسائل غير المحفوظ
_Q: "queue.Queue" = queue.Queue()  # كاتب خلفي واحد لكل عمليات الكتابة
_WRITER = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_db():
    """ينشئ الجداول والفهارس مرة واحدة، ويفعّل وضع WAL لقراءة أسرع دون حجب."""
    global _INIT_DONE
    if _INIT_DONE:
        return
    with _INIT_LOCK:
        if _INIT_DONE:
            return
        con = sqlite3.connect(DB, timeout=30)
        try:
            try:
                con.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass
            for stmt in _SCHEMA:
                con.execute(stmt)
            con.commit()
        finally:
            con.close()
        _INIT_DONE = True


def db():
    """اتصال جديد — يجب إغلاقه من المستدعي. يضمن وجود الجداول مرة واحدة في العملية."""
    init_db()
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=15000")
    return con


def reset_cache():
    """لاختبارات الوحدة فقط: يفرّغ الكاش وينسى أن الجداول أُنشئت."""
    global _INIT_DONE
    with _LOCK:
        _SETTINGS.clear(); _KV.clear(); _LOADED.clear(); _XP.clear(); _STATS.clear()
    with _INIT_LOCK:
        _INIT_DONE = False


def use_database(path):
    """لاختبارات الوحدة فقط: يوجّه طبقة البيانات إلى ملف مؤقت."""
    global DB, _INIT_DONE
    flush_writes(2)
    DB = path
    reset_cache()


def _ensure_writer():
    global _WRITER
    with _INIT_LOCK:
        if _WRITER is None or not _WRITER.is_alive():
            _WRITER = threading.Thread(target=_writer_loop, name="xg-db-writer", daemon=True)
            _WRITER.start()


def _writer_loop():
    con = None
    pending = False
    while True:
        item = _Q.get()
        if isinstance(item, threading.Event):
            # طلب التأكد من الكتابة (flush)
            if con is not None and pending:
                try:
                    con.commit()
                except sqlite3.Error:
                    log.exception("فشل حفظ البيانات المعلّقة")
                pending = False
            item.set()
            continue
        try:
            if con is None:
                con = db()
                con.execute("PRAGMA synchronous=NORMAL")
            item(con)
            pending = True
            if _Q.empty():
                con.commit()
                pending = False
        except Exception:
            log.exception("فشلت عملية كتابة في قاعدة البيانات")
            try:
                if con is not None:
                    con.rollback()
            except sqlite3.Error:
                pass
            pending = False


def _submit(fn):
    _ensure_writer()
    _Q.put(fn)


def flush_writes(timeout: float = 10.0) -> bool:
    """ينتظر حتى تُكتب كل العمليات المعلّقة — يُستدعى قبل تأكيد الحفظ في الداشبورد."""
    if _WRITER is None:
        return True
    ev = threading.Event()
    _Q.put(ev)
    return ev.wait(timeout)


def db_read(fn):
    """قراءة متزامنة باتصال مستقل: fn(con) -> result."""
    con = db()
    try:
        return fn(con)
    finally:
        con.close()


async def db_call(fn):
    """ينفّذ دالة قاعدة بيانات متزامنة في خيط جانبي كي لا تعرقل حلقة البوت."""
    def run():
        con = db()
        try:
            out = fn(con)
            con.commit()
            return out
        finally:
            con.close()
    return await asyncio.to_thread(run)


def _field_defaults(key):
    return {f[0]: f[3] for f in MODULE_BY_KEY[key][5]}


def _load_guild(gid: str) -> None:
    """يحمّل كل إعدادات السيرفر في الذاكرة مرة واحدة."""
    if gid in _LOADED:
        return
    with _LOAD_LOCK:
        if gid in _LOADED:
            return
        con = db()
        try:
            rows = con.execute(
                "SELECT module_key, settings_json FROM module_settings WHERE guild_id=?", (gid,)).fetchall()
            kv_rows = con.execute("SELECT key, value FROM kv WHERE guild_id=?", (gid,)).fetchall()
        finally:
            con.close()
        with _LOCK:
            for r in rows:
                try:
                    stored = json.loads(r["settings_json"])
                except (ValueError, TypeError):
                    continue
                if not isinstance(stored, dict):
                    continue
                module = MODULE_BY_KEY.get(r["module_key"])
                merged = _field_defaults(r["module_key"]) if module else {}
                merged.update(stored)
                _SETTINGS[(gid, r["module_key"])] = merged
            for r in kv_rows:
                try:
                    _KV[(gid, r["key"])] = json.loads(r["value"])
                except (ValueError, TypeError):
                    continue
            _LOADED.add(gid)


def preload_guild(gid):
    try:
        _load_guild(str(gid))
    except Exception:
        log.exception("تعذر تحميل إعدادات السيرفر %s", gid)


async def preload_guild_async(gid):
    try:
        await asyncio.to_thread(_load_guild, str(gid))
    except Exception:
        log.exception("تعذر تحميل إعدادات السيرفر %s", gid)


def get_module_settings(gid, key):
    if key not in MODULE_BY_KEY:
        raise KeyError(key)
    gid = str(gid)
    _load_guild(gid)
    cached = _SETTINGS.get((gid, key))
    if cached is None:
        with _LOCK:
            cached = _SETTINGS.setdefault((gid, key), _field_defaults(key))
    return dict(cached)


def save_module_settings(gid, key, settings):
    """يحدّث الكاش فوراً ويكتب في قاعدة البيانات عبر الكاتب الخلفي (دون حجب)."""
    if key not in MODULE_BY_KEY:
        raise KeyError(key)
    gid = str(gid)
    _load_guild(gid)
    merged = _field_defaults(key)
    if isinstance(settings, dict):
        merged.update(settings)
    with _LOCK:
        _SETTINGS[(gid, key)] = dict(merged)
    payload = json.dumps(merged, ensure_ascii=False)
    stamp = _now_iso()

    def write(con):
        con.execute("""INSERT INTO module_settings(guild_id,module_key,settings_json,updated_at)
          VALUES(?,?,?,?) ON CONFLICT(guild_id,module_key) DO UPDATE SET
          settings_json=excluded.settings_json,updated_at=excluded.updated_at""", (gid, key, payload, stamp))
    _submit(write)
    return merged


def update_settings(gid, key, **changes):
    """يعدّل حقولاً محددة فقط ويحفظ الباقي كما هو."""
    current = get_module_settings(gid, key)
    current.update(changes)
    return save_module_settings(gid, key, current)


def setting(gid, key, field):
    return get_module_settings(gid, key).get(field, "")


def is_on(value) -> bool:
    return str(value).strip().lower() in ("on", "1", "true", "yes")


def module_enabled(gid, key) -> bool:
    s = get_module_settings(gid, key)
    return is_on(s.get("enabled")) or is_on(s.get("tickets_enabled"))


def enabled_modules_for(gid):
    """مجموعة مفاتيح الأنظمة المفعّلة فعلياً لسيرفر — تُغذي القائمة الجانبية."""
    gid = str(gid)
    _load_guild(gid)
    out = set()
    for key in MODULE_BY_KEY:
        s = _SETTINGS.get((gid, key))
        if s is None:
            s = _field_defaults(key)
        if is_on(s.get("enabled")) or is_on(s.get("tickets_enabled")):
            out.add(key)
    return out


def command_states(settings) -> dict:
    """حالة تشغيل كل أمر عام {key: bool} — أي أمر جديد غير محفوظ يُعدّ مفعّلاً."""
    state = {k: True for k, _, _ in GENERAL_COMMANDS}
    if not is_on(settings.get("enabled")):
        return {k: False for k in state}
    for item in parse_json_list(settings.get("commands_json", "[]"), 200):
        key = str(item.get("key", ""))
        if key in state:
            state[key] = str(item.get("on", "1")).strip().lower() in ("1", "on", "true")
    return state


def get_kv(gid, key, default=None):
    gid = str(gid)
    _load_guild(gid)
    with _LOCK:
        return _KV.get((gid, key), default)


def set_kv(gid, key, value):
    gid = str(gid)
    _load_guild(gid)
    with _LOCK:
        _KV[(gid, key)] = value
    payload = json.dumps(value, ensure_ascii=False)
    stamp = _now_iso()

    def write(con):
        con.execute("""INSERT INTO kv(guild_id,key,value,updated_at) VALUES(?,?,?,?)
          ON CONFLICT(guild_id,key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
                    (gid, key, payload, stamp))
    _submit(write)


def migrate_legacy_modules(gid):
    """ترحيل بيانات النسخ القديمة إلى الحقول الجديدة — يعمل مرة عند إقلاع البوت.

    القديم: self_roles كان يخزن الرتب في role_ids نص مفصول بفواصل.
    الجديد: self_roles_json قائمة عناصر [{role_id,label,description,emoji}].
    """
    try:
        cfg = get_module_settings(gid, "self_roles")
    except KeyError:
        return
    try:
        items = json.loads(str(cfg.get("self_roles_json", "[]") or "[]"))
    except ValueError:
        items = []
    legacy = [x.strip() for x in str(cfg.get("role_ids", "")).split(",") if x.strip().isdigit()]
    if not items and legacy:
        cfg["self_roles_json"] = json.dumps(
            [{"role_id": rid, "label": "", "description": "", "emoji": ""} for rid in legacy],
            ensure_ascii=False)
        save_module_settings(gid, "self_roles", cfg)


# ---------------------------------------------------------------------------
# config القديم (يبقى للتوافق)
# ---------------------------------------------------------------------------

def get_config(gid):
    def read(con):
        row = con.execute("SELECT * FROM config WHERE guild_id=?", (str(gid),)).fetchone()
        if not row:
            con.execute("INSERT OR IGNORE INTO config(guild_id) VALUES(?)", (str(gid),))
            con.commit()
            row = con.execute("SELECT * FROM config WHERE guild_id=?", (str(gid),)).fetchone()
        return dict(row)
    return db_read(read)


def save_config(gid, welcome_enabled, welcome_channel, anti_spam):
    def write(con):
        con.execute("""INSERT INTO config(guild_id,welcome_enabled,welcome_channel,anti_spam)
          VALUES(?,?,?,?) ON CONFLICT(guild_id) DO UPDATE SET
          welcome_enabled=excluded.welcome_enabled,welcome_channel=excluded.welcome_channel,
          anti_spam=excluded.anti_spam""",
                    (str(gid), int(welcome_enabled), welcome_channel, int(anti_spam)))
    db_read(write)


# ---------------------------------------------------------------------------
# سجل الأحداث والتحذيرات والخبرة والإحصائيات
# ---------------------------------------------------------------------------

def log_event(gid, event, detail):
    # احترام مفتاح سجل لوحة التحكم: عند إيقافه لا يُكتب أي حدث للقاعدة
    try:
        if not is_on(get_module_settings(gid, "panel_logs").get("enabled")):
            return
    except Exception:
        pass
    text = str(detail)[:2000]
    stamp = _now_iso()

    def write(con):
        con.execute("INSERT INTO logs(guild_id,event,detail,created) VALUES(?,?,?,?)",
                    (str(gid), str(event)[:64], text, stamp))
    _submit(write)


def recent_logs(gid, limit=12):
    def read(con):
        rows = con.execute("SELECT event, detail, created FROM logs WHERE guild_id=? ORDER BY id DESC LIMIT ?",
                           (str(gid), int(limit))).fetchall()
        return [dict(r) for r in rows]
    return db_read(read)


# ---------------------------------------------------------------------------
# تتبع حي لسيرفرات البوت — يدخل أو يطلع البوت من أي سيرفر يتحدث السجل فوراً
# ---------------------------------------------------------------------------

def bot_guild_upsert(gid, name, icon="", members=0, joined_at=None):
    """يحفظ/يحدّث سيرفراً من سيرفرات البوت في جدول bot_guilds."""
    stamp = joined_at or _now_iso()

    def write(con):
        con.execute(
            "INSERT INTO bot_guilds(guild_id,name,icon,members,joined_at,updated_at) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET name=excluded.name, icon=excluded.icon, "
            "members=excluded.members, updated_at=excluded.updated_at",
            (str(gid), str(name)[:200], str(icon or "")[:200], int(members or 0), stamp, _now_iso()))
    _submit(write)


def bot_guild_delete(gid):
    def write(con):
        con.execute("DELETE FROM bot_guilds WHERE guild_id=?", (str(gid),))
    _submit(write)


def bot_guilds_all():
    """كل السيرفرات المسجلة للبوت — تعمل حتى وقت البوت غير متصل."""
    def read(con):
        rows = con.execute(
            "SELECT guild_id, name, icon, members, joined_at, updated_at "
            "FROM bot_guilds ORDER BY joined_at DESC").fetchall()
        return [dict(r) for r in rows]
    return db_read(read)


def bot_guilds_sync(live_guilds):
    """مزامنة كاملة مع قائمة bot.guilds عند بدء التشغيل:
    يضيف الناقص ويحذف المتبقي — بدون تسجيل أحداث وهمية.
    كتابة مباشرة مع commit صريح (db_read لا يكتب لأنه بدون commit)."""
    stamp = _now_iso()

    def run(con):
        live_ids = set()
        for g in live_guilds:
            gid = str(g["id"])
            live_ids.add(gid)
            con.execute(
                "INSERT INTO bot_guilds(guild_id,name,icon,members,joined_at,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(guild_id) DO UPDATE SET name=excluded.name, icon=excluded.icon, "
                "members=excluded.members, updated_at=excluded.updated_at",
                (gid, str(g.get("name", ""))[:200], str(g.get("icon", "") or "")[:200],
                 int(g.get("members", 0) or 0), stamp, stamp))
        stale = [row[0] for row in con.execute("SELECT guild_id FROM bot_guilds").fetchall()
                 if row[0] not in live_ids]
        for gid in stale:
            con.execute("DELETE FROM bot_guilds WHERE guild_id=?", (gid,))
        return len(stale)

    con = db()
    try:
        out = run(con)
        con.commit()
        return out
    except sqlite3.Error:
        return 0
    finally:
        con.close()


def bot_event_add(gid, name, action, detail="", members=0):
    """يسجل حدثاً حياً: join / leave / rename / avatar / welcome_message…"""
    def write(con):
        con.execute(
            "INSERT INTO bot_guild_events(guild_id,name,action,detail,members,created) VALUES(?,?,?,?,?,?)",
            (str(gid), str(name)[:200], str(action)[:32], str(detail)[:300],
             int(members or 0), _now_iso()))
    _submit(write)


def bot_events_recent(limit=15):
    def read(con):
        rows = con.execute(
            "SELECT guild_id, name, action, detail, members, created "
            "FROM bot_guild_events ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]
    return db_read(read)


def log_channel_for(guild, settings, event_key):
    """روم السجل الخاص بنوع الحدث، أو الروم الافتراضي إن لم يُحدد.

    يعيد None إن كان الروم غير موجود أو مخفياً عن البوت أو لا يستطيع الإرسال فيه
    (لا يستورد discord: يعتمد على guild.get_channel و permissions_for فقط).
    """
    def pick(raw):
        raw = str(raw or "").strip()
        if not raw.isdigit():
            return None
        try:
            channel = guild.get_channel(int(raw)) or guild.get_thread(int(raw))
        except Exception:
            return None
        if channel is None or not hasattr(channel, "send"):
            return None
        if str(getattr(channel, "name", "") or "").strip().lower() in ("___hidden___", "__hidden__", "hidden"):
            return None
        me = getattr(guild, "me", None)
        if me is not None:
            try:
                perms = channel.permissions_for(me)
            except Exception:
                return channel
            if not (perms.view_channel and perms.send_messages):
                return None
        return channel
    return pick(settings.get(f"{event_key}_channel_id")) or pick(settings.get("channel_id"))


async def add_warning(guild_id, user_id, moderator_id, reason):
    """يسجّل تحذيراً دون تعطيل حلقة البوت ويعيد مجموع تحذيرات العضو بعده — للأوامر وAutoMod."""
    return await db_call(_warning_insert, guild_id, user_id, moderator_id, reason)


def _warning_insert(con, gid, user_id, moderator_id, reason):
    con.execute("INSERT INTO warnings(guild_id,user_id,moderator_id,reason,created) VALUES(?,?,?,?,?)",
                (str(gid), str(user_id), str(moderator_id), str(reason)[:1000], _now_iso()))
    row = con.execute("SELECT COUNT(*) AS c FROM warnings WHERE guild_id=? AND user_id=?",
                      (str(gid), str(user_id))).fetchone()
    return int(row["c"])


def count_warnings(gid, user_id) -> int:
    def read(con):
        row = con.execute("SELECT COUNT(*) AS c FROM warnings WHERE guild_id=? AND user_id=?",
                          (str(gid), str(user_id))).fetchone()
        return int(row["c"])
    return db_read(read)


def warning_rows(gid, user_id=None, limit=50):
    def read(con):
        if user_id is None:
            rows = con.execute("SELECT * FROM warnings WHERE guild_id=? ORDER BY id DESC LIMIT ?",
                               (str(gid), int(limit))).fetchall()
        else:
            rows = con.execute("SELECT * FROM warnings WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT ?",
                               (str(gid), str(user_id), int(limit))).fetchall()
        return [dict(r) for r in rows]
    return db_read(read)


def clear_warnings(gid, user_id) -> int:
    def write(con):
        cur = con.execute("DELETE FROM warnings WHERE guild_id=? AND user_id=?", (str(gid), str(user_id)))
        con.commit()
        return cur.rowcount
    return db_read(write)


def level_from_xp(xp) -> int:
    """نفس معادلة النسخة السابقة: المستوى = الجذر التربيعي للخبرة ÷ 5."""
    try:
        return int(max(0, int(xp)) ** 0.5 // 5)
    except (ValueError, TypeError):
        return 0


def award_xp(gid, user_id, amount, cooldown):
    """يضيف خبرة في الذاكرة. يعيد (أُضيفت؟، المستوى الجديد عند الارتقاء وإلا None، المستوى الحالي)."""
    key = (str(gid), str(user_id))
    now = time.time()
    with _LOCK:
        row = _XP.get(key)
    if row is None:
        def read(con):
            return con.execute("SELECT xp, level, last_message FROM member_xp WHERE guild_id=? AND user_id=?",
                               key).fetchone()
        base = db_read(read)
        row = {"xp": int(base["xp"]) if base else 0, "level": int(base["level"]) if base else 0,
               "last": float(base["last_message"]) if base else 0.0, "dirty": False}
        with _LOCK:
            row = _XP.setdefault(key, row)
    with _LOCK:
        try:
            cooldown = float(cooldown)
        except (ValueError, TypeError):
            cooldown = 0
        if cooldown > 0 and now - row["last"] < cooldown:
            return False, None, row["level"]
        try:
            row["xp"] += int(amount)
        except (ValueError, TypeError):
            row["xp"] += 0
        row["last"] = now
        new_level = level_from_xp(row["xp"])
        leveled = new_level > row["level"]
        if leveled:
            row["level"] = new_level
        row["dirty"] = True
        return True, (new_level if leveled else None), new_level


def flush_xp():
    """يكتب كل خبرة غير محفوظة في قاعدة البيانات — بدون حجب حلقة البوت."""
    with _LOCK:
        dirty = [(k[0], k[1], int(v["xp"]), int(v["level"]), float(v["last"]))
                 for k, v in _XP.items() if v.get("dirty")]
        for v in _XP.values():
            v["dirty"] = False
    if not dirty:
        return 0

    def write(con):
        con.executemany("""INSERT INTO member_xp(guild_id,user_id,xp,level,last_message) VALUES(?,?,?,?,?)
          ON CONFLICT(guild_id,user_id) DO UPDATE SET xp=excluded.xp, level=excluded.level,
          last_message=excluded.last_message""", dirty)
    _submit(write)
    return len(dirty)


def xp_snapshot(gid) -> dict:
    """{user_id: (xp, level)} من قاعدة البيانات + ما في الذاكرة (للوحة المتصدرين)."""
    gid = str(gid)

    def read(con):
        rows = con.execute("SELECT user_id, xp, level FROM member_xp WHERE guild_id=?", (gid,)).fetchall()
        return {str(r["user_id"]): (int(r["xp"]), int(r["level"])) for r in rows}
    out = db_read(read)
    with _LOCK:
        for (g, uid), v in _XP.items():
            if g == gid:
                out[uid] = (int(v["xp"]), int(v["level"]))
    return out


def leaderboard(gid, limit=10) -> list:
    snap = xp_snapshot(gid)
    rows = [{"user_id": u, "xp": x, "level": l} for u, (x, l) in snap.items() if x > 0]
    rows.sort(key=lambda r: (-r["xp"], r["user_id"]))
    return rows[:int(limit)]


def bump_stats(gid):
    key = (str(gid), datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    with _LOCK:
        _STATS[key] = _STATS.get(key, 0) + 1


def flush_stats():
    with _LOCK:
        items = list(_STATS.items())
        _STATS.clear()
    if not items:
        return 0

    def write(con):
        con.executemany("""INSERT INTO stats_messages(guild_id,day,count) VALUES(?,?,?)
          ON CONFLICT(guild_id,day) DO UPDATE SET count=count+excluded.count""",
                        [(g, d, c) for (g, d), c in items])
    _submit(write)
    return len(items)


def flush_buffers():
    """يكتب الخبرة والإحصائيات المعلّقة — يُستدعى دورياً وعند الإيقاف. يعيد (xp, إحصائيات, تم الحفظ؟)."""
    try:
        xp = flush_xp()
        stats = flush_stats()
        ok = flush_writes(5)
        return xp, stats, ok
    except Exception:
        log.exception("فشل حفظ البيانات المؤقتة")
        return 0, 0, False


# ---------------------------------------------------------------------------
# أدوات عامة
# ---------------------------------------------------------------------------

_LIST_SPLIT = re.compile(r"[,،;؛|\n]+|\s{2,}")
_DIACRITICS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u200b-\u200f\u0640]")


def split_list(raw) -> list:
    """يفصل قائمة كلمات/معرّفات: فاصلة عربية أو إنجليزية، فاصلة منقوطة، شرطة، سطر جديد، أو مسافات متعددة."""
    if raw is None:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [p.strip() for p in _LIST_SPLIT.split(str(raw)) if p.strip()]


def normalize_text(text) -> str:
    """توحيد النص العربي للمطابقة: إزالة التشكيل وتوحيد الهمزات والتاء المربوطة."""
    s = str(text or "").lower()
    s = _DIACRITICS.sub("", s)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه"), ("ؤ", "و"), ("ئ", "ي")):
        s = s.replace(a, b)
    return s


def contains_phrase(text, phrase) -> bool:
    """مطابقة كلمة/عبارة مع حدود الكلمة (لا تلتقط جزءاً من كلمة أطول)."""
    p = normalize_text(phrase)
    if not p:
        return False
    return re.search(rf"(?<!\w){re.escape(p)}(?!\w)", normalize_text(text)) is not None


def parse_json_list(raw, max_items=50):
    """يحوّل حقل JSON نصياً إلى قائمة قواميس آمنة."""
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            return []
        return [x for x in items if isinstance(x, dict)][:max_items]
    except (ValueError, TypeError):
        return []


def clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        n = int(float(str(value).strip()))
    except (ValueError, TypeError):
        return default
    return max(lo, min(hi, n))


def quality_color(gid):
    """اللون الافتراضي لرسائل البوت من وحدة Quality."""
    return hex_to_color(get_module_settings(gid, "quality").get("embed_color", "#5865F2"))


def hex_to_color(raw, fallback=DEFAULT_EMBED_COLOR):
    try:
        return int(str(raw).lstrip("#")[:6], 16)
    except (ValueError, TypeError, IndexError):
        return fallback


def sanitize_command_name(name):
    return re.sub(r"[^a-z0-9_-]", "", str(name).lower())[:24]


def tz_for(gid):
    raw = str(get_module_settings(gid, "server_settings").get("timezone", "") or "").strip()
    if raw and ZoneInfo is not None:
        try:
            return ZoneInfo(raw)
        except Exception:
            pass
    return timezone.utc


def fmt_time(gid, dt=None) -> str:
    """وقت مقروء بمنطقة السيرفر الزمنية: 2026-11-25 14:03"""
    dt = dt or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz_for(gid)).strftime("%Y-%m-%d %H:%M")


def guild_language(gid, default="ar") -> str:
    """لغة ردود البوت في السيرفر: ar أو en."""
    try:
        raw = str(get_module_settings(gid, "server_settings").get("language", default) or default).lower()
    except Exception:
        raw = default
    return "en" if raw.startswith("en") else "ar"
