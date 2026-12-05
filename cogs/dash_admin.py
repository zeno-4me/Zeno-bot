"""
قسم «الإدارة» في /dashboard:
  • تحديد الرتب الإدارية ورتب الإدارة العليا.
  • ⚙️ إعدادات إضافية: تخصيص كامل لكل أمر إداري (تفعيل/تعطيل، من يستخدمه، رتب إضافية، قنوات، اختصارات نصية).
  • ⌨️ الاختصارات النصية: تشغيل/إيقاف + بادئة اختيارية.
  • 📜 السجلات: بناء كاتيجوري سجلات مخفي عن غير الإدارة + تفعيل/إيقاف الأقسام.
"""
import asyncio

import discord

from database import db, reply, DEFAULT_ADMIN_CMD

try:
    from cogs.dash_common import NavView, ModalBase, show, short, show_id_picker, fmt_ids
    from cogs.admin_core import ADMIN_COMMANDS, MODE_AR, cmd_cfg, perms_text
    from cogs.auditlog import LOG_SECTIONS
except ImportError:
    from dash_common import NavView, ModalBase, show, short, show_id_picker, fmt_ids
    from admin_core import ADMIN_COMMANDS, MODE_AR, cmd_cfg, perms_text
    from auditlog import LOG_SECTIONS

MAX_ALIASES = 5


def _is_custom(c: dict) -> bool:
    return any(c.get(k) != v for k, v in DEFAULT_ADMIN_CMD.items())


class RoleMultiSelect(discord.ui.RoleSelect):
    def __init__(self, guild, current, on_save, placeholder, row):
        defaults = [discord.SelectDefaultValue(id=i, type=discord.SelectDefaultValueType.role)
                    for i in (current or [])[:25] if guild and guild.get_role(i)]
        kwargs = dict(placeholder=placeholder, min_values=0, max_values=25, row=row)
        try:
            super().__init__(default_values=defaults, **kwargs)
        except TypeError:
            super().__init__(**kwargs)
        self.on_save = on_save

    async def callback(self, interaction: discord.Interaction):
        await self.on_save(interaction, [r.id for r in self.values if not r.is_default()])


# ═══════════════════════════ الشاشة الرئيسية ═══════════════════════════
async def open_admin(interaction: discord.Interaction, back):
    await show_admin(interaction, back)


async def show_admin(interaction: discord.Interaction, back, note: str = None):
    guild = interaction.guild
    acfg = await db.get_admin_cfg(guild.id)
    cmds = acfg["commands"]
    changed = sum(1 for k in ADMIN_COMMANDS if _is_custom(cmd_cfg(acfg, k)))
    disabled = sum(1 for k in ADMIN_COMMANDS if not cmd_cfg(acfg, k)["enabled"])
    aliases = sum(len(cmd_cfg(acfg, k)["aliases"]) for k in ADMIN_COMMANDS)
    lg = acfg["log"]

    emb = discord.Embed(
        title="👮 الإدارة", color=discord.Color.dark_red(),
        description=((note + "\n\n") if note else "") +
                    "حدد **الرتب الإدارية** و**رتب الإدارة العليا**، وخصّص كل أمر إداري من **إعدادات إضافية** "
                    "(مين يستخدمه، تعطيله، قنواته، اختصاراته النصية).")
    emb.add_field(name="🛡️ الرتب الإدارية", value=fmt_ids(acfg["staff_roles"], "role"), inline=True)
    emb.add_field(name="👑 رتب الإدارة العليا", value=fmt_ids(acfg["senior_roles"], "role"), inline=True)
    emb.add_field(name="⚙️ الأوامر", value=f"المخصصة: **{changed}** • المعطلة: **{disabled}** • "
                                           f"الاختصارات النصية: **{aliases}**", inline=False)
    emb.add_field(name="📜 السجلات", value=("✅ مفعلة" if lg["enabled"] else "❌ غير مفعلة"), inline=True)
    emb.set_footer(text="الأدمن والمالك يستخدمون كل الأوامر دايماً (إلا لو الأمر معطّل)")

    view = NavView()

    async def save_roles(i: discord.Interaction, key: str, ids: list):
        cfg = await db.get_admin_cfg(i.guild_id)
        cfg[key] = ids
        await db.set_admin_cfg(i.guild_id, cfg)
        audit = i.client.get_cog("AuditLog")
        if audit:
            asyncio.create_task(audit.sync_permissions(i.guild))   # تحديث صلاحيات كاتيجوري السجلات
        await show_admin(i, back)

    async def on_staff(i, ids):
        await save_roles(i, "staff_roles", ids)

    async def on_senior(i, ids):
        await save_roles(i, "senior_roles", ids)

    view.add_item(RoleMultiSelect(guild, acfg["staff_roles"], on_staff, "🛡️ اختر الرتب الإدارية...", 0))
    view.add_item(RoleMultiSelect(guild, acfg["senior_roles"], on_senior, "👑 اختر رتب الإدارة العليا...", 1))

    async def to_cmds(i):
        await show_cmds(i, back)

    async def to_text(i):
        await show_text(i, back)

    async def to_logs(i):
        await show_logs(i, back)

    view.add_btn("إعدادات إضافية", to_cmds, discord.ButtonStyle.primary, row=2, emoji="⚙️")
    view.add_btn("الاختصارات النصية", to_text, discord.ButtonStyle.secondary, row=2, emoji="⌨️")
    view.add_btn("السجلات", to_logs, discord.ButtonStyle.success, row=2, emoji="📜")
    view.add_back(back, row=3, label="رجوع للوحة")
    await show(interaction, emb, view)


