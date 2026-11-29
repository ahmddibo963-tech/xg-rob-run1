# -*- coding: utf-8 -*-
"""XG ROB RUN — Self Assign Roles + Colors System + Game roles panel.

- لوحة رتب ذاتية بطريقتين: أزرار (تبديل) أو قائمة منسدلة (مزامنة الاختيار مع رتب العضو).
- لوحة ألوان: اختيار لون مع إزالة اللون السابق تلقائياً حسب الإعدادات.
- لوحة رتب الألعاب (نفس معرّفات الأزرار السابقة حتى تعمل اللوحات المنشورة أصلاً).
- كل اللوحات تُحدَّث في نفس الرسالة عند إعادة النشر من لوحة التحكم (لا رسائل مكررة).
"""
import json

import discord
from discord import app_commands
from discord.ext import commands

from xg_core import (
    GAMES, GAME_EMOJI, GAME_ROLE_NAMES, get_module_settings, save_module_settings,
    hex_to_color, parse_json_list,
)


def _emoji(raw):
    raw = str(raw or "").strip()
    if not raw:
        return None
    try:
        return discord.PartialEmoji.from_str(raw)
    except Exception:
        return None


def _ephemeral(interaction, text):
    if not interaction.response.is_done():
        return interaction.response.send_message(text, ephemeral=True)
    return interaction.followup.send(text, ephemeral=True)


# ---------------------------------------------------------------------------
# Game roles panel (نفس custom_id القديم: game:<name>)
# ---------------------------------------------------------------------------

class GameButton(discord.ui.Button):
    def __init__(self, game):
        super().__init__(label=game, emoji=GAME_EMOJI[game], style=discord.ButtonStyle.secondary,
                         custom_id="game:" + game)
        self.game = game

    async def callback(self, interaction: discord.Interaction):
        if not isinstance(interaction.user, discord.Member):
            return
        name = GAME_ROLE_NAMES[self.game]
        role = discord.utils.get(interaction.guild.roles, name=name)
        if not role:
            return await _ephemeral(interaction, "رتبة اللعبة غير موجودة. شغّل /setup.")
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role, reason="Self-selected game role")
                msg = f"تمت إزالة رتبة {name}"
            else:
                await interaction.user.add_roles(role, reason="Self-selected game role")
                msg = f"تمت إضافة رتبة {name}"
            await _ephemeral(interaction, msg)
        except discord.Forbidden:
            await _ephemeral(interaction, "لا أملك صلاحية إدارة هذه الرتبة. ارفع رتبة البوت فوقها.")


class GameView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for g in GAMES:
            self.add_item(GameButton(g))


# ---------------------------------------------------------------------------
# Self Assign Roles
# ---------------------------------------------------------------------------

def self_role_entries(gid):
    cfg = get_module_settings(gid, "self_roles")
    items = parse_json_list(cfg.get("self_roles_json", "[]"), max_items=25)
    out = []
    for item in items:
        rid = str(item.get("role_id", ""))
        if rid.isdigit():
            out.append({
                "role_id": rid,
                "label": str(item.get("label", ""))[:80],
                "description": str(item.get("description", ""))[:100],
                "emoji": str(item.get("emoji", ""))[:16],
            })
    return out


class SelfRoleButton(discord.ui.Button):
    def __init__(self, guild_id, entry, guild=None):
        role = guild.get_role(int(entry["role_id"])) if guild is not None else None
        label = str(entry.get("label", "")).strip() or (role.name if role else "رتبة")
        super().__init__(label=label[:80],
                         emoji=_emoji(entry["emoji"]),
                         style=discord.ButtonStyle.secondary,
                         custom_id=f"xgself:{guild_id}:{entry['role_id']}")
        self.role_id = entry["role_id"]

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        member = interaction.user
        if guild is None or not isinstance(member, discord.Member):
            return await _ephemeral(interaction, "هذا الزر يعمل داخل السيرفر فقط.")
        allowed = {e["role_id"] for e in self_role_entries(guild.id)}
        if self.role_id not in allowed:
            return await _ephemeral(interaction, "هذه الرتبة لم تعد متاحة. اطلب من الإدارة تحديث اللوحة.")
        role = guild.get_role(int(self.role_id))
        if role is None:
            return await _ephemeral(interaction, "الرتبة غير موجودة في السيرفر. حدّث اللوحة من لوحة التحكم.")
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="Self roles panel")
                return await _ephemeral(interaction, f"تمت إزالة رتبة **{role.name}**")
            await member.add_roles(role, reason="Self roles panel")
            await _ephemeral(interaction, f"تمت إضافة رتبة **{role.name}**")
        except discord.Forbidden:
            await _ephemeral(interaction, "لا أملك صلاحية إدارة هذه الرتبة. يجب أن تكون رتبة البوت أعلى منها.")


