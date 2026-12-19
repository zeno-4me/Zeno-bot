"""/help و /suggest و /remind و القيفاواي."""
import random
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from database import db, reply
from zutils import parse_duration, format_duration, DURATION_HELP
try:
    from cogs.admin_core import ADMIN_COMMANDS, MEMBER_COMMANDS, cmd_cfg, section_cfg, evaluate
except ImportError:
    from admin_core import ADMIN_COMMANDS, MEMBER_COMMANDS, cmd_cfg, section_cfg, evaluate

NONE = discord.AllowedMentions.none()


# ───────────── المساعدة ─────────────
async def help_pages(interaction) -> dict:
    acfg = await db.get_admin_cfg_ro(interaction.guild_id)
    perms = interaction.channel.permissions_for(interaction.user)
    pages = {}
    for title, keys, section in (("👥 أوامر الأعضاء", MEMBER_COMMANDS, "member"), ("🛡️ أوامر الإدارة", ADMIN_COMMANDS, "admin")):
        sc = section_cfg(acfg, section)
        prefix = sc.get("text_prefix") or ""
        lines = []
        for key, (emoji, label, _) in keys.items():
            if not evaluate(interaction.user, interaction.channel, key, acfg, perms)[0]:
                continue
            line = f"{emoji} `/{key}` — {label}"
            aliases = cmd_cfg(acfg, key)["aliases"] if sc.get("text_enabled", True) else []
            if aliases:
                line += "\n↳ " + " • ".join(f"`{prefix}{a}`" for a in aliases)
            lines.append(line)
        chunk, n = "", 1
        for line in lines:
            if len(chunk) + len(line) > 3800:
                pages[f"{title} {n}"] = chunk
                chunk, n = "", n + 1
            chunk += line + "\n"
        if chunk:
            pages[title if n == 1 else f"{title} {n}"] = chunk
    pages["🎮 الألعاب"] = "اكتب `Z.Game` في الشات وتطلع لك قائمة الألعاب الحالية."
    return pages


class HelpView(discord.ui.View):
    def __init__(self, owner_id: int, pages: dict):
        super().__init__(timeout=300)
        self.owner_id, self.pages = owner_id, pages
        sel = discord.ui.Select(placeholder="اختر القسم", options=[discord.SelectOption(label=t, value=t) for t in pages])

        async def pick(i: discord.Interaction):
            if i.user.id != self.owner_id:
                return await reply(i, "اكتب /help عشان تطلع لك قائمتك.", ephemeral=True)
            if not i.response.is_done():
                await i.response.defer()
            await i.edit_original_response(embed=self.embed(sel.values[0]))

        sel.callback = pick
        self.add_item(sel)

    def embed(self, title):
        return discord.Embed(title=title, description=self.pages[title], color=discord.Color.blurple())


# ───────────── الاقتراحات ─────────────
def suggestion_embed(data: dict) -> discord.Embed:
    status, color = {"open": ("🗳️ التصويت مفتوح", 0x5865F2), "yes": ("✅ تم قبول الاقتراح", 0x57F287),
                     "no": ("❌ تم رفض الاقتراح", 0xED4245)}[data["status"]]
    e = discord.Embed(title="💡 اقتراح جديد", color=color,
                      description="\n".join(f"> {line}" for line in data["text"].splitlines()))
    if data.get("name"):
        e.set_author(name=data["name"], icon_url=data.get("avatar"))
    e.add_field(name="صاحب الاقتراح", value=f"<@{data['author']}>")
    e.add_field(name="الحالة", value=status)
    return e


