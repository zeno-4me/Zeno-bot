"""
🔴🟡 اربعة في صف (Connect 4):   Z.c4  /  Z.اربعة  /  Z.c4 @عضو
  • ضد لاعب، أو ضد البوت بثلاث مستويات: مبتدئ / عادي / مستحيل.
  • المستحيل: البوت يبدأ أول ويفكر بعمق كبير (حد 4 ثواني للنقلة).
القواعد العامة (قفل الألعاب، وضع الفعاليات ×3، نقاط اللعب) من game_core.
"""
import asyncio
from typing import Optional

import discord
from discord.ext import commands

from database import db
try:
    from cogs import game_core as gc
    from cogs import c4_engine as eng
except ImportError:
    import game_core as gc
    import c4_engine as eng

KEY, TITLE = "c4", "اربعة في صف"
C4_PVP = dict(fee=60, win=110)
C4_LEVELS = {
    "easy":       dict(name="مبتدئ",  emoji="🟢", fee=50,  win=100),
    "normal":     dict(name="عادي",   emoji="🟡", fee=75,  win=250),
    "impossible": dict(name="مستحيل", emoji="💀", fee=100, win=1000),
}
ALIASES = {"c4", "connect4", "اربعة", "أربعة", "اربعه", "اربعة_في_صف"}
RED, YEL, EMP, HIT = "🔴", "🟡", "⚪", "🟩"
NUMS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣"]


def _gc_catalog():
    lv = "\n".join(f"{c['emoji']} {c['name']}: دخول {gc.money(c['fee'])} ← فوز {gc.money(c['win'])}" for c in C4_LEVELS.values())

    def solo(event, mult):
        if event:
            lv_ev = " • ".join(f"{c['emoji']} {c['name']} ← {gc.money(c['win'] * mult)}" for c in C4_LEVELS.values())
            return f"3 مستويات (دخول مجاني 🎉): {lv_ev}\n`Z.c4` ثم اختر المستوى"
        return f"3 مستويات (لو خسرت تخسر الدخول):\n{lv}\n`Z.c4` ثم اختر المستوى"
    desc = "حط قطعتك بعمود وحاول تكوّن 4 قطع متتالية (أفقي أو عمودي أو قطري) قبل خصمك."
    gc.catalog("c4bot", "solo", "🔴", "اربعة في صف ضد البوت", solo, cmd=("c4", "اربعة"), desc=desc)
    gc.catalog("c4pvp", "group", "🔴", "اربعة في صف ضد لاعب",
               gc.info(C4_PVP["fee"], C4_PVP["win"], "Z.c4 أو Z.c4 @عضو"), cmd=("c4", "اربعة"), desc=desc)


_gc_catalog()


def _spend(guild_id: int, uid: int, fee: int):
    async def run():
        return fee <= 0 or await db.spend_credits(guild_id, uid, fee)
    return run()


class C4Button(discord.ui.Button):
    def __init__(self, col: int):
        super().__init__(label=str(col + 1), style=discord.ButtonStyle.secondary, row=0 if col < 4 else 1)
        self.col = col

    async def callback(self, interaction: discord.Interaction):
        await self.view.play(interaction, self.col)


