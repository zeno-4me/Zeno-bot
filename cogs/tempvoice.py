"""الرومات الصوتية المؤقتة بواجهة أزرار (نفس خيارات TempVoice)."""
from pathlib import Path

import discord
from discord.ext import commands

from database import db, reply

# بنفس ترتيب الصورة: (المفتاح، الإيموجي، الاسم) — 5 أزرار بكل صف
BUTTONS = [
    ("rename", "✏️", "تغيير اسم"), ("limit", "👥", "حد عدد الأعضاء"), ("privacy", "🔒", "خصوصية قناتك"),
    ("waiting", "🕒", "غرفة الانتظار"), ("chat", "💬", "دردشة"),
    ("trust", "✅", "الثقة"), ("untrust", "❎", "عدم الثقة"), ("invite", "📞", "دعوة"),
    ("kick", "📵", "طرد"), ("region", "🌍", "تغيير منطقة"),
    ("block", "🚫", "حظر"), ("unblock", "⭕", "رفع الحظر"), ("claim", "👑", "اخذ الملكية"),
    ("transfer", "🔁", "نقل ملكية"), ("delete", "🗑️", "حذف"),
]
REGIONS = {"تلقائي": None, "الهند": "india", "سنغافورة": "singapore", "أوروبا (روتردام)": "rotterdam",
           "جنوب أفريقيا": "southafrica", "أمريكا الشرقية": "us-east", "أمريكا الغربية": "us-west",
           "اليابان": "japan", "هونغ كونغ": "hongkong", "البرازيل": "brazil", "سيدني": "sydney"}


ART = Path(__file__).resolve().parent.parent / "assets" / "tempvoice"


async def load_emojis(bot):
    """يرفع أيقونات الأزرار كإيموجيات خاصة بالبوت (مرة وحدة) ويحفظها على bot."""
    try:
        have = {e.name: e for e in await bot.fetch_application_emojis()}
        found = {}
        for key, _, _ in BUTTONS:
            name = f"ztv_{key}"
            found[key] = have.get(name) or await bot.create_application_emoji(
                name=name, image=(ART / f"{key}.png").read_bytes())
        bot.zeno_tv_emojis = found
    except (discord.HTTPException, OSError, AttributeError) as e:
        print(f"⚠️ إيموجيات الرومات المؤقتة (بنستخدم العادية): {e}")


async def send_panel(bot, channel, content=None):
    e = discord.Embed(title="🔊 Voice", color=0x5B5BD6,
                      description="اضغط الزر المطابق للصورة وأنت داخل رومك.")
    e.set_image(url="attachment://panel.png")
    await channel.send(content, embed=e, file=discord.File(ART / "panel.png", filename="panel.png"),
                       view=TempVoiceView(getattr(bot, "zeno_tv_emojis", None)))


async def set_perm(channel, target, **perms):
    ow = channel.overwrites_for(target)
    ow.update(**perms)
    await channel.set_permissions(target, overwrite=None if ow.is_empty() else ow)


async def done(i: discord.Interaction, text: str):
    await reply(i, text, ephemeral=True)


async def waiting_channel(room, data):
    return room.guild.get_channel(data.get("waiting") or 0)


class RenameModal(discord.ui.Modal, title="تغيير اسم الروم"):
    value = discord.ui.TextInput(label="الاسم الجديد", max_length=90)

    def __init__(self, room):
        super().__init__()
        self.room = room

    async def on_submit(self, i):
        if not i.response.is_done():
            await i.response.defer(ephemeral=True)
        await self.room.edit(name=self.value.value)   # ديسكورد يسمح بمرتين كل 10 دقايق
        await i.followup.send("✅ تم تغيير الاسم.", ephemeral=True)


class LimitModal(discord.ui.Modal, title="حد عدد الأعضاء"):
    value = discord.ui.TextInput(label="من 0 (بدون حد) إلى 99", max_length=2)

    def __init__(self, room):
        super().__init__()
        self.room = room

    async def on_submit(self, i):
        if not self.value.value.isdecimal():
            return await done(i, "❌ اكتب رقم.")
        await self.room.edit(user_limit=int(self.value.value))
        await done(i, "✅ تم تحديد العدد.")


def picker(select, callback) -> discord.ui.View:
    view = discord.ui.View(timeout=120)

    async def cb(i):
        if not i.response.is_done():
            await i.response.defer(ephemeral=True)
        try:
            text = await callback(i, select.values[0])
        except discord.HTTPException:
            text = "❌ ما قدرت أنفذ، تأكد من صلاحيات البوت."
        await i.followup.send(text, ephemeral=True)

    select.callback = cb
    view.add_item(select)
    return view