class SuggestView(discord.ui.View):
    """العداد يظهر على أزرار التصويت نفسها."""
    def __init__(self, data: dict = None):
        super().__init__(timeout=None)
        if data:
            votes = list(data["votes"].values())
            self.up.label, self.down.label = str(votes.count(1)), str(votes.count(-1))
            self.up.disabled = self.down.disabled = data["status"] != "open"

    async def _act(self, i: discord.Interaction, vote=None, status=None):
        data = await db.kv_get(i.guild_id, "suggest", i.message.id)
        if not data:
            return await reply(i, "❌ هذا الاقتراح غير موجود.", ephemeral=True)
        if status:
            if not i.user.guild_permissions.manage_guild:
                return await reply(i, "❌ القبول والرفض للإدارة.", ephemeral=True)
            data["status"] = status
        elif data["status"] != "open":
            return await reply(i, "❌ التصويت مقفل.", ephemeral=True)
        elif data["votes"].get(str(i.user.id)) == vote:
            del data["votes"][str(i.user.id)]   # ضغط نفس الزر مرة ثانية = سحب الصوت
        else:
            data["votes"][str(i.user.id)] = vote
        await db.kv_set(i.guild_id, "suggest", i.message.id, data)
        if not i.response.is_done():
            await i.response.defer()
        await i.message.edit(embed=suggestion_embed(data), view=SuggestView(data))

    @discord.ui.button(label="0", emoji="👍", style=discord.ButtonStyle.success, custom_id="zsug:up")
    async def up(self, i, b):
        await self._act(i, vote=1)

    @discord.ui.button(label="0", emoji="👎", style=discord.ButtonStyle.danger, custom_id="zsug:down")
    async def down(self, i, b):
        await self._act(i, vote=-1)

    @discord.ui.button(label="قبول", style=discord.ButtonStyle.secondary, custom_id="zsug:yes")
    async def yes(self, i, b):
        await self._act(i, status="yes")

    @discord.ui.button(label="رفض", style=discord.ButtonStyle.secondary, custom_id="zsug:no")
    async def no(self, i, b):
        await self._act(i, status="no")


# ───────────── القيفاواي ─────────────
def giveaway_embed(d: dict) -> discord.Embed:
    e = discord.Embed(title=f"🎉 {d['prize']}", color=0xF1C40F)
    if d.get("ended"):
        won = " ".join(f"<@{u}>" for u in d["won"]) or "ما فيه مشاركين"
        e.description = f"انتهى السحب\n**الفايزين:** {won}"
    else:
        e.description = f"ينتهي <t:{int(d['end'])}:R>\nعدد الفايزين: **{d['winners']}**"
    e.set_footer(text=f"المشاركين: {len(d['entries'])}")
    return e


class GiveawayView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="مشاركة / انسحاب", emoji="🎉", style=discord.ButtonStyle.primary, custom_id="zgw:join")
    async def join(self, i: discord.Interaction, b):
        d = await db.kv_get(i.guild_id, "giveaway", i.message.id)
        if not d or d.get("ended"):
            return await reply(i, "❌ السحب منتهي.", ephemeral=True)
        if i.user.id in d["entries"]:
            d["entries"].remove(i.user.id)
            text = "انسحبت من السحب."
        else:
            d["entries"].append(i.user.id)
            text = "✅ دخلت السحب، بالتوفيق!"
            if getattr(db, "ach_hook", None):
                await db.ach_hook(i.guild_id, i.user.id, "giveaway_join", 1, i.channel)
        await db.kv_set(i.guild_id, "giveaway", i.message.id, d)
        await reply(i, text, ephemeral=True)
        try:
            await i.message.edit(embed=giveaway_embed(d))
        except discord.HTTPException:
            pass


