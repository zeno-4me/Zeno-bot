"""تقييم الدعم بعد إغلاق التذكرة + إغلاق التذاكر الخاملة."""
import time

import discord
from discord.ext import commands, tasks

from database import db, reply
try:
    from cogs.panels import build_transcript, send_ticket_log, load_panel
except ImportError:
    from panels import build_transcript, send_ticket_log, load_panel


class RateButton(discord.ui.DynamicItem[discord.ui.Button],
                 template=r"zrate:(?P<gid>\d+):(?P<claimer>\d+):(?P<stars>[1-5]):(?P<name>.{1,40})"):
    def __init__(self, gid: int, claimer: int, stars: int, name: str):
        self.gid, self.claimer, self.stars, self.name = gid, claimer, stars, name
        super().__init__(discord.ui.Button(label=f"{stars} ⭐", custom_id=f"zrate:{gid}:{claimer}:{stars}:{name}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["gid"]), int(match["claimer"]), int(match["stars"]), match["name"])

    async def callback(self, interaction: discord.Interaction):
        if not interaction.response.is_done():
            await interaction.response.defer()
        await interaction.edit_original_response(content=f"شكراً على تقييمك: {'⭐' * self.stars}", view=None)
        guild = interaction.client.get_guild(self.gid)
        if not guild:
            return
        e = discord.Embed(title="⭐ تقييم دعم", color=0xF1C40F,
                          description=f"**التذكرة:** `{self.name}`\n**العضو:** {interaction.user.mention}\n"
                                      f"**الموظف:** {f'<@{self.claimer}>' if self.claimer else '—'}\n**التقييم:** {'⭐' * self.stars}")
        await send_ticket_log(guild, {}, await db.get_guild_settings(self.gid), e, None)


class TicketsPlus(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.open = None   # {channel_id: guild_id} بالذاكرة عشان ما نستعلم كل شوي
        self.idle_loop.start()

    async def cog_load(self):
        self.bot.add_dynamic_items(RateButton)

    def cog_unload(self):
        self.idle_loop.cancel()

    async def tickets(self):
        if self.open is None:
            self.open = {r["channel_id"]: r["guild_id"] for r in await db.open_tickets()}
        return self.open

    @commands.Cog.listener()
    async def on_zeno_ticket_open(self, channel):
        (await self.tickets())[channel.id] = channel.guild.id

    @commands.Cog.listener()
    async def on_zeno_ticket_closed(self, guild, ticket, name, panel_cfg, st):
        if self.open:
            for cid in [c for c in self.open if not guild.get_channel(c)]:
                self.open.pop(cid, None)
        cfg = await db.kv_get(guild.id, "community", default={})
        member = guild.get_member(ticket.get("owner_id") or 0)
        if not cfg.get("rating") or not member:
            return
        view = discord.ui.View(timeout=None)
        for n in range(1, 6):
            view.add_item(RateButton(guild.id, ticket.get("claimed_by") or 0, n, name[:40]))
        try:
            await member.send(f"كيف كان الدعم في تذكرتك بسيرفر **{guild.name}**؟", view=view)
        except discord.HTTPException:
            pass

    @tasks.loop(minutes=30)
    async def idle_loop(self):
        try:
            for cid, gid in list((await self.tickets()).items()):
                cfg = await db.kv_get(gid, "community", default={})
                hours = cfg.get("autoclose_hours", 0)
                channel = self.bot.get_channel(cid)
                if not hours or not channel:
                    continue
                last = discord.utils.snowflake_time(channel.last_message_id or channel.id)
                if (discord.utils.utcnow() - last).total_seconds() < hours * 3600:
                    continue
                await self.close(channel, cid)
        except Exception as e:
            print(f"⚠️ إغلاق التذاكر الخاملة: {e}")

    async def close(self, channel, cid):
        guild = channel.guild
        ticket = await db.get_ticket(cid)
        if not ticket or ticket["status"] != "open":
            self.open.pop(cid, None)
            return
        panel = await load_panel(ticket["panel_id"], guild.id)
        cfg = panel["config"] if panel else {}
        st = await db.get_guild_settings(guild.id)
        name = channel.name
        try:
            transcript = await build_transcript(channel)
            e = discord.Embed(title="🔒 تذكرة أغلقت تلقائياً (خمول)", description=f"`{name}` — <@{ticket['owner_id']}>")
            await send_ticket_log(guild, cfg, st, e, discord.File(transcript, filename=f"{name}.txt"))
            await channel.delete(reason="إغلاق تلقائي: خمول")
        except discord.HTTPException as err:
            print(f"⚠️ تعذر الإغلاق التلقائي: {err}")
            return
        await db.close_ticket(cid)
        self.open.pop(cid, None)
        self.bot.dispatch("zeno_ticket_closed", guild, dict(ticket), name, cfg, st)

    @idle_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(TicketsPlus(bot))
