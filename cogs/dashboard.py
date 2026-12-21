import re
import discord
from discord import app_commands
from discord.ext import commands

from zutils import DEFAULT_BADWORDS
try:
    from cogs.dash_extras import open_protection, open_tempvoice, open_community, open_separator, open_achievements, open_ai
except ImportError:
    from dash_extras import open_protection, open_tempvoice, open_community, open_separator, open_achievements, open_ai
from database import db, reply, edit_reply, LINK_PLATFORMS

try:
    from cogs.dash_common import NavView, ModalBase, show, onoff
    from cogs.dash_welcome import open_welcome
    from cogs.dash_levels import open_levels
    from cogs.dash_shortcuts import open_shortcuts
    from cogs.dash_messages import open_messages
    from cogs.dash_shop import open_shop
    from cogs.dash_decor import open_decor
    from cogs.dash_events import open_events
    from cogs.dash_games import open_games
    from cogs.dash_admin import open_admin, open_member
except ImportError:  # لو الكوجز في نفس مجلد المشروع
    from dash_common import NavView, ModalBase, show, onoff
    from dash_welcome import open_welcome
    from dash_levels import open_levels
    from dash_shortcuts import open_shortcuts
    from dash_messages import open_messages
    from dash_shop import open_shop
    from dash_decor import open_decor
    from dash_events import open_events
    from dash_games import open_games
    from dash_admin import open_admin, open_member


# ═══════════════════════════ الصفحة الرئيسية ═══════════════════════════
def _on(v) -> str:
    return "🟢" if v else "⚫"


async def _state(guild_id: int):
    """كل الحالة من الكاش (ما تصحّي قاعدة البيانات)."""
    st = await db.get_guild_settings(guild_id)
    prot = await db.kv_get(guild_id, "protect", default={})
    tv = await db.kv_get(guild_id, "tempvoice", default={})
    com = await db.kv_get(guild_id, "community", default={})
    return st, prot, tv, com


def _link_policy(st, prot) -> str:
    if prot.get("social_only"):
        return "social"
    return "none" if st["anti_links"] else "all"


POLICY_AR = {"all": "كل الروابط مسموحة", "social": "السوشل فقط", "none": "الروابط ممنوعة"}


async def main_embed(guild: discord.Guild) -> discord.Embed:
    st, prot, tv, com = await _state(guild.id)
    log = guild.get_channel(st["log_channel_id"] or 0)
    emb = discord.Embed(title="⚙️ لوحة تحكم السيرفر", color=discord.Color.blurple(),
                        description="اختر من الأزرار، أو من القائمة تحت للوصول المباشر.")
    if not log:
        emb.description += "\n\n⚠️ **ما حددت قناة السجلات** — ابدأ من «إعداد سريع»."
    emb.add_field(name="🛡️ الحماية", inline=False,
                  value=f"{_on(st['automod_enabled'])} الفلتر • {POLICY_AR[_link_policy(st, prot)]} • "
                        f"{_on(st.get('anti_spam'))} السبام • {_on(prot.get('raid_enabled'))} الرايد")
    emb.add_field(name="⚡ الأدوات", inline=False,
                  value=f"{_on(tv.get('lobby'))} الرومات المؤقتة • {_on(com.get('rating'))} تقييم التذاكر • "
                        f"السجلات: {log.mention if log else '—'}")
    emb.set_footer(text="الإمبد والتذاكر وأزرار الرتب من أمر /panels")
    return emb