class Community(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.loop.start()

    async def cog_load(self):
        self.bot.add_view(SuggestView())
        self.bot.add_view(GiveawayView())

    def cog_unload(self):
        self.loop.cancel()

    @app_commands.command(name="help", description="قائمة الأوامر واختصاراتها النصية")
    @app_commands.guild_only()
    async def help(self, interaction: discord.Interaction):
        pages = await help_pages(interaction)
        view = HelpView(interaction.user.id, pages)
        await reply(interaction, embed=view.embed(next(iter(pages))), view=view, ephemeral=True)

    @app_commands.command(name="suggest", description="أرسل اقتراحك للسيرفر")
    @app_commands.guild_only()
    async def suggest(self, interaction: discord.Interaction, text: app_commands.Range[str, 3, 1500]):
        cfg = await db.kv_get(interaction.guild_id, "community", default={})
        ch = interaction.guild.get_channel(cfg.get("suggest_channel", 0)) or interaction.channel
        data = {"text": text, "author": interaction.user.id, "status": "open", "votes": {},
                "name": interaction.user.display_name, "avatar": interaction.user.display_avatar.url}
        try:
            msg = await ch.send(embed=suggestion_embed(data), view=SuggestView(data), allowed_mentions=NONE)
        except discord.HTTPException:
            return await reply(interaction, "❌ ما قدرت أرسل في روم الاقتراحات.", ephemeral=True)
        await db.kv_set(interaction.guild_id, "suggest", msg.id, data)
        await reply(interaction, f"✅ انرسل اقتراحك في {ch.mention}", ephemeral=True)

    @app_commands.command(name="remind", description="ذكّرني بعد مدة (مثل 10m أو 5h أو 2d)")
    @app_commands.guild_only()
    async def remind(self, interaction: discord.Interaction, duration: str, text: app_commands.Range[str, 1, 1000]):
        seconds = parse_duration(duration)
        if not seconds:
            return await reply(interaction, f"❌ المدة غير مفهومة. {DURATION_HELP}", ephemeral=True)
        mine = [1 for _, _, d in await db.kv_items("remind") if d["user"] == interaction.user.id]
        if len(mine) >= 10:
            return await reply(interaction, "❌ عندك 10 تذكيرات شغالة، انتظر لين يخلص بعضها.", ephemeral=True)
        await db.kv_set(interaction.guild_id, "remind", time.time_ns(), {
            "user": interaction.user.id, "channel": interaction.channel.id, "at": time.time() + seconds, "text": text})
        await reply(interaction, f"⏰ أبشر، بذكرك بعد {format_duration(seconds)}.", ephemeral=True)

    @app_commands.command(name="giveaway", description="إنشاء سحب في هذا الروم")
    @app_commands.guild_only()
    async def giveaway(self, interaction: discord.Interaction, duration: str,
                       winners: app_commands.Range[int, 1, 20], prize: app_commands.Range[str, 1, 200]):
        seconds = parse_duration(duration)
        if not seconds:
            return await reply(interaction, f"❌ المدة غير مفهومة. {DURATION_HELP}", ephemeral=True)
        d = {"prize": prize, "winners": winners, "end": time.time() + seconds, "entries": [], "won": [],
             "channel": interaction.channel.id, "ended": False}
        msg = await interaction.channel.send(embed=giveaway_embed(d), view=GiveawayView())
        await db.kv_set(interaction.guild_id, "giveaway", msg.id, d)
        await reply(interaction, f"✅ بدأ السحب. رقمه: `{msg.id}`", ephemeral=True)

    @app_commands.command(name="giveaway-end", description="إنهاء سحب الآن، أو إعادة السحب لو منتهي")
    @app_commands.guild_only()
    async def giveaway_end(self, interaction: discord.Interaction, message_id: str):
        d = await db.kv_get(interaction.guild_id, "giveaway", message_id)
        if not d:
            return await reply(interaction, "❌ ما لقيت سحب بهذا الرقم.", ephemeral=True)
        await reply(interaction, "✅ جاري السحب...", ephemeral=True)
        await self.draw(interaction.guild_id, message_id, d)

    async def draw(self, gid: int, mid, d: dict):
        guild = self.bot.get_guild(gid)
        if not guild:
            return
        pool = [u for u in d["entries"] if guild.get_member(u)]
        d["won"] = random.sample(pool, min(d["winners"], len(pool)))
        d["ended"] = True
        await db.kv_set(gid, "giveaway", mid, d)
        ch = guild.get_channel_or_thread(d["channel"])
        if not ch:
            return
        try:
            await ch.get_partial_message(int(mid)).edit(embed=giveaway_embed(d), view=None)
            if d["won"]:
                await ch.send("🎉 مبروك " + " ".join(f"<@{u}>" for u in d["won"]) + f"! فزتوا بـ **{d['prize']}**",
                              allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))
        except discord.HTTPException:
            pass

    @tasks.loop(seconds=15)
    async def loop(self):
        now = time.time()
        try:
            for gid, mid, d in await db.kv_items("giveaway"):
                if not d["ended"] and d["end"] <= now:
                    await self.draw(gid, mid, d)
            for gid, key, d in await db.kv_items("remind"):
                if d["at"] > now:
                    continue
                await db.kv_del(gid, "remind", key)
                ch = self.bot.get_channel(d["channel"]) or self.bot.get_user(d["user"])
                if ch:
                    try:
                        await ch.send(f"⏰ <@{d['user']}> تذكيرك: {d['text']}",
                                      allowed_mentions=discord.AllowedMentions(users=True, everyone=False, roles=False))
                    except discord.HTTPException:
                        pass
        except Exception as e:   # ما نخلي خطأ واحد يوقف المؤقت
            print(f"⚠️ مؤقت القيفاواي/التذكير: {e}")

    @loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Community(bot))
