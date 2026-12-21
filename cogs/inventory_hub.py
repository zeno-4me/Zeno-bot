"""/inventory: تحرير بطاقاتي (الرانك والبروفايل) + البوشنات."""
import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply, edit_reply

try:
    from cogs import potions as pot
except ImportError:
    import potions as pot


def hub_embed(note: str = None) -> discord.Embed:
    e = discord.Embed(title="🎒 حقيبتي", color=discord.Color.blurple(), description=(
        (note + "\n\n" if note else "") +
        "🖼️ **تحرير بطاقاتي** — غيّر شكل بطاقة الرانك والبروفايل\n"
        "🧪 **البوشنات** — فعّل بوشنات الخبرة والكريدت والحظ (تأثيرها على السيرفر كله)"))
    return e


class HubView(discord.ui.View):
    def __init__(self, bot, user_id):
        super().__init__(timeout=300)
        self.bot, self.user_id = bot, user_id

    async def interaction_check(self, interaction):
        if interaction.user.id != self.user_id:
            await reply(interaction, "❌ هذي الحقيبة مو لك. اكتب /inventory.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="تحرير بطاقاتي", emoji="🖼️", style=discord.ButtonStyle.primary)
    async def cards(self, interaction: discord.Interaction, _):
        emb = discord.Embed(title="🖼️ تحرير بطاقاتي", color=discord.Color.blurple(),
                            description="🏅 **تحرير الرانك** — الثيم، الخلفية، اللون، وشعارات إنجازاتك\n"
                                        "🪪 **تحرير البروفايل** — الإطار والخلفية واللقب")
        await edit_reply(interaction, embed=emb, view=CardsView(self.bot, self.user_id))

    @discord.ui.button(label="البوشنات", emoji="🧪", style=discord.ButtonStyle.primary)
    async def potions(self, interaction: discord.Interaction, _):
        cog = self.bot.get_cog("Potions")
        inv = await cog.inventory(interaction.guild_id, interaction.user.id)

        async def back(i):
            await edit_reply(i, embed=hub_embed(), view=HubView(self.bot, self.user_id))

        view = pot.PotionView(cog, interaction.user, inv, back)
        await edit_reply(interaction, embed=pot.panel_embed(interaction.guild, inv, await cog.active(interaction.guild_id)), view=view)


class CardsView(discord.ui.View):
    def __init__(self, bot, user_id):
        super().__init__(timeout=300)
        self.bot, self.user_id = bot, user_id

    async def interaction_check(self, interaction):
        if interaction.user.id != self.user_id:
            await reply(interaction, "❌ هذي الحقيبة مو لك. اكتب /inventory.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="تحرير الرانك", emoji="🏅", style=discord.ButtonStyle.primary)
    async def rank(self, interaction: discord.Interaction, _):
        await self.bot.get_cog("RankEdit").open(interaction)

    @discord.ui.button(label="تحرير البروفايل", emoji="🪪", style=discord.ButtonStyle.primary)
    async def profile(self, interaction: discord.Interaction, _):
        from cogs import decor
        await decor.open_panel(interaction, "inv")

    @discord.ui.button(label="رجوع", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, _):
        await edit_reply(interaction, embed=hub_embed(), view=HubView(self.bot, self.user_id))


class Inventory(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="inventory", description="حقيبتك: تحرير بطاقاتك (الرانك والبروفايل) والبوشنات")
    @app_commands.guild_only()
    async def inventory(self, interaction: discord.Interaction):
        await reply(interaction, embed=hub_embed(), view=HubView(self.bot, interaction.user.id), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Inventory(bot))
