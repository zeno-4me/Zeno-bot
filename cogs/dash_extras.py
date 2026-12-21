"""أقسام الداشبورد: السبام/الرايد/العقوبات، الرومات المؤقتة، الاقتراحات والتذاكر."""
import base64
import asyncio
import io
import re
from urllib.parse import urlparse

import aiohttp
import discord

from database import db, reply
from zutils import parse_duration, format_duration
try:
    from cogs.dash_common import NavView, ModalBase, show, onoff
    from cogs import tempvoice as tv
except ImportError:
    from dash_common import NavView, ModalBase, show, onoff
    import tempvoice as tv

ACTION_WORDS = {"timeout": "timeout", "كتم": "timeout", "kick": "kick", "طرد": "kick", "ban": "ban", "حظر": "ban"}


async def _update(guild_id: int, kind: str, **changes):
    cfg = await db.kv_get(guild_id, kind, default={})
    cfg.update(changes)
    await db.kv_set(guild_id, kind, "", cfg)


def rules_to_text(rules: dict) -> str:
    out = []
    for n, r in sorted(rules.items(), key=lambda x: int(x[0])):
        dur = ""
        if r["action"] == "timeout":
            s = r["seconds"]
            size, unit = next((z, u) for z, u in ((86400, "d"), (3600, "h"), (60, "m"), (1, "s")) if s % z == 0)
            dur = f" {s // size}{unit}"
        out.append(f"{n} = {r['action']}{dur}")
    return "\n".join(out)


def parse_rules(text: str) -> dict:
    rules = {}
    for line in filter(None, (l.strip() for l in text.splitlines())):
        num, sep, rest = line.partition("=")
        parts = rest.split()
        action = ACTION_WORDS.get(parts[0].lower()) if parts else None
        if not sep or not num.strip().isdecimal() or not action:
            raise ValueError(line)
        rule = {"action": action}
        if action == "timeout":
            rule["seconds"] = parse_duration("".join(parts[1:]))
            if not rule["seconds"]:
                raise ValueError(line)
        rules[str(int(num))] = rule
    return rules


class NumbersModal(ModalBase):
    """نافذة أرقام عامة: fields = [(المفتاح، العنوان، القيمة الحالية)]."""
    def __init__(self, title, kind, fields, back):
        super().__init__(title=title)
        self.kind, self.back, self.inputs = kind, back, {}
        for key, label, value in fields:
            item = discord.ui.TextInput(label=label, default=str(value), max_length=6)
            self.inputs[key] = item
            self.add_item(item)

    async def on_submit(self, i):
        if not all(x.value.isdecimal() for x in self.inputs.values()):
            return await reply(i, "❌ كل الخانات لازم أرقام.", ephemeral=True)
        await _update(i.guild_id, self.kind, **{k: int(v.value) for k, v in self.inputs.items()})
        await self.back(i)


class RulesModal(ModalBase, title="العقوبات حسب عدد التحذيرات"):
    rules = discord.ui.TextInput(label="سطر لكل عقوبة", style=discord.TextStyle.paragraph, required=False,
                                 placeholder="3 = كتم 1h\n5 = طرد\n7 = حظر")

    def __init__(self, current, back):
        super().__init__()
        self.back = back
        self.rules.default = rules_to_text(current)

    async def on_submit(self, i):
        try:
            rules = parse_rules(self.rules.value)
        except ValueError as e:
            return await reply(i, f"❌ سطر غير مفهوم: `{e}`\nالصيغة: `3 = كتم 1h`", ephemeral=True)
        await _update(i.guild_id, "protect", rules=rules)
        await self.back(i)