async def do_user(action, i, user, room, data):
    guild = i.guild
    member = guild.get_member(user.id)
    if not member or member.bot or member.id == data["owner"]:
        return "❌ اختر عضو غيرك."
    waiting = await waiting_channel(room, data)
    if action == "trust":
        await set_perm(room, member, view_channel=True, connect=True, send_messages=True)
        return f"✅ {member.mention} صار موثوق."
    if action == "untrust":
        await room.set_permissions(member, overwrite=None)
        return f"تمت إزالة الثقة من {member.mention}."
    if action == "invite":
        await set_perm(room, member, view_channel=True, connect=True)
        try:
            await member.send(f"📞 {i.user.mention} يدعوك لرومه: {room.jump_url}")
        except discord.HTTPException:
            return f"سمحت لـ {member.mention} يدخل، بس خاصه مقفل."
        return "✅ انرسلت الدعوة."
    if action == "kick":
        if not member.voice or member.voice.channel != room:
            return "❌ العضو مو في رومك."
        await member.move_to(None)
        return f"تم طرد {member.mention}."
    if action == "block":
        if member.guild_permissions.administrator:
            return "❌ ما تقدر تحظر إداري."
        await set_perm(room, member, connect=False, send_messages=False)
        if waiting:
            await set_perm(waiting, member, connect=False)
        if member.voice and member.voice.channel == room:
            await member.move_to(None)
        return f"🚫 تم حظر {member.mention} من رومك."
    if action == "unblock":
        await room.set_permissions(member, overwrite=None)
        if waiting:
            await waiting.set_permissions(member, overwrite=None)
        return f"تم رفع الحظر عن {member.mention}."
    if action == "transfer":
        if not member.voice or member.voice.channel != room:
            return "❌ لازم يكون داخل الروم."
        data["owner"] = member.id
        await set_perm(room, member, view_channel=True, connect=True, send_messages=True)
        await db.kv_set(guild.id, "tvroom", room.id, data)
        return f"👑 صار الروم لـ {member.mention}."