class SelfRolesButtonsView(discord.ui.View):
    """أزرار ثابتة تعمل بعد إعادة التشغيل (persistent view لكل سيرفر)."""

    def __init__(self, guild_id, entries=None, guild=None):
        super().__init__(timeout=None)
        entries = entries if entries is not None else self_role_entries(guild_id)
        for entry in entries[:25]:
            self.add_item(SelfRoleButton(guild_id, entry, guild=guild))


class SelfRolesSelectView(discord.ui.View):
    """قائمة منسدلة مزامنة: القيم المحددة = الرتب المطلوبة، والباقي يُزال."""

    def __init__(self, guild_id, entries=None, guild=None):
        super().__init__(timeout=None)
        self.guild_id = str(guild_id)
        entries = entries if entries is not None else self_role_entries(guild_id)
        options = []
        for e in entries[:25]:
            role = guild.get_role(int(e["role_id"])) if guild is not None else None
            label = str(e.get("label", "")).strip() or (role.name if role else "رتبة")
            options.append(discord.SelectOption(label=label[:100],
                                                value=e["role_id"],
                                                description=e["description"] or None,
                                                emoji=_emoji(e["emoji"])))
        select = discord.ui.Select(placeholder="اختر رتبك ثم اضغط الإرسال",
                                   min_values=0, max_values=max(1, len(options)),
                                   options=options or [discord.SelectOption(label="لا توجد رتب متاحة", value="none")],
                                   custom_id=f"xgselfsel:{guild_id}")
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        member = interaction.user
        if guild is None or not isinstance(member, discord.Member):
            return await _ephemeral(interaction, "هذه القائمة تعمل داخل السيرفر فقط.")
        entries = self_role_entries(guild.id)
        allowed = {e["role_id"]: e for e in entries}
        if "none" in self.children[0].values:
            wanted = set()
        else:
            wanted = {v for v in self.children[0].values if v in allowed}
        if not allowed:
            return await _ephemeral(interaction, "لا توجد رتب متاحة حالياً. حدّث اللوحة من لوحة التحكم.")
        add_names, remove_names = [], []
        try:
            for e in entries:
                role = guild.get_role(int(e["role_id"]))
                if role is None:
                    continue
                if str(e["role_id"]) in wanted and role not in member.roles:
                    await member.add_roles(role, reason="Self roles panel sync")
                    add_names.append(role.name)
                elif str(e["role_id"]) not in wanted and role in member.roles:
                    await member.remove_roles(role, reason="Self roles panel sync")
                    remove_names.append(role.name)
        except discord.Forbidden:
            return await _ephemeral(interaction, "لا أملك صلاحية إدارة بعض الرتب. ارفع رتبة البوت فوقها.")
        parts = []
        if add_names:
            parts.append("أُضيفت: " + "، ".join(f"**{n}**" for n in add_names))
        if remove_names:
            parts.append("أُزيلت: " + "، ".join(f"**{n}**" for n in remove_names))
        await _ephemeral(interaction, " ".join(parts) if parts else "رتبك محدثة بالفعل — لم يتغير شيء.")


def self_roles_panel_embed(guild):
    cfg = get_module_settings(guild.id, "self_roles")
    color = hex_to_color(cfg.get("embed_color", "#5865F2"))
    entries = self_role_entries(guild.id)
    lines = []
    for e in entries:
        role = guild.get_role(int(e["role_id"]))
        name = e["label"] or (role.name if role else "رتبة محذوفة")
        lines.append((f"{e['emoji']} " if e["emoji"] else "") + f"**{name}** — {e['description']}" if e["description"]
                     else (f"{e['emoji']} " if e["emoji"] else "") + f"**{name}**")
    description = str(cfg.get("panel_description", "")) + "\n\n" + "\n".join(lines) if lines else \
        str(cfg.get("panel_description", ""))
    embed = discord.Embed(title=str(cfg.get("panel_title", "اختر رتبك")),
                          description=description[:4000] or "اختر رتبك من الأسفل.",
                          color=color)
    image = str(cfg.get("image_url", "")).strip()
    if image.startswith(("https://", "http://")):
        embed.set_image(url=image)
    return embed