async def open_protection(interaction: discord.Interaction, back):
    gid = interaction.guild_id
    st = await db.get_guild_settings(gid)
    c = await db.kv_get(gid, "protect", default={})
    emb = discord.Embed(title="🚨 السبام والرايد والعقوبات", color=discord.Color.red(),
                        description="التشغيل والإيقاف من صفحة الحماية.")
    emb.add_field(name=f"السبام: {onoff(st.get('anti_spam'))}", inline=False,
                  value=f"{c.get('spam_count', 6)} رسائل خلال {c.get('spam_seconds', 8)}ث أو أكثر من "
                        f"{c.get('max_mentions', 6)} منشن ← كتم {format_duration(c.get('spam_mute', 300))}")
    emb.add_field(name=f"الرايد: {onoff(c.get('raid_enabled'))}", inline=False,
                  value=f"{c.get('raid_joins', 8)} دخول خلال {c.get('raid_seconds', 20)}ث ← تنبيه في السجل وطرد "
                        f"الحسابات الأصغر من {c.get('raid_min_age', 7)} يوم لمدة 10 دقايق (0 = تنبيه فقط)")
    emb.add_field(name=f"العقوبات التلقائية: {onoff(c.get('punish_enabled'))}", inline=False,
                  value=rules_to_text(c.get("rules", {})) or "ما فيه عقوبات محددة")
    view = NavView()

    async def again(i):
        await open_protection(i, back)

    async def spam_cfg(i):
        await i.response.send_modal(NumbersModal("إعدادات السبام", "protect", [
            ("spam_count", "عدد الرسائل", c.get("spam_count", 6)), ("spam_seconds", "خلال (ثانية)", c.get("spam_seconds", 8)),
            ("max_mentions", "أقصى منشن بالرسالة", c.get("max_mentions", 6)),
            ("spam_mute", "مدة الكتم (ثانية)", c.get("spam_mute", 300))], again))

    async def raid_cfg(i):
        await i.response.send_modal(NumbersModal("إعدادات الرايد", "protect", [
            ("raid_joins", "عدد الداخلين", c.get("raid_joins", 8)), ("raid_seconds", "خلال (ثانية)", c.get("raid_seconds", 20)),
            ("raid_min_age", "طرد الحسابات الأصغر من (يوم)", c.get("raid_min_age", 7))], again))

    async def rules(i):
        await i.response.send_modal(RulesModal(c.get("rules", {}), again))

    view.add_btn("إعدادات السبام", spam_cfg, row=0, emoji="🚫")
    view.add_btn("إعدادات الرايد", raid_cfg, row=0, emoji="🚨")
    view.add_btn("تعديل العقوبات", rules, row=0, emoji="⚖️")
    view.add_back(back, row=1)
    await show(interaction, emb, view)


async def open_tempvoice(interaction: discord.Interaction, back):
    guild = interaction.guild
    c = await db.kv_get(guild.id, "tempvoice", default={})
    lobby = guild.get_channel(c.get("lobby", 0))
    emb = discord.Embed(title="🔊 الرومات المؤقتة", color=0xD23153,
                        description=f"**روم الإنشاء:** {lobby.mention if lobby else 'غير محدد'}\n"
                                    "العضو يدخل روم الإنشاء فينفتح له روم خاص مع واجهة التحكم.")
    view = NavView()

    async def create(i):
        if not i.response.is_done():
            await i.response.defer()
        try:
            cat = await guild.create_category("الرومات المؤقتة")
            text = await guild.create_text_channel("واجهة-الروم", category=cat, overwrites={
                guild.default_role: discord.PermissionOverwrite(send_messages=False),
                guild.me: discord.PermissionOverwrite(send_messages=True, embed_links=True, attach_files=True)})
            voice = await guild.create_voice_channel("➕ إنشاء روم", category=cat)
            await tv.send_panel(i.client, text)
        except discord.HTTPException:
            return await reply(i, "❌ أحتاج صلاحية إدارة القنوات والصلاحيات.", ephemeral=True)
        await _update(guild.id, "tempvoice", lobby=voice.id)
        await open_tempvoice(i, back)

    async def pick(i):
        v = NavView()
        sel = discord.ui.ChannelSelect(channel_types=[discord.ChannelType.voice])

        async def cb(it):
            await _update(guild.id, "tempvoice", lobby=sel.values[0].id)
            await open_tempvoice(it, back)

        sel.callback = cb
        v.add_item(sel)

        async def again(it):
            await open_tempvoice(it, back)

        v.add_back(again, row=1)
        await show(i, emb, v)

    async def off(i):
        await _update(guild.id, "tempvoice", lobby=0)
        await open_tempvoice(i, back)

    async def resend(i):
        if not i.response.is_done():
            await i.response.defer()
        try:
            await tv.send_panel(i.client, i.channel)
            await reply(i, "✅ انرسلت الواجهة هنا.", ephemeral=True)
        except discord.HTTPException:
            await reply(i, "❌ ما أقدر أرسل هنا (أحتاج إرسال الرسائل وإرفاق الملفات).", ephemeral=True)

    view.add_btn("إرسال الواجهة هنا", resend, row=1, emoji="📨")
    view.add_btn("إنشاء تلقائي", create, discord.ButtonStyle.success, row=0)
    view.add_btn("اختيار روم موجود", pick, row=0)
    view.add_btn("إيقاف", off, discord.ButtonStyle.danger, row=0)
    view.add_back(back, row=2)
    await show(interaction, emb, view)