# ═══════════════════════════ قائمة الأوامر ═══════════════════════════
async def show_cmds(interaction: discord.Interaction, back):
    acfg = await db.get_admin_cfg(interaction.guild_id)
    lines, options = [], []
    for key, (emoji, label, _) in ADMIN_COMMANDS.items():
        c = cmd_cfg(acfg, key)
        mark = "🟢" if c["enabled"] else "⛔"
        mode = MODE_AR[c["mode"]].split(" ", 1)[1].split(" (")[0]
        extra = []
        if c["roles"]:
            extra.append(f"+{len(c['roles'])} رتبة")
        if c["channels"]:
            extra.append(f"{len(c['channels'])} قناة")
        if c["aliases"]:
            extra.append("⌨️ " + "/".join(c["aliases"][:2]))
        lines.append(f"{mark} {emoji} `/{key}` — {mode}" + (f" ({' • '.join(extra)})" if extra else ""))
        options.append(discord.SelectOption(label=f"/{key} — {label}"[:100], value=key, emoji=emoji,
                                            description=short(f"{mode} {'• ' + ' • '.join(extra) if extra else ''}", 100)))
    emb = discord.Embed(title="⚙️ الأوامر الإدارية — إعدادات إضافية", color=discord.Color.dark_red(),
                        description="اختر أمراً من القائمة لتخصيصه بالكامل.\n\n" + "\n".join(lines))
    view = NavView()
    sel = discord.ui.Select(placeholder="اختر الأمر الإداري...", options=options, row=0)

    async def on_pick(i: discord.Interaction):
        await show_cmd(i, sel.values[0], back)

    sel.callback = on_pick
    view.add_item(sel)

    async def to_admin(i):
        await show_admin(i, back)

    view.add_back(to_admin, row=1)
    await show(interaction, emb, view)


# ═══════════════════════════ تخصيص أمر واحد ═══════════════════════════
async def _mutate(guild_id: int, key: str, **changes):
    cfg = await db.get_admin_cfg(guild_id)
    cur = cmd_cfg(cfg, key)
    cur.update(changes)
    cfg["commands"][key] = cur
    await db.set_admin_cfg(guild_id, cfg)


