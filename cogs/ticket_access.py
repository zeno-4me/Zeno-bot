"""بعد استلام التذكرة: الكتابة لصاحبها والمستلم والأونر والأعضاء المضافين فقط."""
import discord
from discord import app_commands
from discord.ext import commands

import delete_ctx
from database import db, reply


async def added(gid: int, cid: int) -> list:
    return await db.kv_get(gid, "ticketmembers", cid, default=[])


async def lock_to_claimer(channel: discord.TextChannel, ticket: dict, claimer: discord.Member):
    """يقفل الكتابة على الرتب/الأعضاء الآخرين مع إبقاء المشاهدة."""
    keep = {ticket["owner_id"], claimer.id, channel.guild.owner_id, channel.guild.me.id,
            *await added(channel.guild.id, channel.id)}
    ows = channel.overwrites
    for target, ow in ows.items():
        if target != channel.guild.default_role and target.id not in keep:
            ow.send_messages = False
    allow = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                        attach_files=True, embed_links=True)
    ows[claimer] = allow
    await channel.edit(overwrites=ows, reason=f"استلام التذكرة: {claimer}")


async def change_member(interaction: discord.Interaction, member: discord.Member, add: bool):
    ticket = await db.get_ticket(interaction.channel_id)
    if not ticket or ticket["status"] != "open":
        return await reply(interaction, "❌ هذه ليست تذكرة مفتوحة.", ephemeral=True)
    if interaction.user.id not in (ticket.get("claimed_by"), interaction.guild.owner_id):
        return await reply(interaction, "❌ فقط مستلم التذكرة أو الأونر.", ephemeral=True)
    if member.id in (ticket["owner_id"], ticket.get("claimed_by"), interaction.guild.owner_id, interaction.guild.me.id):
        return await reply(interaction, "❌ هذا العضو أساسي في التذكرة.", ephemeral=True)
    ids = [i for i in await added(interaction.guild_id, interaction.channel_id) if i != member.id]
    try:
        if add:
            await interaction.channel.set_permissions(member, view_channel=True, send_messages=True,
                                                      read_message_history=True, attach_files=True)
            ids.append(member.id)
        else:
            await interaction.channel.set_permissions(member, overwrite=None)
    except discord.HTTPException:
        return await reply(interaction, "❌ ما قدرت أعدّل الصلاحيات (البوت يحتاج Manage Channels/Roles).", ephemeral=True)
    await db.kv_set(interaction.guild_id, "ticketmembers", interaction.channel_id, ids)
    await reply(interaction, f"{'➕ أضيف' if add else '➖ أزيل'} {member.mention}.", ephemeral=True)


class MemberPicker(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="➕ إضافة عضو", row=0)
    async def add(self, interaction, select):
        await self._do(interaction, select.values[0], True)

    @discord.ui.select(cls=discord.ui.UserSelect, placeholder="➖ إزالة عضو", row=1)
    async def remove(self, interaction, select):
        await self._do(interaction, select.values[0], False)

    async def _do(self, interaction, user, add):
        await interaction.response.defer(ephemeral=True)
        if not isinstance(user, discord.Member):
            return await reply(interaction, "❌ العضو مو في السيرفر.", ephemeral=True)
        await change_member(interaction, user, add)


class TicketAddButton(discord.ui.DynamicItem[discord.ui.Button], template=r"panel:tk:add"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Add Member", emoji="➕", custom_id="panel:tk:add",
                                           style=discord.ButtonStyle.secondary))

    @classmethod
    async def from_custom_id(cls, interaction, item, match, /):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        ticket = await db.get_ticket(interaction.channel_id)
        if not ticket or interaction.user.id not in (ticket.get("claimed_by"), interaction.guild.owner_id):
            return await reply(interaction, "❌ فقط مستلم التذكرة أو الأونر.", ephemeral=True)
        await reply(interaction, "اختر العضو:", view=MemberPicker(), ephemeral=True)


class TicketAccess(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(TicketAddButton)

    @app_commands.command(name="ticket-add", description="إضافة عضو للتذكرة (للمستلم والأونر)")
    @app_commands.guild_only()
    async def ticket_add(self, interaction: discord.Interaction, member: discord.Member):
        await change_member(interaction, member, True)

    @app_commands.command(name="ticket-remove", description="إزالة عضو مضاف من التذكرة")
    @app_commands.guild_only()
    async def ticket_remove(self, interaction: discord.Interaction, member: discord.Member):
        await change_member(interaction, member, False)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        # الأدمن يتجاوز صلاحيات الروم في Discord، فنحذف رسالته بدل المنع
        if not message.guild or message.author.bot or not isinstance(message.author, discord.Member):
            return
        perms = message.author.guild_permissions
        if not (perms.administrator or perms.manage_channels or perms.manage_messages):
            return
        plus = self.bot.get_cog("TicketsPlus")
        if not plus or message.channel.id not in await plus.tickets():
            return
        ticket = await db.get_ticket(message.channel.id)
        if not ticket or not ticket.get("claimed_by"):
            return
        allowed = {ticket["owner_id"], ticket["claimed_by"], message.guild.owner_id,
                   *await added(message.guild.id, message.channel.id)}
        if message.author.id in allowed:
            return
        delete_ctx.mark(message.id, "تذكرة مستلمة: الكتابة للمستلم فقط")
        try:
            await message.delete()
            await message.channel.send(f"🔒 {message.author.mention} التذكرة مستلمة، ما تقدر تكتب فيها.", delete_after=6)
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(TicketAccess(bot))