async def open_community(interaction: discord.Interaction, back):
    guild = interaction.guild
    c = await db.kv_get(guild.id, "community", default={})
    ch = guild.get_channel(c.get("suggest_channel", 0))
    hours = c.get("autoclose_hours", 0)
    emb = discord.Embed(title="💡 الاقتراحات والتذاكر", color=discord.Color.blurple(), description=(
        f"**روم الاقتراحات:** {ch.mention if ch else 'نفس روم الأمر'}\n"
        f"**تقييم الدعم بالخاص:** {onoff(c.get('rating'))}\n"
        f"**إغلاق التذاكر الخاملة:** {f'بعد {hours} ساعة' if hours else 'معطل'}"))
    view = NavView()
    sel = discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text], placeholder="روم الاقتراحات",
                                   min_values=0, row=0)

    async def again(i):
        await open_community(i, back)

    async def chosen(i):
        await _update(guild.id, "community", suggest_channel=sel.values[0].id if sel.values else 0)
        await again(i)

    async def rating(i):
        await _update(guild.id, "community", rating=not c.get("rating"))
        await again(i)

    async def autoclose(i):
        await i.response.send_modal(NumbersModal("الإغلاق التلقائي", "community",
                                                 [("autoclose_hours", "بعد كم ساعة خمول (0 = إيقاف)", hours)], again))

    sel.callback = chosen
    view.add_item(sel)
    view.add_btn("تشغيل/إيقاف التقييم", rating, row=1)
    view.add_btn("مدة الإغلاق التلقائي", autoclose, row=1)
    view.add_back(back, row=2)
    await show(interaction, emb, view)


SMALL_IMAGE = 512 * 1024          # صورة عادية أصغر من هذا: تنحفظ وننرسلها مع كل فاصل، وغيرها نرسله كرابط
CDN_HOSTS = ("cdn.discordapp.com", "media.discordapp.net")
URL = re.compile(r"https?://\S+")


async def download(url: str, limit: int):
    """ينزّل ملف من رابط. يرجع (bytes, content_type)."""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as http:
            async with http.get(url) as r:
                if r.status != 200:
                    raise ValueError("ما قدرت أحمّل الرابط.")
                if r.content_length and r.content_length > limit:
                    raise ValueError("الملف أكبر من حد الرفع في السيرفر.")
                data = await r.content.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("الملف أكبر من حد الرفع في السيرفر.")
                return data, (r.content_type or "")
    except aiohttp.ClientError:
        raise ValueError("ما قدرت أحمّل الرابط.")