class AliasesModal(ModalBase, title="الاختصارات النصية للأمر"):
    def __init__(self, key: str, current: list, back):
        super().__init__()
        self.key, self.back = key, back
        self.t = discord.ui.TextInput(label=f"اختصارات (حتى {MAX_ALIASES}، افصل بفاصلة)", required=False, max_length=120,
                                      default=", ".join(current) or None, placeholder="باند, حظر")
        self.add_item(self.t)

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.t.value.replace("،", ",").split(",")
        aliases = []
        for a in raw:
            a = a.strip()
            if a and a.lower() not in [x.lower() for x in aliases]:
                aliases.append(a)
        if len(aliases) > MAX_ALIASES:
            return await reply(interaction, f"❌ الحد الأقصى {MAX_ALIASES} اختصارات.", ephemeral=True)
        acfg = await db.get_admin_cfg(interaction.guild_id)
        taken = {}
        for k in ADMIN_COMMANDS:
            if k != self.key:
                for x in cmd_cfg(acfg, k)["aliases"]:
                    taken[x.lower()] = k
        for a in aliases:
            if any(ch.isspace() for ch in a) or len(a) > 20 or a.startswith("/"):
                return await reply(interaction, f"❌ الاختصار `{a}` لازم يكون كلمة وحدة (بدون مسافات) وأقل من 20 حرف.",
                                   ephemeral=True)
            if a.lower() in taken:
                return await reply(interaction, f"❌ الاختصار `{a}` مستخدم في الأمر `/{taken[a.lower()]}`.", ephemeral=True)
        await _mutate(interaction.guild_id, self.key, aliases=aliases)
        await show_cmd(interaction, self.key, self.back)


async def show_cmd(interaction: discord.Interaction, key: str, back):
    guild = interaction.guild
    acfg = await db.get_admin_cfg(guild.id)
    c = cmd_cfg(acfg, key)
    emoji, label, _ = ADMIN_COMMANDS[key]

    emb = discord.Embed(title=f"{emoji} /{key} — {label}",
                        color=discord.Color.green() if c["enabled"] else discord.Color.dark_grey())
    emb.add_field(name="الحالة", value="🟢 مفعل" if c["enabled"] else "⛔ معطل (ما يشتغل لأحد)", inline=True)
    emb.add_field(name="مين يقدر يستخدمه", value=MODE_AR[c["mode"]], inline=True)
    emb.add_field(name="🎖️ رتب إضافية مسموحة" if c["mode"] != "custom" else "🎯 الرتب المسموحة",
                  value=fmt_ids(c["roles"], "role"), inline=False)
    emb.add_field(name="📺 القنوات المسموحة", value=fmt_ids(c["channels"], "channel") if c["channels"] else "كل القنوات", inline=False)
    emb.add_field(name="⌨️ الاختصارات النصية",
                  value=" • ".join(f"`{a}`" for a in c["aliases"]) if c["aliases"] else "لا يوجد", inline=False)
    emb.add_field(name="🔑 الصلاحية الأصلية (للوضع الافتراضي)", value=perms_text(key), inline=False)
    emb.set_footer(text="الأدمن والمالك دايماً مسموح لهم (إلا لو الأمر معطّل)")

    view = NavView()

    # وضع الاستخدام
    mode_sel = discord.ui.Select(placeholder="👥 مين يقدر يستخدم الأمر؟", row=0, options=[
        discord.SelectOption(label=text.split(" ", 1)[1], value=m, emoji=text.split(" ", 1)[0], default=(m == c["mode"]))
        for m, text in MODE_AR.items()])

    async def on_mode(i: discord.Interaction):
        await _mutate(i.guild_id, key, mode=mode_sel.values[0])
        await show_cmd(i, key, back)

    mode_sel.callback = on_mode
    view.add_item(mode_sel)

    async def on_roles(i: discord.Interaction, ids: list):
        await _mutate(i.guild_id, key, roles=ids)
        await show_cmd(i, key, back)

    view.add_item(RoleMultiSelect(guild, c["roles"], on_roles,
                                  "🎖️ رتب إضافية مسموح لها (اترك فاضي لمسحها)", 1))

    async def toggle(i: discord.Interaction):
        await _mutate(i.guild_id, key, enabled=not c["enabled"])
        await show_cmd(i, key, back)

    async def channels(i: discord.Interaction):
        async def save(ii: discord.Interaction, ids: list):
            await _mutate(ii.guild_id, key, channels=ids)
            await show_cmd(ii, key, back)

        async def back_here(ii: discord.Interaction):
            await show_cmd(ii, key, back)

        await show_id_picker(i, "channel", c["channels"], save, back_here, f"📺 قنوات الأمر /{key}",
                             "الأمر يشتغل بس في القنوات/الكاتيجوريات المحددة (فاضي = كل القنوات).")

    async def aliases(i: discord.Interaction):
        await i.response.send_modal(AliasesModal(key, c["aliases"], back))

    async def reset(i: discord.Interaction):
        cfg = await db.get_admin_cfg(i.guild_id)
        cfg["commands"].pop(key, None)
        await db.set_admin_cfg(i.guild_id, cfg)
        await show_cmd(i, key, back)

    view.add_btn("تعطيل الأمر" if c["enabled"] else "تفعيل الأمر", toggle,
                 discord.ButtonStyle.danger if c["enabled"] else discord.ButtonStyle.success, row=2,
                 emoji="⛔" if c["enabled"] else "🟢")
    view.add_btn("القنوات", channels, discord.ButtonStyle.secondary, row=2, emoji="📺")
    view.add_btn("اختصارات نصية", aliases, discord.ButtonStyle.primary, row=2, emoji="⌨️")
    view.add_btn("إعادة ضبط", reset, discord.ButtonStyle.secondary, row=2, emoji="🔄", disabled=not _is_custom(c))

    async def to_cmds(i):
        await show_cmds(i, back)

    view.add_back(to_cmds, row=3, label="رجوع للأوامر")
    await show(interaction, emb, view)