async def build_self_roles_panel(bot, guild):
    cfg = get_module_settings(guild.id, "self_roles")
    if str(cfg.get("enabled", "on")) != "on":
        return None
    channel_id = str(cfg.get("channel_id", ""))
    if not channel_id.isdigit():
        return None
    channel = guild.get_channel(int(channel_id))
    if not isinstance(channel, discord.TextChannel):
        return None
    entries = self_role_entries(guild.id)
    if not entries:
        return None
    mode = str(cfg.get("mode", "buttons"))
    view = (SelfRolesButtonsView(guild.id, entries, guild=guild) if mode == "buttons"
            else SelfRolesSelectView(guild.id, entries, guild=guild))
    bot.add_view(view)
    embed = self_roles_panel_embed(guild)
    old_id = str(cfg.get("published_message_id", ""))
    old_ch = str(cfg.get("published_channel_id", ""))
    if old_id.isdigit() and old_ch == channel.id:
        try:
            message = await channel.fetch_message(int(old_id))
            await message.edit(embed=embed, view=view)
            return message
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
    message = await channel.send(embed=embed, view=view)
    cfg["published_message_id"] = str(message.id)
    cfg["published_channel_id"] = str(channel.id)
    save_module_settings(guild.id, "self_roles", cfg)
    return message


# ---------------------------------------------------------------------------
# Colors System
# ---------------------------------------------------------------------------

def color_entries(gid):
    cfg = get_module_settings(gid, "colors")
    items = parse_json_list(cfg.get("colors_json", "[]"), max_items=25)
    out = []
    for item in items:
        rid = str(item.get("role_id", ""))
        if rid.isdigit():
            out.append({
                "role_id": rid,
                "label": str(item.get("name", ""))[:80],
                "emoji": str(item.get("emoji", ""))[:16],
            })
    return out


async def apply_color_selection(guild, member, selected):
    """تطبيق اختيار لون عضو — مشتركة بين لوحة الألوان وأمر /color."""
    cfg = get_module_settings(guild.id, "colors")
    if str(cfg.get("enabled", "off")) != "on":
        return "نظام الألوان متوقف حالياً."
    entries = color_entries(guild.id)
    allowed = {e["role_id"] for e in entries}
    if selected != "none" and selected not in allowed:
        return "هذا اللون لم يعد متاحاً. حدّث اللوحة من لوحة التحكم."
    remove_previous = str(cfg.get("remove_previous", "on")) == "on"
    added_name, removed_names = None, []
    try:
        for e in entries:
            role = guild.get_role(int(e["role_id"]))
            if role is None:
                continue
            should_remove = (remove_previous and role in member.roles) or \
                            (str(e["role_id"]) == selected and role in member.roles)
            if should_remove:
                await member.remove_roles(role, reason="Colors system")
                removed_names.append(role.name)
        if selected != "none":
            role = guild.get_role(int(selected))
            if role is None:
                return "الرتبة الملونة غير موجودة. حدّث اللوحة."
            if role not in member.roles:
                await member.add_roles(role, reason="Colors system")
                added_name = role.name
    except discord.Forbidden:
        return "لا أملك صلاحية إدارة رتب الألوان. ارفع رتبة البوت فوقها."
    msg = []
    if removed_names:
        msg.append("أُزيل: " + "، ".join(f"**{n}**" for n in removed_names))
    msg.append("لونك الحالي: **بدون لون**" if selected == "none" else f"لونك الحالي: **{added_name}**")
    return " — ".join(msg)


class ColorsSelectView(discord.ui.View):
    def __init__(self, guild_id, entries=None, guild=None):
        super().__init__(timeout=None)
        self.guild_id = str(guild_id)
        entries = entries if entries is not None else color_entries(guild_id)
        options = []
        for e in entries[:24]:
            role = guild.get_role(int(e["role_id"])) if guild is not None else None
            label = str(e.get("label", "")).strip() or (role.name if role else "لون")
            options.append(discord.SelectOption(label=label[:100],
                                                value=e["role_id"],
                                                emoji=_emoji(e["emoji"])))
        options.append(discord.SelectOption(label="بدون لون", value="none", emoji="🚫"))
        select = discord.ui.Select(placeholder="اختر لونك من القائمة", min_values=1, max_values=1,
                                   options=options, custom_id=f"xgcolor:{guild_id}")
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        member = interaction.user
        if guild is None or not isinstance(member, discord.Member):
            return await _ephemeral(interaction, "هذه القائمة تعمل داخل السيرفر فقط.")
        result = await apply_color_selection(guild, member, self.children[0].values[0])
        await _ephemeral(interaction, result)