class HomeView(NavView):
    def __init__(self):
        super().__init__()
        self.add_btn("إعداد سريع", show_quick, discord.ButtonStyle.success, row=0, emoji="🚀")
        self.add_btn("الحماية", show_protect, discord.ButtonStyle.primary, row=0, emoji="🛡️")
        for n, (key, (emoji, label, _)) in enumerate(CATEGORIES.items()):
            self.add_btn(label, _category_opener(key), discord.ButtonStyle.primary, row=0 if n == 0 else 1, emoji=emoji)
        jump = discord.ui.Select(placeholder="🔎 روح مباشرة لأي قسم...", row=2, options=[
            discord.SelectOption(label=label, value=key, emoji=emoji, description=desc)
            for key, (emoji, label, desc, _) in SECTIONS.items()])

        async def go(i: discord.Interaction):
            await open_section(i, jump.values[0])

        jump.callback = go
        self.add_item(jump)


async def show_main(interaction: discord.Interaction):
    await show(interaction, await main_embed(interaction.guild), HomeView())


# ═══════════════════════════ صفحات التصنيفات ═══════════════════════════
def _category_opener(key: str):
    async def opener(i: discord.Interaction):
        await show_category(i, key)
    return opener


async def show_category(interaction: discord.Interaction, key: str):
    emoji, label, sections = CATEGORIES[key]
    emb = discord.Embed(title=f"{emoji} {label}", color=discord.Color.blurple(), description="\n".join(
        f"{SECTIONS[s][0]} **{SECTIONS[s][1]}** — {SECTIONS[s][2]}" for s in sections))
    view = NavView()
    for s in sections:
        async def go(i, s=s):
            await open_section(i, s)
        view.add_btn(SECTIONS[s][1], go, discord.ButtonStyle.primary, row=0, emoji=SECTIONS[s][0])
    view.add_back(show_main, row=1, label="الرئيسية")
    await show(interaction, emb, view)


async def open_section(interaction: discord.Interaction, key: str):
    opener = SECTIONS[key][3]
    parent = next((c for c, v in CATEGORIES.items() if key in v[2]), None)
    back = _category_opener(parent) if parent else show_main
    if key in ("protect", "quick"):
        await opener(interaction)
    else:
        await opener(interaction, back)


class EditBadwordsModal(discord.ui.Modal, title="إدارة الكلمات الممنوعة"):
    bad_words = discord.ui.TextInput(label="الكلمات الممنوعة (افصل بفاصلة)", style=discord.TextStyle.paragraph, placeholder="كلمة1, كلمة2, رابط", required=False)
    async def on_submit(self, interaction: discord.Interaction):
        await db.update_guild_setting(interaction.guild_id, "automod_badwords", self.bad_words.value)
        cfg = await db.kv_get(interaction.guild_id, "protect", default={})
        cfg["seeded"] = True   # تعديل الإدارة نهائي، ما نرجّع الكلمات المحذوفة
        await db.kv_set(interaction.guild_id, "protect", "", cfg)
        await reply(interaction, "✅ تم حفظ قائمة الكلمات الممنوعة!", ephemeral=True)