class C4View(discord.ui.View):
    """seats[0] = اللي يبدأ (🔴)، seats[1] = الثاني (🟡). None = البوت."""

    def __init__(self, seats, session: gc.Session, level: Optional[str] = None):
        super().__init__(timeout=180)       # يتجدد مع كل نقلة
        self.seats, self.session, self.level = list(seats), session, level
        session.views.append(self)
        self.board = eng.Board()
        self.tt = {}
        self.message: Optional[discord.Message] = None
        self.busy = False
        self.over = False
        for c in range(eng.W):
            self.add_item(C4Button(c))
        self._sync_buttons()

    # ───── مساعدات ─────
    @property
    def vs_bot(self) -> bool:
        return None in self.seats

    def mover(self):
        return self.seats[self.board.moves % 2]

    def mark(self, idx: int) -> str:
        return RED if idx == 0 else YEL

    def render(self, hit: set = frozenset()) -> str:
        rows = [" ".join(NUMS)]
        for r in range(eng.H):
            line = []
            for c in range(eng.W):
                v = self.board.cell(r, c)
                line.append(HIT if (r, c) in hit else (EMP if v == 0 else RED if v == 1 else YEL))
            rows.append(" ".join(line))
        return "\n".join(rows)

    def who(self, idx: int) -> str:
        m = self.seats[idx]
        if m is None:
            lv = C4_LEVELS[self.level]
            return f"🤖 البوت ({lv['name']} {lv['emoji']})"
        return m.mention

    def header(self, extra: str = "") -> str:
        return f"{RED} {self.who(0)}  🆚  {self.who(1)} {YEL}\n{self.render()}\n{extra}"

    def turn_text(self) -> str:
        i = self.board.moves % 2
        return f"دور {self.who(i)} {self.mark(i)}"

    def _sync_buttons(self, disable_all: bool = False):
        for b in self.children:
            b.disabled = disable_all or not self.board.can_play(b.col)

    # ───── النهاية ─────
    async def _settle(self, winner_idx: Optional[int]) -> str:
        s = self.session
        self.over = True
        self.stop()
        lines = []
        if self.vs_bot:
            cfg = C4_LEVELS[self.level]
            human_idx = 0 if self.seats[0] is not None else 1
            human = self.seats[human_idx]
            if winner_idx == human_idx:
                amt = await gc.pay(s, human.id, cfg["win"])
                lines.append(f"🏆 فزت على البوت! 💰 +{gc.money(amt)}")
            elif winner_idx is not None:
                lines.append("💀 البوت فاز عليك." + (" (مستحيل فعلاً 😉)" if self.level == "impossible" else ""))
            else:
                await gc.refund_entries(s)
                lines.append("🤝 تعادل! رجعت لك رسوم الدخول." if not s.event else "🤝 تعادل!")
            s.settled = True
            pts = await gc.award_points(s, human.id, winner_idx == human_idx)
            lines.append(f"⭐ نقاط اللعب: +{pts}")
        else:
            if winner_idx is not None:
                w = self.seats[winner_idx]
                amt = await gc.pay(s, w.id, C4_PVP["win"])
                lines.append(f"🏆 الفائز: {w.mention} {self.mark(winner_idx)} • 💰 +{gc.money(amt)}")
            else:
                await gc.refund_entries(s)
                lines.append("🤝 تعادل!" + ("" if s.event else " رجعت الرسوم للاثنين."))
            s.settled = True
            for i, m in enumerate(self.seats):
                await gc.award_points(s, m.id, winner_idx == i)
            lines.append(f"⭐ نقاط اللعب: +{gc.POINTS_PLAY} لكل لاعب • +{gc.POINTS_WIN} إضافية للفائز")
        gc.release(s)
        return "\n".join(lines)

    async def _end_if_over(self, won: bool, last_idx: int):
        """يرجع نص النتيجة لو انتهت اللعبة، وإلا None."""
        if won:
            hit = self.board.winning_line_cells()
            self._sync_buttons(True)
            return await self._settle(last_idx), hit
        if self.board.full():
            self._sync_buttons(True)
            return await self._settle(None), set()
        return None, set()

    # ───── النقلة ─────
    async def play(self, interaction: discord.Interaction, col: int):
        if self.over:
            return await interaction.response.send_message("❌ اللعبة انتهت.", ephemeral=True)
        if interaction.user.id not in [m.id for m in self.seats if m is not None]:
            return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
        cur = self.mover()
        if cur is None or interaction.user.id != cur.id:
            return await interaction.response.send_message("⏳ مو دورك.", ephemeral=True)
        if self.busy or not self.board.can_play(col):
            return await interaction.response.send_message("❌ هذا العمود ممتلئ.", ephemeral=True)

        idx = self.board.moves % 2
        won = self.board.play(col)
        text, hit = await self._end_if_over(won, idx)
        if text is not None:
            return await interaction.response.edit_message(
                content=self._header_hit(text, hit) if hit else self.header(text), view=self)

        if not self.vs_bot:
            self._sync_buttons()
            return await interaction.response.edit_message(content=self.header(self.turn_text()), view=self)

        # دور البوت
        self.busy = True
        self._sync_buttons(True)
        await interaction.response.edit_message(content=self.header("🤔 البوت يفكر…"), view=self)
        try:
            await self._bot_turn()
        finally:
            self.busy = False
        await interaction.edit_original_response(content=self._pending_text, view=self)

    async def _bot_turn(self):
        bot_idx = self.board.moves % 2
        col = await asyncio.to_thread(eng.choose_move, self.board, self.level, self.tt)
        won = self.board.play(col)
        text, hit = await self._end_if_over(won, bot_idx)
        if text is not None:
            self._pending_text = self.header(text) if not hit else self._header_hit(text, hit)
            return
        self._sync_buttons()
        self._pending_text = self.header(f"🤖 لعب العمود **{col + 1}**\n{self.turn_text()}")

    def _header_hit(self, text, hit):
        return f"{RED} {self.who(0)}  🆚  {self.who(1)} {YEL}\n{self.render(hit)}\n{text}"

    async def first_bot_move(self):
        """للمستحيل: البوت يبدأ أول."""
        await self._bot_turn()

    async def on_timeout(self):
        if self.over:
            return
        self.over = True
        self._sync_buttons(True)
        await gc.refund_entries(self.session)
        gc.release(self.session)
        if self.message:
            try:
                await self.message.edit(content=self.header("⌛ انتهى الوقت، اللعبة ملغية (ورجعت الرسوم)."), view=self)
            except discord.HTTPException:
                pass