async def make_record(channel, guild, attachment=None, url=None) -> dict:
    """يجهز الفاصل: صورة صغيرة تنحفظ، وغيرها (فيديو، gif، صورة كبيرة) نرفعه مرة وحدة وننسخ رابطه."""
    limit = guild.filesize_limit
    if attachment:
        ctype, name, size = attachment.content_type or "", attachment.filename, attachment.size
        if size > limit:
            raise ValueError(f"الملف أكبر من حد الرفع في السيرفر ({limit // 1048576}MB).")
        data = await attachment.read()
    else:
        host = (urlparse(url).hostname or "").lower()
        if host not in CDN_HOSTS:
            return {"type": "link", "url": url}      # رابط خارجي: ننرسله كما هو ويتحول لإيمبود
        data, ctype = await download(url, limit)
        name = (urlparse(url).path.rsplit("/", 1)[-1] or "separator")[:80]
    if not ctype.startswith(("image/", "video/")):
        raise ValueError("لازم صورة أو فيديو أو gif.")
    if ctype.startswith("image/") and ctype != "image/gif" and len(data) <= SMALL_IMAGE:
        return {"type": "bytes", "data": base64.b64encode(data).decode(), "name": name}
    stored = await channel.send("📎 ملف الفاصل — لا تحذف هذي الرسالة.", file=discord.File(io.BytesIO(data), filename=name))
    return {"type": "msg", "channel": channel.id, "message": stored.id, "name": name}