# ═══════════════════════════ الإعداد السريع ═══════════════════════════
async def show_quick(interaction: discord.Interaction):
    guild = interaction.guild
    st, _, _, com = await _state(guild.id)
    log = guild.get_channel(st["log_channel_id"] or 0)
    role = guild.get_role(st["auto_role_id"] or 0)
    sug = guild.get_channel(com.get("suggest_channel", 0))
    emb = discord.Embed(title="🚀 الإعداد السريع", color=discord.Color.green(), description=(
        f"**📜 قناة السجلات:** {log.mention if log else 'غير محددة'}\n"
        f"**🎖️ رتبة الأعضاء الجدد:** {role.mention if role else 'غير محددة'}\n"
        f"**💡 روم الاقتراحات:** {sug.mention if sug else 'نفس روم الأمر'}\n\n"
        "قناة الترحيب من قسم **الترحيب**."))
    view = NavView()
    logs = discord.ui.ChannelSelect(placeholder="📜 قناة السجلات", channel_types=[discord.ChannelType.text], row=0)
    roles = discord.ui.RoleSelect(placeholder="🎖️ رتبة الأعضاء الجدد", row=1)
    sugg = discord.ui.ChannelSelect(placeholder="💡 روم الاقتراحات", channel_types=[discord.ChannelType.text], row=2)

    async def set_log(i):
        await db.update_guild_setting(i.guild_id, "log_channel_id", logs.values[0].id)
        await show_quick(i)

    async def set_role(i):
        r = roles.values[0]
        if r.is_default() or r.managed or r >= i.guild.me.top_role:
            return await reply(i, "❌ اختر رتبة عادية تحت رتبة البوت.", ephemeral=True)
        await db.update_guild_setting(i.guild_id, "auto_role_id", r.id)
        await show_quick(i)

    async def set_sug(i):
        cfg = await db.kv_get(i.guild_id, "community", default={})
        cfg["suggest_channel"] = sugg.values[0].id
        await db.kv_set(i.guild_id, "community", "", cfg)
        await show_quick(i)

    logs.callback, roles.callback, sugg.callback = set_log, set_role, set_sug
    for item in (logs, roles, sugg):
        view.add_item(item)

    async def clear_role(i):
        await db.update_guild_setting(i.guild_id, "auto_role_id", 0)
        await show_quick(i)

    view.add_back(show_main, row=3, label="الرئيسية")
    view.add_btn("إلغاء رتبة الجدد", clear_role, discord.ButtonStyle.danger, row=3, emoji="🧹")
    await show(interaction, emb, view)


# ═══════════════════════════ الحماية (صفحة وحدة) ═══════════════════════════
async def show_protect(interaction: discord.Interaction):
    st, prot, _, _ = await _state(interaction.guild_id)
    video = st.get("link_embed_enabled") != 0
    features = {   # المفتاح: (الاسم، مفعل؟)
        "automod_enabled": ("فلتر الرسائل (الكلمات والروابط)", bool(st["automod_enabled"])),
        "anti_invites": ("منع دعوات السيرفرات", bool(st["anti_invites"])),
        "anti_spam": ("حماية السبام", bool(st.get("anti_spam"))),
        "raid_enabled": ("حماية الرايد", bool(prot.get("raid_enabled"))),
        "punish_enabled": ("العقوبات التلقائية", bool(prot.get("punish_enabled"))),
        "link_embed_enabled": ("تحويل روابط السوشل لفيديو", video),
    }
    policy = _link_policy(st, prot)
    emb = discord.Embed(title="🛡️ الحماية", color=discord.Color.red(), description=(
        "\n".join(f"{_on(v)} {name}" for name, v in features.values())
        + f"\n🔗 **الروابط:** {POLICY_AR[policy]}"))
    if not st["automod_enabled"]:
        emb.description += "\n\n⚠️ فلتر الرسائل مطفي، فالكلمات والروابط والدعوات ما تنفحص."
    view = NavView()
    toggles = discord.ui.Select(
        placeholder="علّم على اللي تبيه يشتغل", min_values=0, max_values=len(features), row=0,
        options=[discord.SelectOption(label=name, value=k, default=v) for k, (name, v) in features.items()])
    links = discord.ui.Select(placeholder="سياسة الروابط", row=1, options=[
        discord.SelectOption(label=v, value=k, default=k == policy, emoji="🔗") for k, v in POLICY_AR.items()])

    async def save_toggles(i):
        if not i.response.is_done():
            await i.response.defer()
        chosen = set(toggles.values)
        cfg = await db.kv_get(i.guild_id, "protect", default={})
        for key, (_, was) in features.items():
            now = key in chosen
            if now == was:
                continue
            if key in ("raid_enabled", "punish_enabled"):
                cfg[key] = now
                await db.kv_set(i.guild_id, "protect", "", cfg)
            else:
                await db.update_guild_setting(i.guild_id, key, int(now))
        await show_protect(i)

    async def save_links(i):
        if not i.response.is_done():
            await i.response.defer()
        value = links.values[0]
        cfg = await db.kv_get(i.guild_id, "protect", default={})
        cfg["social_only"] = value == "social"
        await db.kv_set(i.guild_id, "protect", "", cfg)
        await db.update_guild_setting(i.guild_id, "anti_links", int(value == "none"))
        await show_protect(i)

    toggles.callback, links.callback = save_toggles, save_links
    view.add_item(toggles)
    view.add_item(links)

    async def words(i):
        s = await db.get_guild_settings(i.guild_id)
        cfg = await db.kv_get(i.guild_id, "protect", default={})
        current = s["automod_badwords"]
        if not cfg.get("seeded"):
            current = ", ".join(dict.fromkeys([w.strip() for w in current.split(",") if w.strip()] + DEFAULT_BADWORDS))
        modal = EditBadwordsModal()
        modal.bad_words.default = current[:4000]
        await i.response.send_modal(modal)

    async def details(i):
        await open_protection(i, show_protect)

    async def alerts(i):
        await open_messages(i, show_protect)

    view.add_btn("الكلمات الممنوعة", words, row=2, emoji="🤬")
    view.add_btn("السبام والرايد والعقوبات", details, row=2, emoji="🚨")
    view.add_btn("إعدادات الفيديو", refresh_link_panel, row=2, emoji="🎬")
    view.add_btn("رسائل التنبيه", alerts, row=2, emoji="💬")
    view.add_back(show_main, row=3, label="الرئيسية")
    await show(interaction, emb, view)


