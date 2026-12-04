"""
الألعاب (أوامر بالبريفكس Z.):
    Z.Game        ← قائمة الألعاب الموجودة
    Z.xo          ← لعبة XO (مفتوحة: أي أحد ينضم)
    Z.xo @عضو     ← تحدي عضو محدد

لإضافة لعبة جديدة لاحقاً: أضفها في GAMES وأضف دالتها في GAME_STARTERS.
"""
import discord
from discord.ext import commands

# اسم الأمر -> (العنوان, الوصف, طريقة الاستخدام)
GAMES = {
    "xo": ("❌⭕ XO", "لعبة اكس او الكلاسيكية بين لاعبين.", "Z.xo  أو  Z.xo @عضو"),
}
LIST_ALIASES = {"game", "games", "العاب", "ألعاب"}

LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
X, O = "❌", "⭕"


# ═══════════════════════════ XO ═══════════════════════════
class XOButton(discord.ui.Button):
    def __init__(self, idx: int):
        super().__init__(label="\u200b", style=discord.ButtonStyle.secondary, row=idx // 3)
        self.idx = idx

    async def callback(self, interaction: discord.Interaction):
        await self.view.play(interaction, self.idx)


class XOView(discord.ui.View):
    def __init__(self, px: discord.Member, po: discord.Member):
        super().__init__(timeout=120)   # يتجدد مع كل نقلة
        self.px, self.po = px, po
        self.turn = px
        self.board = [None] * 9
        self.message: discord.Message = None
        for i in range(9):
            self.add_item(XOButton(i))

    def header(self, extra: str = "") -> str:
        return f"{X} {self.px.mention}  🆚  {self.po.mention} {O}\n{extra}"

    def turn_text(self) -> str:
        mark = X if self.turn.id == self.px.id else O
        return f"دور {self.turn.mention} {mark}"

    def winner_line(self):
        for a, b, c in LINES:
            if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                return (a, b, c)
        return None

    def _disable_all(self):
        for item in self.children:
            item.disabled = True

    async def play(self, interaction: discord.Interaction, idx: int):
        if interaction.user.id not in (self.px.id, self.po.id):
            return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
        if interaction.user.id != self.turn.id:
            return await interaction.response.send_message("⏳ مو دورك.", ephemeral=True)
        if self.board[idx]:
            return await interaction.response.send_message("❌ الخانة مستخدمة.", ephemeral=True)

        mark = X if self.turn.id == self.px.id else O
        self.board[idx] = mark
        btn = self.children[idx]
        btn.label = mark
        btn.style = discord.ButtonStyle.danger if mark == X else discord.ButtonStyle.primary
        btn.disabled = True

        line = self.winner_line()
        if line:
            for i in line:
                self.children[i].style = discord.ButtonStyle.success
            self._disable_all()
            self.stop()
            return await interaction.response.edit_message(
                content=self.header(f"🏆 الفائز: {self.turn.mention} {mark}"), view=self)
        if all(self.board):
            self._disable_all()
            self.stop()
            return await interaction.response.edit_message(content=self.header("🤝 تعادل!"), view=self)

        self.turn = self.po if self.turn.id == self.px.id else self.px
        await interaction.response.edit_message(content=self.header(self.turn_text()), view=self)

    async def on_timeout(self):
        self._disable_all()
        if self.message:
            try:
                await self.message.edit(content=self.header("⌛ انتهى الوقت، اللعبة ملغية."), view=self)
            except discord.HTTPException:
                pass


class XOChallengeView(discord.ui.View):
    def __init__(self, author: discord.Member, target: discord.Member = None):
        super().__init__(timeout=60)
        self.author, self.target = author, target
        self.message: discord.Message = None

    @discord.ui.button(label="انضم / قبول", style=discord.ButtonStyle.success, emoji="🎮")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        u = interaction.user
        if u.id == self.author.id:
            return await interaction.response.send_message("❌ ما تقدر تلعب ضد نفسك.", ephemeral=True)
        if u.bot or (self.target and u.id != self.target.id):
            return await interaction.response.send_message("❌ هذا التحدي مو لك.", ephemeral=True)
        self.stop()
        game = XOView(self.author, u)
        await interaction.response.edit_message(content=game.header(game.turn_text()), view=game)
        game.message = interaction.message

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            return await interaction.response.send_message("❌ بس اللي بدأ اللعبة يلغيها.", ephemeral=True)
        self.stop()
        await interaction.response.edit_message(content="❌ تم إلغاء اللعبة.", view=None)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(content="⌛ ما أحد انضم، تم إلغاء اللعبة.", view=None)
            except discord.HTTPException:
                pass


# ═══════════════════════════ الكوج ═══════════════════════════
class Games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def start_xo(self, message: discord.Message):
        target = next((m for m in message.mentions if not m.bot and m.id != message.author.id), None)
        view = XOChallengeView(message.author, target)
        if target:
            text = f"{X} {message.author.mention} يتحدى {target.mention} في **XO**!\nاضغط للقبول 👇"
        else:
            text = f"{X} {message.author.mention} بدأ لعبة **XO**، من يبي ينضم؟ 👇"
        view.message = await message.channel.send(text, view=view)

    async def send_list(self, message: discord.Message):
        emb = discord.Embed(title="🎮 قائمة الألعاب", color=discord.Color.blurple(),
                            description="اكتب أمر اللعبة لبدء اللعب:")
        for title, desc, usage in GAMES.values():
            emb.add_field(name=title, value=f"{desc}\n`{usage}`", inline=False)
        emb.set_footer(text="ألعاب جديدة قريباً ✨")
        await message.channel.send(embed=emb)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if not content[:2].lower() == "z.":
            return
        parts = content[2:].split()
        if not parts:
            return
        name = parts[0].lower()
        if name in LIST_ALIASES:
            await self.send_list(message)
        elif name == "xo":
            await self.start_xo(message)


async def setup(bot):
    await bot.add_cog(Games(bot))