async def open_separator(interaction: discord.Interaction, back):
    guild = interaction.guild
    cfg = await db.get_separator(guild.id)
    items = [(guild.get_channel(int(c)), rec) for c, rec in cfg["channels"].items()]
    items = [(c, r) for c, r in items if c]
    emb = discord.Embed(title="➖ الفاصل", color=discord.Color.blurple(), description=(
        "لكل روم صورته (أو فيديو أو gif) ينرسلها البوت بعد الرسائل فيه.\n"
        "إذا انكتبت عدة رسائل ورا بعض ينرسل فاصل واحد بعدها (ينتظر ثانيتين).\n\n"
        f"**الحالة:** {onoff(cfg.get('enabled'))} • **حذف الفاصل السابق:** {onoff(cfg.get('delete_previous'))}\n\n"
        + ("\n".join(f"{c.mention} — {_kind_label(r)}" for c, r in items) or "ما حددت أي روم بعد.")))
    emb.set_footer(text="البوت يحتاج إرسال الرسائل وإرفاق الملفات في الرومات")
    view = NavView()
    pick = discord.ui.ChannelSelect(placeholder="➕ اختر روم (أو أكثر) لتعيين صورة لها",
                                    channel_types=[discord.ChannelType.text], min_values=1, max_values=10, row=0)

    async def again(i):
        await open_separator(i, back)

    async def set_image(i):
        targets = pick.values
        if len(cfg["channels"]) + len([t for t in targets if str(t.id) not in cfg["channels"]]) > 25:
            return await reply(i, "❌ الحد الأقصى 25 روم.", ephemeral=True)
        if not i.response.is_done():
            await i.response.defer()
        names = " ".join(t.mention for t in targets)
        await i.followup.send(f"📸 ارسل صورة أو فيديو أو gif هنا في الشات (مرفق أو رابط) وتنحط لـ {names}. عندك دقيقة ونص.\n"
                              "الملفات الكبيرة والفيديوهات والـ gif ينرفعون مرة وحدة في هذا الروم وينرسل رابطهم كإيمبود، "
                              "فلا تحذف رسالة الملف.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        try:
            msg = await i.client.wait_for(
                "message", timeout=90,
                check=lambda m: m.author.id == i.user.id and m.channel.id == i.channel_id and (m.attachments or URL.search(m.content)))
        except asyncio.TimeoutError:
            return await i.followup.send("⌛ انتهى الوقت.", ephemeral=True)
        try:
            async with i.channel.typing():
                rec = await make_record(i.channel, guild, attachment=msg.attachments[0] if msg.attachments else None,
                                        url=None if msg.attachments else URL.search(msg.content)[0])
        except ValueError as e:
            return await i.followup.send(f"❌ {e}", ephemeral=True)
        except discord.HTTPException as e:
            return await i.followup.send(f"❌ ما قدرت أرفع الملف: `{e}`", ephemeral=True)
        finally:
            try:
                await msg.delete()
            except discord.HTTPException:
                pass
        fresh = await db.get_separator(guild.id)
        for t in targets:
            fresh["channels"][str(t.id)] = rec
        await db.kv_set(guild.id, "separator", "", fresh)
        await again(i)

    async def toggle(i):
        if not cfg["channels"] and not cfg.get("enabled"):
            return await reply(i, "❌ حدد صورة لروم واحد على الأقل أول.", ephemeral=True)
        await _update(guild.id, "separator", enabled=not cfg.get("enabled"))
        await again(i)

    async def toggle_delete(i):
        await _update(guild.id, "separator", delete_previous=not cfg.get("delete_previous"))
        await again(i)

    pick.callback = set_image
    view.add_item(pick)
    if items:
        options = [discord.SelectOption(label=f"#{c.name}"[:100], value=str(c.id)) for c, _ in items[:25]]
        look = discord.ui.Select(placeholder="👁️ معاينة فاصل روم", options=options, row=1)
        drop = discord.ui.Select(placeholder="🗑️ إزالة فاصل روم", options=options, row=2)

        async def preview(i):
            file, text = await i.client.get_cog("Separator").payload(guild, int(look.values[0]), cfg)
            if not (file or text):
                return await reply(i, "❌ ما لقيت الملف.", ephemeral=True)
            if file:
                await i.response.send_message(file=file, ephemeral=True)
            else:
                await i.response.send_message(text, ephemeral=True)

        async def remove(i):
            fresh = await db.get_separator(guild.id)
            fresh["channels"].pop(drop.values[0], None)
            await db.kv_set(guild.id, "separator", "", fresh)
            await again(i)

        look.callback, drop.callback = preview, remove
        view.add_item(look)
        view.add_item(drop)
    view.add_btn("تشغيل/إيقاف", toggle, discord.ButtonStyle.success, row=3, emoji="🔘")
    view.add_btn("حذف الفاصل السابق", toggle_delete, row=3, emoji="🧹")
    view.add_back(back, row=3)
    await show(interaction, emb, view)


def _kind_label(rec) -> str:
    if not rec:
        return "❌ ما حددت"
    return {"bytes": "✅ صورة", "msg": "✅ ملف مرفوع (يُرسل كرابط)", "link": "✅ رابط"}.get(rec.get("type", "bytes"), "✅ محدد")


ANNOUNCE_MODES = {"here": "في نفس الروم (وتنحذف بعد 30 ثانية)", "channel": "في روم محدد",
                  "dm": "خاص للعضو", "off": "بدون تنبيه"}


async def open_achievements(interaction: discord.Interaction, back):
    import achievements_data as AD
    guild = interaction.guild
    c = await db.kv_get(guild.id, "ach", default={})
    enabled, mode = c.get("enabled", True), c.get("announce", "here")
    retro = c.get("retro", True)
    explicit = c.get("channels", {})
    cog = interaction.client.get_cog("Achievements")
    auto = cog.detect(guild) if cog else {}
    lines = []
    for role, (emoji, label, _) in AD.CHANNEL_ROLES.items():
        cid = explicit.get(role) or next((k for k, v in auto.items() if v == role), 0)
        ch = guild.get_channel(cid)
        lines.append(f"{emoji} {label}: {ch.mention if ch else '—'}" + (" ✏️" if role in explicit else (" 🤖" if ch else "")))
    ann = guild.get_channel(c.get("announce_channel", 0))
    emb = discord.Embed(title="🏆 الإنجازات", color=discord.Color.gold(), description=(
        f"**الحالة:** {onoff(enabled)} • **يحسب نشاط الماضي:** {onoff(retro)}\n"
        f"**التنبيهات:** {ANNOUNCE_MODES[mode]}" + (f" {ann.mention}" if mode == "channel" and ann else "") + "\n\n"
        "**ربط الرومات بالمهام** (✏️ يدوي • 🤖 تعرّف تلقائي من الاسم):\n" + "\n".join(lines)))
    emb.set_footer(text="110 إنجاز • مهام يومية وأسبوعية • /rank و /achievements و /quests")
    view = NavView()

    async def again(i):
        await open_achievements(i, back)

    async def toggle(i):
        await _update(guild.id, "ach", enabled=not enabled)
        await again(i)

    async def toggle_retro(i):
        await _update(guild.id, "ach", retro=not retro)
        await again(i)

    mode_sel = discord.ui.Select(placeholder="🔔 طريقة التنبيه بالإنجاز", row=0, options=[
        discord.SelectOption(label=v, value=k, default=(k == mode)) for k, v in ANNOUNCE_MODES.items()])

    async def set_mode(i):
        await _update(guild.id, "ach", announce=mode_sel.values[0])
        await again(i)

    mode_sel.callback = set_mode
    view.add_item(mode_sel)

    async def pick_announce(i):
        v = NavView()
        sel = discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text], placeholder="روم التنبيهات")

        async def cb(it):
            await _update(guild.id, "ach", announce="channel", announce_channel=sel.values[0].id)
            await again(it)

        sel.callback = cb
        v.add_item(sel)
        v.add_back(again, row=1)
        await show(i, emb, v)

    async def pick_role(i):
        v = NavView()
        roles = discord.ui.Select(placeholder="اختر نوع الروم", row=0, options=[
            discord.SelectOption(label=label, value=k, emoji=e) for k, (e, label, _) in AD.CHANNEL_ROLES.items()])
        chans = discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text], placeholder="ثم اختر الروم", row=1)
        state = {}

        async def role_cb(it):
            state["role"] = roles.values[0]
            if not it.response.is_done():
                await it.response.defer()

        async def chan_cb(it):
            if "role" not in state:
                return await reply(it, "❌ اختر نوع الروم أول.", ephemeral=True)
            cur = (await db.kv_get(guild.id, "ach", default={})).get("channels", {})
            cur[state["role"]] = chans.values[0].id
            await _update(guild.id, "ach", channels=cur)
            await again(it)

        async def reset(it):
            await _update(guild.id, "ach", channels={})
            await again(it)

        roles.callback, chans.callback = role_cb, chan_cb
        v.add_item(roles)
        v.add_item(chans)
        v.add_btn("رجوع للتعرّف التلقائي", reset, discord.ButtonStyle.danger, row=2, emoji="🤖")
        v.add_back(again, row=2)
        await show(i, emb, v)

    view.add_btn("تشغيل/إيقاف", toggle, discord.ButtonStyle.success, row=1, emoji="🔘")
    view.add_btn("يحسب الماضي", toggle_retro, row=1, emoji="⏪")
    view.add_btn("روم التنبيهات", pick_announce, row=1, emoji="📍")
    view.add_btn("ربط الرومات", pick_role, discord.ButtonStyle.primary, row=2, emoji="🔗")
    view.add_back(back, row=3)
    await show(interaction, emb, view)