# ───────────────── لوحة تحويل روابط السوشل ميديا لفيديو ─────────────────
LINK_MODE_ORDER = ["keep", "suppress", "delete"]
LINK_MODE_LABELS = {
    "keep": "📎 يبقى رابط العضو + يرسل الفيديو كرد عليه",
    "suppress": "🙈 يبقى رابط العضو بدون معاينة + يرسل الفيديو كرد",
    "delete": "🗑️ يحذف رابط العضو + يرسل الفيديو مكانه",
}
LINK_FILTER_ORDER = ["all", "include", "exclude"]
LINK_CHANNEL_FILTER_LABELS = {
    "all": "كل القنوات",
    "include": "فقط القنوات المحددة",
    "exclude": "كل القنوات ما عدا المحددة",
}
LINK_ROLE_FILTER_LABELS = {
    "all": "كل الأعضاء",
    "include": "فقط أصحاب الرتب المحددة",
    "exclude": "كل الأعضاء ما عدا أصحاب الرتب المحددة",
}


def _next_in(order, cur):
    i = order.index(cur) if cur in order else -1
    return order[(i + 1) % len(order)]


def _fmt_ids(ids, kind):
    if not ids:
        return "لا يوجد"
    fmt = "<#{}>" if kind == "channel" else "<@&{}>"
    shown = " ".join(fmt.format(i) for i in ids[:15])
    if len(ids) > 15:
        shown += f" و{len(ids) - 15} آخرين"
    return shown