# ═══════════════════════════ الاختصارات النصية ═══════════════════════════
class PrefixModal(ModalBase, title="بادئة الاختصارات النصية"):
    def __init__(self, current: str, back):
        super().__init__()
        self.back = back
        self.t = discord.ui.TextInput(label="البادئة (فاضي = بدون بادئة)", required=False, max_length=3,
                                      default=current or None, placeholder="مثال: !")
        self.add_item(self.t)

    async def on_submit(self, interaction: discord.Interaction):
        cfg = await db.get_admin_cfg(interaction.guild_id)
        cfg["text_prefix"] = self.t.value.strip()
        await db.set_admin_cfg(interaction.guild_id, cfg)
        await show_text(interaction, self.back)


async def show_text(interaction: discord.Interaction, back):
    acfg = await db.get_admin_cfg(interaction.guild_id)
    rows = []
    for key, (emoji, _, _) in ADMIN_COMMANDS.items():
        al = cmd_cfg(acfg, key)["aliases"]
        if al:
            rows.append(f"{emoji} `/{key}` ← " + " • ".join(f"`{a}`" for a in al))
    prefix = acfg["text_prefix"]
    emb = discord.Embed(
        title="⌨️ الاختصارات النصية للأوامر الإدارية", color=discord.Color.dark_red(),
        description=("الإداري يكتب الاختصار في الشات ويتنفذ الأمر بدون سلاش.\n"
                     f"**مثال:** `{prefix}باند @عضو سبب المخالفة` (لو حددت `باند` لأمر `/ban`)\n"
                     "• تقدر تردّ على رسالة الشخص بدل المنشن.\n"
                     "• ينفذ فقط لمن عنده صلاحية الأمر، وغيرهم يتجاهلهم البوت.\n"
                     "• تحدد اختصارات كل أمر من **إعدادات إضافية**.\n\n"
                     + ("\n".join(rows) if rows else "ما فيه اختصارات محددة بعد.")))
    emb.add_field(name="الحالة", value="✅ مفعلة" if acfg["text_enabled"] else "❌ معطلة", inline=True)
    emb.add_field(name="البادئة", value=f"`{prefix}`" if prefix else "بدون", inline=True)

    view = NavView()

    async def toggle(i: discord.Interaction):
        cfg = await db.get_admin_cfg(i.guild_id)
        cfg["text_enabled"] = not cfg["text_enabled"]
        await db.set_admin_cfg(i.guild_id, cfg)
        await show_text(i, back)

    async def pref(i: discord.Interaction):
        await i.response.send_modal(PrefixModal(prefix, back))

    async def to_admin(i):
        await show_admin(i, back)

    view.add_btn("إيقاف" if acfg["text_enabled"] else "تشغيل", toggle,
                 discord.ButtonStyle.danger if acfg["text_enabled"] else discord.ButtonStyle.success, row=0,
                 emoji="⏸️" if acfg["text_enabled"] else "▶️")
    view.add_btn("البادئة", pref, discord.ButtonStyle.secondary, row=0, emoji="🔤")
    view.add_back(to_admin, row=0)
    await show(interaction, emb, view)