def colors_panel_embed(guild):
    cfg = get_module_settings(guild.id, "colors")
    color = hex_to_color(cfg.get("embed_color", "#EB459E"))
    entries = color_entries(guild.id)
    lines = []
    for e in entries:
        role = guild.get_role(int(e["role_id"]))
        name = str(e.get("label", "")).strip() or (role.name if role else "رتبة محذوفة")
        lines.append((f"{e['emoji']} " if e["emoji"] else "") + f"**{name}**")
    description = str(cfg.get("panel_description", "")) + ("\n\n" + "\n".join(lines) if lines else "")
    return discord.Embed(title=str(cfg.get("panel_title", "قائمة الألوان")),
                         description=description[:4000] or "اختر لونك من القائمة.", color=color)


async def build_colors_panel(bot, guild):
    cfg = get_module_settings(guild.id, "colors")
    if str(cfg.get("enabled", "off")) != "on":
        return None
    channel_id = str(cfg.get("channel_id", ""))
    if not channel_id.isdigit():
        return None
    channel = guild.get_channel(int(channel_id))
    if not isinstance(channel, discord.TextChannel):
        return None
    entries = color_entries(guild.id)
    if not entries:
        return None
    view = ColorsSelectView(guild.id, entries, guild=guild)
    bot.add_view(view)
    embed = colors_panel_embed(guild)
    old_id = str(cfg.get("published_message_id", ""))
    old_ch = str(cfg.get("published_channel_id", ""))
    if old_id.isdigit() and old_ch == channel.id:
        try:
            message = await channel.fetch_message(int(old_id))
            await message.edit(embed=embed, view=view)
            return message
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
    message = await channel.send(embed=embed, view=view)
    cfg["published_message_id"] = str(message.id)
    cfg["published_channel_id"] = str(channel.id)
    save_module_settings(guild.id, "colors", cfg)
    return message


# ---------------------------------------------------------------------------
# Startup registration (persistent views بعد إعادة التشغيل)
# ---------------------------------------------------------------------------

def register_role_systems(bot):
    """يعيد تسجيل اللوحات الدائمة لكل سيرفر عند الإقلاع."""
    for guild in bot.guilds:
        cfg = get_module_settings(guild.id, "self_roles")
        if str(cfg.get("enabled", "on")) == "on" and self_role_entries(guild.id):
            mode = str(cfg.get("mode", "buttons"))
            view = (SelfRolesButtonsView(guild.id, guild=guild) if mode == "buttons"
                    else SelfRolesSelectView(guild.id, guild=guild))
            bot.add_view(view)
        cfg = get_module_settings(guild.id, "colors")
        if str(cfg.get("enabled", "off")) == "on" and color_entries(guild.id):
            bot.add_view(ColorsSelectView(guild.id, guild=guild))


class ColorCommandsCog(commands.Cog):
    """أوامر الألوان للأعضاء — بنمط ProBot: /color تعرض قائمة اختيار فورية."""

    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="color", description="اختر لونك من ألوان السيرفر")
    @app_commands.guild_only()
    async def color(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("هذا الأمر يعمل داخل السيرفر فقط.", ephemeral=True)
        cfg = get_module_settings(guild.id, "colors")
        entries = color_entries(guild.id)
        if str(cfg.get("enabled", "off")) != "on" or not entries:
            return await interaction.response.send_message(
                "لا توجد ألوان متاحة حالياً. اطلب من الإدارة إضافة ألوان من لوحة التحكم.", ephemeral=True)
        options = []
        for e in entries[:24]:
            role = guild.get_role(int(e["role_id"]))
            label = str(e.get("label", "")).strip() or (role.name if role else "لون")
            options.append(discord.SelectOption(label=label[:100],
                                                value=e["role_id"],
                                                emoji=_emoji(e["emoji"])))
        options.append(discord.SelectOption(label="بدون لون", value="none", emoji="🚫"))
        select = discord.ui.Select(placeholder="اختر لونك", min_values=1, max_values=1, options=options)

        async def pick(inter: discord.Interaction):
            result = await apply_color_selection(guild, inter.user, select.values[0])
            await _ephemeral(inter, result)

        select.callback = pick
        view = discord.ui.View(timeout=180)
        view.add_item(select)
        await interaction.response.send_message("🎨 اختر لونك من القائمة:", view=view, ephemeral=True)


async def setup(bot):
    """يُحمّل كإضافة من app.py — يسجل أمر /color."""
    await bot.add_cog(ColorCommandsCog(bot))