class TempVoiceView(discord.ui.View):
    def __init__(self, emojis: dict = None):
        super().__init__(timeout=None)
        for n, (key, emoji, _) in enumerate(BUTTONS):
            b = discord.ui.Button(emoji=(emojis or {}).get(key) or emoji, custom_id=f"ztv:{key}", row=n // 5, style=discord.ButtonStyle.secondary)
            b.callback = self.handler(key)
            self.add_item(b)

    def handler(self, key):
        async def cb(i: discord.Interaction):
            room = i.user.voice.channel if i.user.voice else None
            data = await db.kv_get(i.guild_id, "tvroom", room.id) if room else None
            if not data:
                return await done(i, "❌ لازم تكون داخل روم مؤقت.")
            if key == "claim":
                if any(m.id == data["owner"] for m in room.members):
                    return await done(i, "❌ صاحب الروم موجود.")
                data["owner"] = i.user.id
                await set_perm(room, i.user, view_channel=True, connect=True, send_messages=True)
                await db.kv_set(i.guild_id, "tvroom", room.id, data)
                return await done(i, "👑 صار الروم لك.")
            if i.user.id != data["owner"]:
                return await done(i, "❌ هذا الخيار لصاحب الروم فقط.")
            if getattr(db, "ach_hook", None):
                await db.ach_hook(i.guild_id, i.user.id, "tv_action", 1, None)
            try:
                await self.act(key, i, room, data)
            except discord.HTTPException:
                await done(i, "❌ ما قدرت أنفذ، تأكد من صلاحيات البوت (إدارة القنوات والصلاحيات ونقل الأعضاء).")
        return cb

    async def act(self, key, i, room, data):
        everyone = i.guild.default_role
        if key == "rename":
            return await i.response.send_modal(RenameModal(room))
        if key == "limit":
            return await i.response.send_modal(LimitModal(room))
        if key in ("trust", "untrust", "invite", "kick", "block", "unblock", "transfer"):
            async def chosen(it, user):
                return await do_user(key, it, user, room, data)
            return await reply(i, "اختر العضو:", view=picker(discord.ui.UserSelect(), chosen), ephemeral=True)
        if key == "privacy":
            opts = {"lock": ("قفل الروم", dict(connect=False)), "unlock": ("فتح الروم", dict(connect=None)),
                    "hide": ("إخفاء الروم", dict(view_channel=False)), "show": ("إظهار الروم", dict(view_channel=None)),
                    "nochat": ("قفل الدردشة", dict(send_messages=False)), "chat": ("فتح الدردشة", dict(send_messages=None))}
            sel = discord.ui.Select(options=[discord.SelectOption(label=v[0], value=k) for k, v in opts.items()])

            async def chosen(it, value):
                await set_perm(room, everyone, **opts[value][1])
                return f"✅ {opts[value][0]}."
            return await reply(i, "خصوصية الروم:", view=picker(sel, chosen), ephemeral=True)
        if key == "region":
            sel = discord.ui.Select(options=[discord.SelectOption(label=k) for k in REGIONS])

            async def chosen(it, value):
                await room.edit(rtc_region=REGIONS[value])
                return f"🌍 المنطقة: {value}"
            return await reply(i, "اختر المنطقة:", view=picker(sel, chosen), ephemeral=True)
        if not i.response.is_done():
            await i.response.defer(ephemeral=True)
        if key == "chat":
            closed = room.overwrites_for(everyone).send_messages is False
            await set_perm(room, everyone, send_messages=None if closed else False)
            await set_perm(room, i.user, send_messages=True)
            return await done(i, "💬 فتحت الدردشة." if closed else "💬 قفلت الدردشة.")
        if key == "waiting":
            waiting = await waiting_channel(room, data)
            if waiting:
                await waiting.delete()
                data["waiting"] = 0
                await set_perm(room, everyone, connect=None)
                text = "تم إلغاء غرفة الانتظار."
            else:
                waiting = await i.guild.create_voice_channel(f"⏳ انتظار {i.user.display_name}"[:90], category=room.category)
                await set_perm(room, everyone, connect=False)
                await set_perm(room, i.user, connect=True)
                data["waiting"] = waiting.id
                text = f"🕒 انفتحت غرفة الانتظار {waiting.mention}، ويوصلك تنبيه لما أحد يدخلها."
            await db.kv_set(i.guild_id, "tvroom", room.id, data)
            return await done(i, text)
        if key == "delete":
            await done(i, "🗑️ جاري الحذف...")
            await remove_room(room, data)


async def remove_room(room, data):
    waiting = await waiting_channel(room, data)
    for ch in (waiting, room):
        if ch:
            try:
                await ch.delete(reason="روم مؤقت")
            except discord.NotFound:
                pass
    await db.kv_del(room.guild.id, "tvroom", room.id)


class AcceptView(discord.ui.View):
    def __init__(self, room, member):
        super().__init__(timeout=300)
        self.room, self.member = room, member

    @discord.ui.button(label="إدخال", style=discord.ButtonStyle.success)
    async def accept(self, i, b):
        data = await db.kv_get(i.guild_id, "tvroom", self.room.id)
        if not data or i.user.id != data["owner"]:
            return await done(i, "❌ لصاحب الروم فقط.")
        if not self.member.voice:
            return await done(i, "العضو طلع.")
        await set_perm(self.room, self.member, connect=True, view_channel=True)
        await self.member.move_to(self.room)
        await done(i, "✅ دخل.")


class TempVoice(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_view(TempVoiceView())

    @commands.Cog.listener()
    async def on_ready(self):
        if not getattr(self.bot, "zeno_tv_emojis", None):
            await load_emojis(self.bot)
        for gid, cid, data in await db.kv_items("tvroom"):
            guild = self.bot.get_guild(gid)
            if not guild:
                continue
            room = guild.get_channel(int(cid))
            if room is None:
                await db.kv_del(gid, "tvroom", cid)
            elif not room.members:
                await remove_room(room, data)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if before.channel == after.channel:
            return
        gid = member.guild.id
        if before.channel:
            data = await db.kv_get(gid, "tvroom", before.channel.id)
            if data and not before.channel.members:
                await remove_room(before.channel, data)
        if not after.channel or member.bot:
            return
        cfg = await db.kv_get(gid, "tempvoice", default={})
        if after.channel.id == cfg.get("lobby"):
            overwrites = dict(after.channel.category.overwrites) if after.channel.category else {}
            overwrites[member] = discord.PermissionOverwrite(view_channel=True, connect=True, send_messages=True)
            overwrites[member.guild.me] = discord.PermissionOverwrite(
                view_channel=True, connect=True, manage_channels=True, move_members=True, send_messages=True,
                embed_links=True, attach_files=True)
            try:
                room = await member.guild.create_voice_channel(
                    f"🔊 {member.display_name}"[:90], category=after.channel.category, overwrites=overwrites)
                await db.kv_set(gid, "tvroom", room.id, {"owner": member.id, "waiting": 0})
                if getattr(db, "ach_hook", None):
                    await db.ach_hook(gid, member.id, "tv_create", 1, None)
                await member.move_to(room)
                await send_panel(self.bot, room, member.mention)
            except (discord.HTTPException, OSError) as e:
                print(f"⚠️ روم مؤقت: {e}")
            return
        for g, cid, data in await db.kv_items("tvroom"):
            if g == gid and data.get("waiting") == after.channel.id:
                room = member.guild.get_channel(int(cid))
                if room:
                    await room.send(f"<@{data['owner']}> — {member.mention} ينتظر يدخل.", view=AcceptView(room, member))


async def setup(bot):
    await bot.add_cog(TempVoice(bot))