async def open_ai(interaction: discord.Interaction, back):
    from cogs import ai_chat as ai
    guild = interaction.guild
    c = await db.kv_get(guild.id, "ai", default={})
    enabled, thinking = c.get("enabled", False), c.get("thinking", False)
    model = c.get("model") if c.get("model") in ai.MODELS else ai.DEFAULT_MODEL
    channels = [guild.get_channel(x) for x in c.get("channels", [])]
    cooldown = c.get("cooldown", 8)
    emb = discord.Embed(title="🤖 الذكاء الاصطناعي (Gemma 4)", color=discord.Color.from_rgb(66, 133, 244), description=(
        f"**الحالة:** {onoff(enabled)} • **التفكير العميق:** {onoff(thinking)} (أبطأ وأدق)\n"
        f"**مفتاح API:** {'✅ موجود' if ai.api_key() else '❌ ناقص — أضف GEMINI_API_KEY في متغيرات الاستضافة'}\n"
        f"**الموديل:** {ai.MODELS[model]}\n**فاصل الرد لكل عضو:** {cooldown} ثانية\n"
        f"**الرومات:** {' '.join(ch.mention for ch in channels if ch) or '—'}\n\n"
        "يرد البوت لما أحد يمنشنه داخل الرومات المحددة. ⚠️ نص رسالة العضو (ومنقولته إن رد على رسالة) يرسل لـGoogle."))
    view = NavView()

    async def again(i):
        await open_ai(i, back)

    sel = discord.ui.ChannelSelect(placeholder="📍 اختر الرومات اللي يرد فيها", channel_types=[discord.ChannelType.text],
                                   min_values=0, max_values=25, row=0, default_values=[ch for ch in channels if ch])

    async def chosen(i):
        await _update(guild.id, "ai", channels=[x.id for x in sel.values])
        await again(i)

    sel.callback = chosen
    view.add_item(sel)
    msel = discord.ui.Select(placeholder="🧠 الموديل", row=1, options=[
        discord.SelectOption(label=v, value=k, default=(k == model)) for k, v in ai.MODELS.items()])

    async def set_model(i):
        await _update(guild.id, "ai", model=msel.values[0])
        await again(i)

    msel.callback = set_model
    view.add_item(msel)

    async def toggle(i):
        if not enabled and not (c.get("channels")):
            return await reply(i, "❌ حدد رومات أول.", ephemeral=True)
        await _update(guild.id, "ai", enabled=not enabled)
        await again(i)

    async def toggle_think(i):
        await _update(guild.id, "ai", thinking=not thinking)
        await again(i)

    async def cd(i):
        await i.response.send_modal(NumbersModal("فاصل الرد", "ai", [("cooldown", "ثواني بين رد ورد لنفس العضو", cooldown)], again))

    async def persona(i):
        class PersonaModal(ModalBase, title="شخصية البوت"):
            text = discord.ui.TextInput(label="التعليمات (اتركها فاضية للافتراضية)", style=discord.TextStyle.paragraph,
                                        required=False, max_length=1500, default=(c.get("persona") or "")[:1500])

            async def on_submit(self, it):
                await _update(guild.id, "ai", persona=self.text.value.strip())
                await again(it)

        await i.response.send_modal(PersonaModal())

    async def test(i):
        if not i.response.is_done():
            await i.response.defer(ephemeral=True)
        cog = i.client.get_cog("AIChat")
        cfg = await cog.cfg(guild.id)
        answer, err = await cog.ask(cfg, [("user", "[اختبار]: قل مرحبا بجملة وحدة")])
        await i.followup.send(f"✅ {answer[:500]}" if answer else f"❌ فشل الاتصال: `{err}`", ephemeral=True)

    view.add_btn("تشغيل/إيقاف", toggle, discord.ButtonStyle.success, row=2, emoji="🔘")
    view.add_btn("تفكير عميق", toggle_think, row=2, emoji="💭")
    view.add_btn("فاصل الرد", cd, row=2, emoji="⏱️")
    view.add_btn("الشخصية", persona, row=2, emoji="🎭")
    view.add_btn("اختبار", test, discord.ButtonStyle.primary, row=3, emoji="🧪")
    view.add_back(back, row=3)
    await show(interaction, emb, view)


async def setup(bot):
    """ملف مساعد فقط."""