class C4ChallengeView(discord.ui.View):
    def __init__(self, author: discord.Member, session: gc.Session, target: discord.Member = None):
        super().__init__(timeout=60)
        self.author, self.target, self.session = author, target, session
        session.views.append(self)
        self.message: Optional[discord.Message] = None

    @discord.ui.button(label="انضم / قبول", style=discord.ButtonStyle.success, emoji="🎮")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        u, s = interaction.user, self.session
        if u.id == self.author.id:
            return await interaction.response.send_message("❌ ما تقدر تلعب ضد نفسك.", ephemeral=True)
        if u.bot or (self.target and u.id != self.target.id):
            return await interaction.response.send_message("❌ هذا التحدي مو لك.", ephemeral=True)
        err = gc.join_check(s, u.id)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        fee = gc.entry_of(s, C4_PVP["fee"])
        if fee:
            if not await _spend(s.guild_id, u.id, fee):
                return await interaction.response.send_message(f"❌ رصيدك ما يكفي. الدخول: **{gc.money(fee)}**", ephemeral=True)
            if not await _spend(s.guild_id, self.author.id, fee):
                await db.update_credits(s.guild_id, u.id, fee)
                self.stop()
                gc.release(s)
                return await interaction.response.edit_message(
                    content=f"❌ رصيد {self.author.mention} ما يكفي للدخول، انلغت اللعبة.", view=None)
            s.entry_paid = {u.id: fee, self.author.id: fee}
        gc.add_player(s, u)
        self.stop()
        game = C4View([self.author, u], s)
        await interaction.response.edit_message(content=game.header(game.turn_text()), view=game)
        game.message = interaction.message

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            return await interaction.response.send_message("❌ بس اللي بدأ اللعبة يلغيها.", ephemeral=True)
        self.stop()
        gc.release(self.session)
        await interaction.response.edit_message(content="❌ تم إلغاء اللعبة.", view=None)

    async def on_timeout(self):
        gc.release(self.session)
        if self.message:
            try:
                await self.message.edit(content="⌛ ما أحد انضم، تم إلغاء اللعبة.", view=None)
            except discord.HTTPException:
                pass