# ═══════════════════════════ السجلات ═══════════════════════════
async def show_logs(interaction: discord.Interaction, back, note: str = None):
    guild = interaction.guild
    acfg = await db.get_admin_cfg(guild.id)
    lg = acfg["log"]
    cat = guild.get_channel(lg["category_id"]) if lg["category_id"] else None
    built = bool(cat and lg["channels"])

    lines = []
    for key, (_, title, _desc) in LOG_SECTIONS.items():
        ch = guild.get_channel(lg["channels"].get(key, 0))
        on = key not in lg["disabled"]
        lines.append(f"{'🟢' if on else '⏸️'} {ch.mention if ch else '`غير مبني`'} — {title}")
    status = ("✅ تعمل" if lg["enabled"] and built else "⏸️ متوقفة" if built else "❌ غير مبنية بعد")
    emb = discord.Embed(
        title="📜 سجلات السيرفر", color=discord.Color.dark_red(),
        description=((note + "\n\n") if note else "") +
                    "كاتيجوري **مخفي عن الجميع** ما عدا الرتب الإدارية والعليا، يتتبع كل حركة بالسيرفر "
                    "(عدا إرسال الرسائل) مع اسم المنفّذ، وأوامر الإدارة وتعديلات اللوحة.\n\n" + "\n".join(lines))
    emb.add_field(name="الحالة", value=status, inline=True)
    emb.add_field(name="الكاتيجوري", value=cat.mention if cat else "—", inline=True)
    emb.add_field(name="👁️ يشوفها", value=fmt_ids(acfg["staff_roles"] + acfg["senior_roles"], "role")
                  if acfg["staff_roles"] or acfg["senior_roles"] else "⚠️ ما حددت رتب (الأدمن فقط)", inline=False)
    emb.set_footer(text="البوت يحتاج: إدارة القنوات + إدارة الرتب + عرض سجل التدقيق (لمعرفة المنفّذ)")

    view = NavView()
    opts = [discord.SelectOption(label=title, value=key, description=short(desc, 100), default=(key not in lg["disabled"]))
            for key, (_, title, desc) in LOG_SECTIONS.items()]
    sel = discord.ui.Select(placeholder="🟢 الأقسام المفعلة (المحددة تشتغل)", min_values=0, max_values=len(opts),
                            options=opts, row=0)

    async def on_sections(i: discord.Interaction):
        cfg = await db.get_admin_cfg(i.guild_id)
        cfg["log"]["disabled"] = [k for k in LOG_SECTIONS if k not in sel.values]
        await db.set_admin_cfg(i.guild_id, cfg)
        await show_logs(i, back)

    sel.callback = on_sections
    view.add_item(sel)

    async def build(i: discord.Interaction):
        if not i.response.is_done():
            await i.response.defer()
        audit = i.client.get_cog("AuditLog")
        if not audit:
            return await show_logs(i, back, note="❌ كوج السجلات غير محمّل.")
        ok, msg = await audit.build(i.guild)
        await show_logs(i, back, note=msg)

    async def toggle(i: discord.Interaction):
        cfg = await db.get_admin_cfg(i.guild_id)
        cfg["log"]["enabled"] = not cfg["log"]["enabled"]
        await db.set_admin_cfg(i.guild_id, cfg)
        await show_logs(i, back)

    async def to_admin(i):
        await show_admin(i, back)

    view.add_btn("تحديث الصلاحيات" if built else "إنشاء السجلات", build, discord.ButtonStyle.success, row=1,
                 emoji="🏗️")
    view.add_btn("إيقاف" if lg["enabled"] else "تشغيل", toggle, discord.ButtonStyle.secondary, row=1,
                 emoji="⏸️" if lg["enabled"] else "▶️", disabled=not built)
    view.add_back(to_admin, row=1)
    await show(interaction, emb, view)


async def setup(bot):
    """ملف واجهة فقط، لا يضيف أوامر."""
    pass