def build_link_embed(enabled, cfg: dict):
    embed = discord.Embed(
        title="🎬 تحويل روابط السوشل ميديا إلى فيديو",
        description="أي عضو يرسل رابط شورت/تيك توك/ريل/سبوتلايت، البوت يحوله لفيديو تلقائياً حسب الإعدادات تحت.",
        color=discord.Color.green() if enabled else discord.Color.red(),
    )
    embed.add_field(name="الحالة", value="✅ مفعلة" if enabled else "❌ معطلة", inline=False)
    embed.add_field(name="رسالة الرابط", value=LINK_MODE_LABELS.get(cfg["mode"], LINK_MODE_LABELS["keep"]), inline=False)

    ch_mode = cfg["channel_mode"] if cfg["channel_mode"] in LINK_FILTER_ORDER else "all"
    ch_val = LINK_CHANNEL_FILTER_LABELS[ch_mode]
    if ch_mode != "all":
        ch_val += "\n" + _fmt_ids(cfg["channels"], "channel")
        if ch_mode == "include" and not cfg["channels"]:
            ch_val += "\n⚠️ ما حددت أي قناة، فالميزة ما بتشتغل في أي مكان."
    embed.add_field(name="📺 وين تشتغل", value=ch_val, inline=False)

    r_mode = cfg["role_mode"] if cfg["role_mode"] in LINK_FILTER_ORDER else "all"
    r_val = LINK_ROLE_FILTER_LABELS[r_mode]
    if r_mode != "all":
        r_val += "\n" + _fmt_ids(cfg["roles"], "role")
        if r_mode == "include" and not cfg["roles"]:
            r_val += "\n⚠️ ما حددت أي رتبة، فالميزة ما بتشتغل لأي عضو."
    embed.add_field(name="👥 لمين تشتغل", value=r_val, inline=False)

    plats = " • ".join(f"{'✅' if cfg['platforms'].get(k, True) else '❌'} {name}" for k, name in LINK_PLATFORMS.items())
    embed.add_field(name="🌐 المنصات", value=plats, inline=False)
    embed.add_field(name="⏱️ أقصى مدة للفيديو", value=f"{cfg['max_duration']} ثانية", inline=False)
    return embed


async def refresh_link_panel(interaction: discord.Interaction):
    st = await db.get_guild_settings(interaction.guild_id)
    cfg = await db.get_link_config(interaction.guild_id)
    enabled = st.get('link_embed_enabled')
    enabled = 1 if enabled is None else enabled
    await edit_reply(interaction, embed=build_link_embed(enabled, cfg), view=LinkEmbedView())


async def _link_update(interaction: discord.Interaction, **changes):
    cfg = await db.get_link_config(interaction.guild_id)
    cfg.update(changes)
    await db.set_link_config(interaction.guild_id, cfg)
    await refresh_link_panel(interaction)


class _LinkBaseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not interaction.user.guild_permissions.administrator:
            await reply(interaction, "❌ هذه اللوحة للإداريين فقط!", ephemeral=True)
            return False
        db.mark_actor(interaction.guild_id, interaction.user.id)   # لسجل التعديلات
        return True


class LinkDurationModal(discord.ui.Modal, title="أقصى مدة للفيديو"):
    seconds = discord.ui.TextInput(label="بالثواني (من 10 إلى 300)", placeholder="180", required=True, max_length=3)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            val = int(self.seconds.value.strip())
        except ValueError:
            await reply(interaction, "❌ اكتب رقم صحيح بالثواني!", ephemeral=True)
            return
        await _link_update(interaction, max_duration=max(10, min(300, val)))


class LinkChannelsSelect(discord.ui.ChannelSelect):
    def __init__(self, guild, cfg):
        defaults = []
        for cid in cfg.get("channels", [])[:25]:
            if guild and guild.get_channel(cid):
                defaults.append(discord.SelectDefaultValue(id=cid, type=discord.SelectDefaultValueType.channel))
        kwargs = dict(
            placeholder="📺 اختر القنوات أو الكاتيجوريات (حتى 25)...",
            channel_types=[discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.voice,
                           discord.ChannelType.forum, discord.ChannelType.category],
            min_values=0, max_values=25,
        )
        try:
            super().__init__(default_values=defaults, **kwargs)
        except TypeError:  # نسخة discord.py قديمة ما تدعم default_values
            super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):
        await _link_update(interaction, channels=[c.id for c in self.values])


class LinkRolesSelect(discord.ui.RoleSelect):
    def __init__(self, guild, cfg):
        defaults = []
        for rid in cfg.get("roles", [])[:25]:
            if guild and guild.get_role(rid):
                defaults.append(discord.SelectDefaultValue(id=rid, type=discord.SelectDefaultValueType.role))
        kwargs = dict(placeholder="👥 اختر الرتب (حتى 25)...", min_values=0, max_values=25)
        try:
            super().__init__(default_values=defaults, **kwargs)
        except TypeError:
            super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):
        await _link_update(interaction, roles=[r.id for r in self.values])