class C4ModeView(discord.ui.View):
    def __init__(self, author: discord.Member, session: gc.Session):
        super().__init__(timeout=60)
        self.author, self.session = author, session
        session.views.append(self)
        self.message: Optional[discord.Message] = None
        ev = session.event
        pvp = discord.ui.Button(label="ضد لاعب" + ("" if ev else f" • ${C4_PVP['fee']}"), emoji="👥",
                                style=discord.ButtonStyle.primary, row=0)
        pvp.callback = self._pvp
        self.add_item(pvp)
        for key, cfg in C4_LEVELS.items():
            b = discord.ui.Button(label=cfg["name"] + ("" if ev else f" • ${cfg['fee']}"), emoji=cfg["emoji"],
                                  style=discord.ButtonStyle.danger if key == "impossible" else discord.ButtonStyle.secondary,
                                  row=1)
            b.callback = self._level_cb(key)
            self.add_item(b)

    async def _only_author(self, interaction) -> bool:
        if interaction.user.id != self.author.id:
            await interaction.response.send_message("❌ بس اللي بدأ اللعبة يختار.", ephemeral=True)
            return False
        return True

    async def _pvp(self, interaction: discord.Interaction):
        if not await self._only_author(interaction):
            return
        self.stop()
        view = C4ChallengeView(self.author, self.session)
        await interaction.response.edit_message(
            content=f"{RED} {self.author.mention} بدأ لعبة **اربعة في صف**، من يبي ينضم؟ 👇", view=view)
        view.message = interaction.message

    def _level_cb(self, key: str):
        async def cb(interaction: discord.Interaction):
            if not await self._only_author(interaction):
                return
            s, cfg = self.session, C4_LEVELS[key]
            fee = gc.entry_of(s, cfg["fee"])
            if not await _spend(s.guild_id, self.author.id, fee):
                return await interaction.response.send_message(f"❌ رصيدك ما يكفي. الدخول: **{gc.money(fee)}**", ephemeral=True)
            s.entry_paid = {self.author.id: fee}
            self.stop()
            if key == "impossible":                 # البوت يبدأ أول (🔴)
                game = C4View([None, self.author], s, key)
                await interaction.response.edit_message(content=game.header("🤔 البوت يفكر…"), view=game)
                game.message = interaction.message
                game.busy = True
                try:
                    await game.first_bot_move()
                finally:
                    game.busy = False
                await interaction.edit_original_response(content=game._pending_text, view=game)
            else:
                game = C4View([self.author, None], s, key)
                await interaction.response.edit_message(content=game.header(game.turn_text()), view=game)
                game.message = interaction.message
        return cb

    async def on_timeout(self):
        gc.release(self.session)
        if self.message:
            try:
                await self.message.edit(content="⌛ ما اخترت نمط اللعب، تم الإلغاء.", view=None)
            except discord.HTTPException:
                pass


class ConnectFour(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if content[:2].lower() != "z.":
            return
        parts = content[2:].split()
        if not parts or parts[0].lower() not in ALIASES:
            return
        session, err = await gc.open_session(message.author, message.channel.id, KEY, TITLE)
        if err:
            return await message.reply(err, mention_author=False, delete_after=10)
        target = next((m for m in message.mentions if not m.bot and m.id != message.author.id), None)
        try:
            if target:
                view = C4ChallengeView(message.author, session, target)
                text = f"{RED} {message.author.mention} يتحدى {target.mention} في **اربعة في صف**!\nاضغط للقبول 👇"
            else:
                view = C4ModeView(message.author, session)
                text = f"{RED} {message.author.mention} اختر نمط **اربعة في صف**:"
            view.message = await message.channel.send(text, view=view)
        except Exception:
            gc.release(session)
            raise


async def setup(bot):
    await bot.add_cog(ConnectFour(bot))