class LinkPlatformsSelect(discord.ui.Select):
    def __init__(self, cfg):
        options = [
            discord.SelectOption(label=name, value=key, default=bool(cfg["platforms"].get(key, True)))
            for key, name in LINK_PLATFORMS.items()
        ]
        super().__init__(placeholder="🌐 اختر المنصات المفعلة...", min_values=0, max_values=len(options), options=options)

    async def callback(self, interaction: discord.Interaction):
        chosen = set(self.values)
        await _link_update(interaction, platforms={k: (k in chosen) for k in LINK_PLATFORMS})


class LinkPickerView(_LinkBaseView):
    def __init__(self, select):
        super().__init__()
        self.add_item(select)

    @discord.ui.button(label="رجوع", style=discord.ButtonStyle.secondary, row=1)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await refresh_link_panel(interaction)


class LinkEmbedView(_LinkBaseView):
    @discord.ui.button(label="تفعيل / تعطيل", style=discord.ButtonStyle.success, row=0)
    async def toggle_enabled(self, interaction: discord.Interaction, button: discord.ui.Button):
        st = await db.get_guild_settings(interaction.guild_id)
        cur = st.get('link_embed_enabled')
        cur = 1 if cur is None else cur
        await db.update_guild_setting(interaction.guild_id, "link_embed_enabled", 0 if cur else 1)
        await refresh_link_panel(interaction)

    @discord.ui.button(label="🔁 وضع رسالة الرابط", style=discord.ButtonStyle.primary, row=0)
    async def cycle_mode(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await db.get_link_config(interaction.guild_id)
        await _link_update(interaction, mode=_next_in(LINK_MODE_ORDER, cfg["mode"]))

    @discord.ui.button(label="🔁 نطاق القنوات", style=discord.ButtonStyle.secondary, row=1)
    async def cycle_channel_mode(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await db.get_link_config(interaction.guild_id)
        await _link_update(interaction, channel_mode=_next_in(LINK_FILTER_ORDER, cfg["channel_mode"]))

    @discord.ui.button(label="🔁 نطاق الأعضاء", style=discord.ButtonStyle.secondary, row=1)
    async def cycle_role_mode(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await db.get_link_config(interaction.guild_id)
        await _link_update(interaction, role_mode=_next_in(LINK_FILTER_ORDER, cfg["role_mode"]))

    @discord.ui.button(label="📺 اختيار القنوات", style=discord.ButtonStyle.secondary, row=2)
    async def pick_channels(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await db.get_link_config(interaction.guild_id)
        embed = discord.Embed(title="📺 اختيار القنوات", description="اختر القنوات أو الكاتيجوريات (الكاتيجوري يشمل كل رومات داخلها). اترك الاختيار فاضي لمسح القائمة.", color=discord.Color.blurple())
        await edit_reply(interaction, embed=embed, view=LinkPickerView(LinkChannelsSelect(interaction.guild, cfg)))

    @discord.ui.button(label="👥 اختيار الرتب", style=discord.ButtonStyle.secondary, row=2)
    async def pick_roles(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await db.get_link_config(interaction.guild_id)
        embed = discord.Embed(title="👥 اختيار الرتب", description="اختر الرتب اللي تنطبق عليها الميزة (أو تُستثنى منها حسب نطاق الأعضاء). اترك الاختيار فاضي لمسح القائمة.", color=discord.Color.blurple())
        await edit_reply(interaction, embed=embed, view=LinkPickerView(LinkRolesSelect(interaction.guild, cfg)))

    @discord.ui.button(label="🌐 المنصات", style=discord.ButtonStyle.secondary, row=2)
    async def pick_platforms(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = await db.get_link_config(interaction.guild_id)
        embed = discord.Embed(title="🌐 المنصات", description="اختر المنصات اللي تبيها تتحول لفيديو.", color=discord.Color.blurple())
        await edit_reply(interaction, embed=embed, view=LinkPickerView(LinkPlatformsSelect(cfg)))

    @discord.ui.button(label="⏱️ أقصى مدة", style=discord.ButtonStyle.secondary, row=3)
    async def set_duration(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(LinkDurationModal())

    @discord.ui.button(label="الرجوع", style=discord.ButtonStyle.secondary, row=3)
    async def back(self, interaction: discord.Interaction, button: discord.ui.Button):
        await show_protect(interaction)


# ═══════════════════════════ خريطة الأقسام ═══════════════════════════
# المفتاح: (إيموجي، الاسم، الوصف، دالة الفتح)
SECTIONS = {
    "quick": ("🚀", "إعداد سريع", "السجلات ورتبة الجدد والاقتراحات", show_quick),
    "protect": ("🛡️", "الحماية", "الفلتر والروابط والسبام والرايد", show_protect),
    "welcome": ("👋", "الترحيب", "رسائل الدخول والمغادرة والمناسبات", open_welcome),
    "levels": ("⭐", "اللفل", "الخبرة والتنبيهات ورتب التفاعل", open_levels),
    "shortcuts": ("⚡", "الردود التلقائية", "إضافة وتعديل وحذف", open_shortcuts),
    "messages": ("💬", "رسائل البوت", "تنبيهات الحماية والعقوبات", open_messages),
    "games": ("🎮", "الألعاب", "رومات الألعاب والفعاليات", open_games),
    "events": ("🎉", "الأحداث", "أحداث المواسم وأطقمها", open_events),
    "shop": ("🛒", "المتجر", "رتبة مرجع العائلات والكلانات", open_shop),
    "decor": ("🎨", "التزيين", "ألقاب المتجر وأسعارها", open_decor),
    "tempvoice": ("🔊", "الرومات المؤقتة", "روم صوتي خاص تلقائياً", open_tempvoice),
    "ai": ("🤖", "الذكاء الاصطناعي", "Gemma 4 يرد على المنشن في رومات محددة", open_ai),
    "ach": ("🏆", "الإنجازات", "110 إنجاز ومهام يومية وأسبوعية ورانك", open_achievements),
    "separator": ("➖", "الفاصل", "صورة بعد كل رسالة في رومات محددة", open_separator),
    "community": ("🎫", "الاقتراحات والتذاكر", "التقييم والإغلاق التلقائي", open_community),
    "admin": ("👮", "أوامر الإدارة", "الرتب والصلاحيات والسجلات", open_admin),
    "members": ("👥", "أوامر الأعضاء", "التعطيل والقنوات والاختصارات", open_member),
}
CATEGORIES = {
    "community_": ("👋", "الأعضاء والتفاعل", ("welcome", "levels", "shortcuts", "messages")),
    "fun": ("🎮", "الترفيه والاقتصاد", ("games", "events", "shop", "decor")),
    "tools": ("🧰", "الأدوات", ("tempvoice", "community", "separator", "ach", "ai")),
    "staff": ("👮", "الإدارة والأوامر", ("admin", "members")),
}


class Dashboard(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="dashboard", description="فتح لوحة تحكم السيرفر")
    @app_commands.describe(section="اختياري: افتح قسم معين مباشرة")
    @app_commands.choices(section=[app_commands.Choice(name=v[1], value=k) for k, v in SECTIONS.items()])
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(administrator=True)
    async def dashboard(self, interaction: discord.Interaction, section: str = None):
        db.mark_actor(interaction.guild_id, interaction.user.id)
        if not section:
            await reply(interaction, embed=await main_embed(interaction.guild), view=HomeView(), ephemeral=True)
            return
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True, thinking=True)
        await open_section(interaction, section)


async def setup(bot):
    await bot.add_cog(Dashboard(bot))
