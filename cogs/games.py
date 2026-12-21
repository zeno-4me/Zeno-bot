"""
الألعاب (أوامر بالبريفكس Z.):
    Z.Game            ← قائمة مختصرة (اسم + أمر عربي/إنجليزي) + زر 📖 للشرح
    Z.xo [@عضو]       ← XO: ضد لاعب، أو ضد البوت (مبتدئ / عادي / مستحيل)
    Z.rps             ← ✂️ حجر ورقة مقص (فردي)
    Z.guess           ← 🔢 تخمين الرقم (فردي)
    Z.quiz            ← ❓ أسئلة سريعة (فردي)
    Z.fast            ← ⚡ من الأسرع؟ (ضغط الزر)
    Z.math            ← 🧮 تحدي الحساب
    Z.words           ← ⌨️ حرب الكلمات (أسرع كاتب)
    (اربعة في صف، صح أو خطأ، كلمة بآخر حرف، المزاد، الكراسي، الروليت، من برا السالفة؟، مافيا: في ملفات game_c4 / game_party / game_thread)
    Z.points [@عضو]   ← نقاط اللعب
    Z.event on/off    ← وضع الفعاليات (للإدارة): دخول مجاني + جوائز ×3

القواعد العامة (في game_core): لعبة وحدة من كل نوع بالروم، واللاعب ما يكون بأكثر من لعبة بنفس الوقت.
لإضافة لعبة جديدة: أضف SPEC في SPECS + دالة تشغيل (session, channel) + اسمها في RUNNERS.
"""
import asyncio
import random
import time
from typing import Dict, Optional

import discord
from discord.ext import commands

from database import db
try:
    from cogs import game_core as gc
except ImportError:  # لو الكوجز في نفس مجلد المشروع
    import game_core as gc

EVENT_ON_WORDS = {"تشغيل", "شغل", "شغّل", "تشغيل الفعالية", "ابدأ الفعالية", "بدء الفعالية"}
EVENT_OFF_WORDS = {"ايقاف", "إيقاف", "ايقاف الفعالية", "إيقاف الفعالية", "انهاء الفعالية", "إنهاء الفعالية"}
LIST_ALIASES = {"game", "games", "العاب", "ألعاب", "الالعاب", "الألعاب"}

# ═══════════════════════════ مواصفات الألعاب ═══════════════════════════
FAST_ROUNDS, FAST_PRIZE = 3, 60          # من الأسرع؟: 3 جولات، الأسرع بكل جولة +60
MATH_ROUNDS, MATH_PRIZE = 5, 60          # تحدي الحساب: 5 مسائل، الأسرع بإجابة صح +60
WORDS_MAX_ROUNDS, WORDS_TO_WIN, WORDS_PRIZE = 5, 3, 250   # حرب الكلمات: أول واحد يفوز بـ3 جولات

SPECS = {
    "fast": dict(
        key="fast", ar="الاسرع", multi=True, title="من الأسرع؟", emoji="⚡", fee=30, min=2, max=10, max_event=30,
        aliases={"fast", "الاسرع", "الأسرع", "اسرع", "أسرع"},
        desc=f"{FAST_ROUNDS} جولات. يظهر زر أخضر بعد وقت عشوائي، والأسرع يضغطه يربح الجولة.\n⚠️ لا تضغط قبل ما يظهر!",
        prize=lambda m: f"{gc.money(FAST_PRIZE * m)} لكل جولة"),
    "math": dict(
        key="math", ar="الحساب", multi=True, title="تحدي الحساب", emoji="🧮", fee=40, min=2, max=10, max_event=30,
        aliases={"math", "حساب", "الحساب", "رياضيات"},
        desc=f"{MATH_ROUNDS} مسائل بالتدريج من السهل للصعب. اكتب الجواب بالشات، والأسرع بإجابة صح يربح الجولة.",
        prize=lambda m: f"{gc.money(MATH_PRIZE * m)} لكل جولة"),
    "words": dict(
        key="words", ar="الكلمات", multi=True, title="حرب الكلمات", emoji="⌨️", fee=50, min=2, max=8, max_event=30,
        aliases={"words", "كلمات", "الكلمات", "حرب", "اسرع_كاتب"},
        desc=f"يظهر نص والأسرع يكتبه **مثل ما هو** يربح الجولة. أول واحد يفوز بـ{WORDS_TO_WIN} جولات (حتى {WORDS_MAX_ROUNDS} جولات) يربح الجائزة.",
        prize=lambda m: f"{gc.money(WORDS_PRIZE * m)} للفائز"),
}
ALIAS_TO_KEY = {a: k for k, sp in SPECS.items() for a in sp["aliases"]}

LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
X, O = "❌", "⭕"
XO_TITLE = "XO"
XO_AR = "اكس_او"
XO_DESC = "ثلاث علامات بصف (أفقي أو عمودي أو قطري) تفوز."

# XO: ضد لاعب + ضد البوت بثلاث مستويات (الأرقام = المبلغ الإجمالي اللي يوصل للفائز، وبالفعاليات الدخول مجاني والجائزة ×3)
XO_PVP = dict(fee=50, win=90)
XO_LEVELS = {
    "easy":       dict(name="مبتدئ",  emoji="🟢", fee=50,  win=100),
    "normal":     dict(name="عادي",   emoji="🟡", fee=75,  win=250),
    "impossible": dict(name="مستحيل", emoji="💀", fee=100, win=1000),
}


# ───────────── ذكاء XO ─────────────
def xo_winner(board):
    for a, b, c in LINES:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a]
    return None


def _minimax(board, turn, bot, human, depth):
    w = xo_winner(board)
    if w == bot:
        return 10 - depth
    if w == human:
        return depth - 10
    if all(board):
        return 0
    scores = []
    for i in range(9):
        if not board[i]:
            board[i] = turn
            scores.append(_minimax(board, human if turn == bot else bot, bot, human, depth + 1))
            board[i] = None
    return max(scores) if turn == bot else min(scores)


def xo_best_moves(board, bot, human):
    """كل الحركات اللي قيمتها مثالية (minimax كامل: ما يخسر أبداً)."""
    best, moves = -99, []
    for i in range(9):
        if not board[i]:
            board[i] = bot
            v = _minimax(board, human, bot, human, 1)
            board[i] = None
            if v > best:
                best, moves = v, [i]
            elif v == best:
                moves.append(i)
    return moves


def _find_line_move(board, mark):
    for a, b, c in LINES:
        cells = [board[a], board[b], board[c]]
        if cells.count(mark) == 2 and cells.count(None) == 1:
            return (a, b, c)[cells.index(None)]
    return None


def xo_ai_move(board, level: str, bot=O, human=X) -> int:
    empties = [i for i in range(9) if not board[i]]
    if level == "easy":
        return random.choice(empties)
    if level == "normal":
        mv = _find_line_move(board, bot)
        if mv is None:
            mv = _find_line_move(board, human)
        return mv if mv is not None else random.choice(empties)
    return random.choice(xo_best_moves(board, bot, human))      # impossible


# ───────────── واجهة XO ─────────────
class XOButton(discord.ui.Button):
    def __init__(self, idx: int):
        super().__init__(label="\u200b", style=discord.ButtonStyle.secondary, row=idx // 3)
        self.idx = idx

    async def callback(self, interaction: discord.Interaction):
        await self.view.play(interaction, self.idx)


class XOView(discord.ui.View):
    """لعبة XO: po=None يعني ضد البوت (level = easy/normal/impossible)."""
    def __init__(self, px: discord.Member, po: Optional[discord.Member], session: gc.Session, level: Optional[str] = None):
        super().__init__(timeout=120)   # يتجدد مع كل نقلة
        self.px, self.po, self.session, self.level = px, po, session, level
        session.views.append(self)
        self.turn = px
        self.board = [None] * 9
        self.message: discord.Message = None
        for i in range(9):
            self.add_item(XOButton(i))

    @property
    def vs_bot(self) -> bool:
        return self.po is None

    def header(self, extra: str = "") -> str:
        right = f"🤖 **{XO_LEVELS[self.level]['name']}** {XO_LEVELS[self.level]['emoji']}" if self.vs_bot else self.po.mention
        return f"{X} {self.px.mention}  🆚  {right} {O}\n{extra}"

    def turn_text(self) -> str:
        mark = X if self.turn.id == self.px.id else O
        return f"دور {self.turn.mention} {mark}"

    def _disable_all(self):
        for item in self.children:
            item.disabled = True

    def _mark_btn(self, idx: int, mark: str):
        self.board[idx] = mark
        btn = self.children[idx]
        btn.label = mark
        btn.style = discord.ButtonStyle.danger if mark == X else discord.ButtonStyle.primary
        btn.disabled = True

    async def _settle(self, winner: Optional[str]) -> str:
        """winner: X / O / None(تعادل). يصرف الجوائز ونقاط اللعب ويفك القفل. يرجع نص النتيجة."""
        s = self.session
        self.stop()
        lines = []
        if self.vs_bot:
            cfg = XO_LEVELS[self.level]
            if winner == X:
                amt = await gc.pay(s, self.px.id, cfg["win"])
                lines.append(f"🏆 فزت على البوت! 💰 +{gc.money(amt)}")
            elif winner == O:
                lines.append("💀 البوت فاز عليك." + (" (مستحيل فعلاً 😉)" if self.level == "impossible" else ""))
            else:
                await gc.refund_entries(s)
                lines.append("🤝 تعادل! رجعت لك رسوم الدخول." if not s.event else "🤝 تعادل!")
            s.settled = True
            pts = await gc.award_points(s, self.px.id, winner == X)
            lines.append(f"⭐ نقاط اللعب: +{pts}")
        else:
            if winner:
                w = self.px if winner == X else self.po
                amt = await gc.pay(s, w.id, XO_PVP["win"])
                lines.append(f"🏆 الفائز: {w.mention} {winner} • 💰 +{gc.money(amt)}")
            else:
                await gc.refund_entries(s)
                lines.append("🤝 تعادل!" + ("" if s.event else " رجعت الرسوم للاثنين."))
            s.settled = True
            for u in (self.px, self.po):
                await gc.award_points(s, u.id, bool(winner) and ((winner == X) == (u.id == self.px.id)))
            lines.append(f"⭐ نقاط اللعب: +{gc.POINTS_PLAY} لكل لاعب • +{gc.POINTS_WIN} إضافية للفائز")
        gc.release(s)
        return "\n".join(lines)

    async def play(self, interaction: discord.Interaction, idx: int):
        if interaction.user.id not in (self.px.id, getattr(self.po, "id", None)):
            return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
        if interaction.user.id != self.turn.id:
            return await interaction.response.send_message("⏳ مو دورك.", ephemeral=True)
        if self.board[idx]:
            return await interaction.response.send_message("❌ الخانة مستخدمة.", ephemeral=True)

        mark = X if self.turn.id == self.px.id else O
        self._mark_btn(idx, mark)

        def finish_line(win):
            if win:
                for a, b, c in LINES:
                    if self.board[a] and self.board[a] == self.board[b] == self.board[c]:
                        for i in (a, b, c):
                            self.children[i].style = discord.ButtonStyle.success
                        break

        w = xo_winner(self.board)
        if not w and not all(self.board) and self.vs_bot:      # دور البوت
            self._mark_btn(xo_ai_move(self.board, self.level), O)
            w = xo_winner(self.board)
        if w or all(self.board):
            finish_line(w)
            self._disable_all()
            text = await self._settle(w)
            return await interaction.response.edit_message(content=self.header(text), view=self)

        if not self.vs_bot:
            self.turn = self.po if self.turn.id == self.px.id else self.px
        await interaction.response.edit_message(content=self.header(self.turn_text()), view=self)

    async def on_timeout(self):
        self._disable_all()
        await gc.refund_entries(self.session)          # لعبة متروكة: ترجع الرسوم
        gc.release(self.session)
        if self.message:
            try:
                await self.message.edit(content=self.header("⌛ انتهى الوقت، اللعبة ملغية (ورجعت الرسوم)."), view=self)
            except discord.HTTPException:
                pass


async def _spend(guild_id: int, uid: int, fee: int) -> bool:
    return fee <= 0 or await db.spend_credits(guild_id, uid, fee)


class XOChallengeView(discord.ui.View):
    """ضد لاعب: مفتوح للكل أو تحدي لعضو محدد."""
    def __init__(self, author: discord.Member, session: gc.Session, target: discord.Member = None):
        super().__init__(timeout=60)
        self.author, self.target, self.session = author, target, session
        session.views.append(self)
        self.message: discord.Message = None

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
        fee = gc.entry_of(s, XO_PVP["fee"])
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
        game = XOView(self.author, u, s)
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


class XOModeView(discord.ui.View):
    """اختيار نمط XO: ضد لاعب أو ضد البوت (3 مستويات). بس اللي بدأ يختار."""
    def __init__(self, author: discord.Member, session: gc.Session):
        super().__init__(timeout=60)
        self.author, self.session = author, session
        session.views.append(self)
        self.message: discord.Message = None
        ev = session.event
        pvp = discord.ui.Button(label="ضد لاعب" + ("" if ev else f" • ${XO_PVP['fee']}"), emoji="👥",
                                style=discord.ButtonStyle.primary, row=0)
        pvp.callback = self._pvp
        self.add_item(pvp)
        for key, cfg in XO_LEVELS.items():
            b = discord.ui.Button(label=f"{cfg['name']}" + ("" if ev else f" • ${cfg['fee']}"), emoji=cfg["emoji"],
                                  style=discord.ButtonStyle.danger if key == "impossible" else discord.ButtonStyle.secondary,
                                  row=1)
            b.callback = self._make_level_cb(key)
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
        view = XOChallengeView(self.author, self.session)
        await interaction.response.edit_message(
            content=f"{X} {self.author.mention} بدأ لعبة **XO**، من يبي ينضم؟ 👇", view=view)
        view.message = interaction.message

    def _make_level_cb(self, key: str):
        async def cb(interaction: discord.Interaction):
            if not await self._only_author(interaction):
                return
            s, cfg = self.session, XO_LEVELS[key]
            fee = gc.entry_of(s, cfg["fee"])
            if not await _spend(s.guild_id, self.author.id, fee):
                return await interaction.response.send_message(f"❌ رصيدك ما يكفي. الدخول: **{gc.money(fee)}**", ephemeral=True)
            s.entry_paid = {self.author.id: fee}
            self.stop()
            game = XOView(self.author, None, s, key)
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


# ═══════════════════════════ بنك النصوص (حرب الكلمات) ═══════════════════════════
WORD_BANK = [
    "سبحان الله وبحمده", "الصبر مفتاح الفرج", "القناعة كنز لا يفنى", "الوقت كالسيف", "العلم نور",
    "خير الكلام ما قل ودل", "الجار قبل الدار", "الصديق وقت الضيق", "من جد وجد", "اللهم لك الحمد",
    "صباح الخير والسعادة", "مساء النور والسرور", "حياك الله وبياك", "ما شاء الله تبارك الله", "بارك الله فيك",
    "سيارة سريعة جدا", "قهوة عربية وتمر", "ليل هادئ وقمر منير", "بحر واسع وسماء صافية", "صحراء ذهبية ونخيل",
    "كرة القدم جميلة", "برمجة الروبوتات", "مكتبة كبيرة مليئة بالكتب", "طائرة تحلق في الغيوم", "فريق قوي ومتماسك",
    "Discord Bot", "Zeno Games", "Fast Typing Challenge", "Never Give Up", "Good Luck Have Fun",
]


def norm_text(t: str) -> str:
    return " ".join((t or "").split()).lower()


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def parse_int(t: str) -> Optional[int]:
    t = (t or "").strip().translate(_DIGITS).replace(",", "").replace("،", "")
    try:
        return int(t)
    except ValueError:
        return None


def make_question(rnd: int):
    """يرجع (نص المسألة, الجواب). الصعوبة تزيد مع رقم الجولة."""
    if rnd <= 2:
        a, b = random.randint(10, 60), random.randint(10, 60)
        if random.random() < 0.5:
            return f"{a} + {b}", a + b
        hi, lo = max(a, b) + 1, min(a, b)     # +1 عشان الجواب ما يكون صفر
        return f"{hi} - {lo}", hi - lo
    if rnd <= 4:
        a, b = random.randint(6, 19), random.randint(3, 12)
        return f"{a} × {b}", a * b
    a, b = random.randint(5, 15), random.randint(3, 9)
    c = random.randint(10, 50)
    if random.random() < 0.5:
        return f"{a} × {b} + {c}", a * b + c
    c = random.randint(1, a * b - 1)
    return f"{a} × {b} - {c}", a * b - c


# ═══════════════════════════ الألعاب الفردية ═══════════════════════════
RPS_FEE, RPS_WIN = 100, 200                    # حجر ورقة مقص: رهان 100 → الفوز يرجّع 200 (التعادل يرجّع الرهان)
GUESS_FEE, GUESS_MAX, GUESS_TRIES = 50, 100, 6
GUESS_PAYOUT = {1: 300, 2: 300, 3: 300, 4: 180, 5: 110, 6: 80}     # الإجمالي حسب عدد المحاولات
QUIZ_QUESTIONS, QUIZ_RIGHT, QUIZ_WRONG, QUIZ_TIME = 5, 30, 20, 20  # +30 لكل صح، -20 لكل غلط
QUIZ_COOLDOWN = 300                            # ثواني بين كل جولة أسئلة لنفس اللاعب (تحمي الاقتصاد)

SOLO_SPECS = {
    "rps": dict(
        key="rps", ar="حجر", title="حجر ورقة مقص", emoji="✂️", fee=RPS_FEE,
        aliases={"rps", "حجر", "مقص", "حجرة"},
        desc="اختر حجر أو ورقة أو مقص ضد البوت. فوز يضاعف رهانك، وتعادل يرجّعه.",
        prize=lambda m: f"{gc.money(RPS_WIN * m)} عند الفوز"),
    "guess": dict(
        key="guess", ar="تخمين", multi=True, title="تخمين الرقم", emoji="🔢", fee=GUESS_FEE,
        aliases={"guess", "خمن", "تخمين", "رقم"},
        desc=f"البوت اختار رقم من 1 إلى {GUESS_MAX}، عندك {GUESS_TRIES} محاولات وأقول لك أعلى أو أقل. كل ما خمنت أسرع الجائزة أكبر.",
        prize=lambda m: f"من {gc.money(GUESS_PAYOUT[6] * m)} إلى {gc.money(GUESS_PAYOUT[1] * m)}"),
    "quiz": dict(
        key="quiz", ar="اسئلة", multi=True, title="أسئلة سريعة", emoji="❓", fee=0,
        aliases={"quiz", "اسئلة", "أسئلة", "سؤال"},
        desc=f"{QUIZ_QUESTIONS} أسئلة ثقافة عامة، {QUIZ_TIME} ثانية لكل سؤال. كل إجابة صح تربحك، وكل غلط يخصم منك.",
        prize=lambda m: f"+{gc.money(QUIZ_RIGHT * m)} لكل صح" + ("" if m > 1 else f" • −{gc.money(QUIZ_WRONG)} لكل غلط")),
}
SOLO_ALIAS = {a: k for k, sp in SOLO_SPECS.items() for a in sp["aliases"]}

# (السؤال، الجواب الصحيح، [3 اختيارات غلط])
QUIZ_BANK = [
    ("ما عاصمة اليابان؟", "طوكيو", ["كيوتو", "أوساكا", "سابورو"]),
    ("كم عدد أيام السنة الكبيسة؟", "366", ["365", "364", "367"]),
    ("ما أكبر كوكب في المجموعة الشمسية؟", "المشتري", ["زحل", "الأرض", "نبتون"]),
    ("ما أسرع حيوان بري؟", "الفهد", ["الأسد", "النمر", "الحصان"]),
    ("كم عدد أضلاع المسدس؟", "6", ["5", "7", "8"]),
    ("ما الغاز الذي تحتاجه النباتات في البناء الضوئي؟", "ثاني أكسيد الكربون", ["الأكسجين", "النيتروجين", "الهيدروجين"]),
    ("كم عدد قارات العالم؟", "7", ["5", "6", "8"]),
    ("ما أكبر محيط في العالم؟", "الهادئ", ["الأطلسي", "الهندي", "المتجمد الشمالي"]),
    ("من مؤسس شركة مايكروسوفت؟", "بيل غيتس", ["ستيف جوبز", "إيلون ماسك", "مارك زوكربيرغ"]),
    ("ما أصغر دولة في العالم مساحة؟", "الفاتيكان", ["موناكو", "مالطا", "ليختنشتاين"]),
    ("ما عاصمة المملكة العربية السعودية؟", "الرياض", ["جدة", "مكة", "الدمام"]),
    ("كم عدد لاعبي الفريق الواحد داخل الملعب في كرة القدم؟", "11", ["9", "10", "12"]),
    ("ما العنصر الكيميائي الذي رمزه O؟", "الأكسجين", ["الذهب", "الأوزون", "الفضة"]),
    ("في أي عام بدأت الحرب العالمية الأولى؟", "1914", ["1905", "1918", "1939"]),
    ("ما أكبر دولة في العالم مساحة؟", "روسيا", ["كندا", "الصين", "أمريكا"]),
    ("كم يساوي 12 × 12؟", "144", ["124", "132", "154"]),
    ("ما اسم أقرب نجم للأرض؟", "الشمس", ["القمر", "الزهرة", "النجم القطبي"]),
    ("أي لغة برمجة شعارها ثعبان؟", "بايثون", ["جافا", "سي شارب", "روبي"]),
    ("كم عدد حروف اللغة العربية؟", "28", ["26", "29", "30"]),
    ("أي دولة فازت بكأس العالم 2022؟", "الأرجنتين", ["فرنسا", "البرازيل", "كرواتيا"]),
    ("ما الحيوان المعروف بسفينة الصحراء؟", "الجمل", ["الحصان", "الفيل", "الغزال"]),
    ("ما أعلى جبل في العالم؟", "إيفرست", ["كي 2", "كليمنجارو", "مون بلان"]),
    ("كم عدد ألوان قوس قزح؟", "7", ["5", "6", "8"]),
    ("ما درجة غليان الماء بالمئوية؟", "100", ["90", "110", "120"]),
    ("من مخترع المصباح الكهربائي المشهور؟", "توماس إديسون", ["نيكولا تسلا", "نيوتن", "أينشتاين"]),
    ("ما أكبر صحراء حارة في العالم؟", "الصحراء الكبرى", ["صحراء الربع الخالي", "صحراء جوبي", "صحراء كالاهاري"]),
    ("كم ثانية في الساعة الواحدة؟", "3600", ["360", "6000", "1800"]),
    ("ما الكوكب المعروف بالكوكب الأحمر؟", "المريخ", ["الزهرة", "عطارد", "المشتري"]),
    ("ما عملة اليابان؟", "الين", ["الوون", "اليوان", "الدونغ"]),
    ("كم عدد أركان الإسلام؟", "5", ["4", "6", "7"]),
    ("ما أطول سورة في القرآن الكريم؟", "البقرة", ["آل عمران", "النساء", "الأعراف"]),
    ("كم عدد سور القرآن الكريم؟", "114", ["110", "112", "120"]),
    ("ما عاصمة الإمارات العربية المتحدة؟", "أبوظبي", ["دبي", "الشارقة", "العين"]),
    ("ما أكبر حيوان في العالم؟", "الحوت الأزرق", ["الفيل", "القرش الأبيض", "الزرافة"]),
    ("ما اسم منصة الدردشة اللي نحن فيها؟", "ديسكورد", ["واتساب", "تيليجرام", "سناب شات"]),
]

_quiz_last: Dict[tuple, float] = {}
RPS_CHOICES = {"rock": ("حجر", "🪨"), "paper": ("ورقة", "📄"), "scissors": ("مقص", "✂️")}
RPS_BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}


class RPSView(discord.ui.View):
    def __init__(self, player_id: int):
        super().__init__(timeout=30)
        self.player_id = player_id
        self.fut: asyncio.Future = asyncio.get_running_loop().create_future()
        for key, (name, emoji) in RPS_CHOICES.items():
            b = discord.ui.Button(label=name, emoji=emoji, style=discord.ButtonStyle.primary)
            b.callback = self._cb(key)
            self.add_item(b)

    def _cb(self, key):
        async def cb(interaction: discord.Interaction):
            if interaction.user.id != self.player_id:
                return await interaction.response.send_message("❌ هذي اللعبة مو لك.", ephemeral=True)
            if not self.fut.done():
                self.fut.set_result(key)
            await interaction.response.defer()
        return cb


class QuizView(discord.ui.View):
    def __init__(self, player_id: int, options):
        super().__init__(timeout=QUIZ_TIME + 2)
        self.player_id = player_id
        self.fut: asyncio.Future = asyncio.get_running_loop().create_future()
        for i, opt in enumerate(options):
            b = discord.ui.Button(label=opt[:80], style=discord.ButtonStyle.secondary, row=i // 2)
            b.callback = self._cb(i)
            self.add_item(b)

    def _cb(self, idx):
        async def cb(interaction: discord.Interaction):
            if interaction.user.id != self.player_id:
                return await interaction.response.send_message("❌ هذي اللعبة مو لك.", ephemeral=True)
            if not self.fut.done():
                self.fut.set_result(idx)
            await interaction.response.defer()
        return cb


# ═══════════════════════════ الكوج ═══════════════════════════
class PressView(discord.ui.View):
    """زر 'اضغط' لجولة من الأسرع؟ — أول ضغطة صحيحة تفوز."""
    def __init__(self, player_ids):
        super().__init__(timeout=12)
        self.player_ids = set(player_ids)
        self.fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.msg: Optional[discord.Message] = None
        self.sent_at = time.time()

    @discord.ui.button(label="اضغط!", style=discord.ButtonStyle.success, emoji="🟢")
    async def press(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id not in self.player_ids:
            return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
        if self.fut.done():
            return await interaction.response.send_message("🐢 سبقوك!", ephemeral=True)
        t = gc.elapsed(interaction, self.msg) if self.msg else max(0.0, time.time() - self.sent_at)
        self.fut.set_result((interaction.user, t))
        await interaction.response.defer()


class GamesHelpView(discord.ui.View):
    """زر 📖 تحت قائمة الألعاب. دائم (custom_id ثابت) فيشتغل حتى بعد إعادة تشغيل البوت."""

    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="شرح الألعاب", emoji="📖", style=discord.ButtonStyle.primary, custom_id="zeno:games_help")
    async def book(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.send_details(interaction)


class Games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.help_view = GamesHelpView(self)
        self.runners = {"fast": self.run_fast, "math": self.run_math, "words": self.run_words}
        self.solo_runners = {"rps": self.run_rps, "guess": self.run_guess, "quiz": self.run_quiz}

    async def cog_load(self):
        self.bot.add_view(self.help_view)

    # ───────────── XO ─────────────
    async def start_xo(self, message: discord.Message):
        session, err = await gc.open_session(message.author, message.channel.id, "xo", XO_TITLE)
        if err:
            return await message.reply(err, mention_author=False, delete_after=10)
        target = next((m for m in message.mentions if not m.bot and m.id != message.author.id), None)
        try:
            if target:     # Z.xo @عضو  → تحدي مباشر
                view = XOChallengeView(message.author, session, target)
                text = f"{X} {message.author.mention} يتحدى {target.mention} في **XO**!\nاضغط للقبول 👇"
            else:          # Z.xo → اختيار النمط
                view = XOModeView(message.author, session)
                text = f"{X} {message.author.mention} اختر نمط **XO**:"
            view.message = await message.channel.send(text, view=view)
        except Exception:
            gc.release(session)
            raise

    # ───────────── ⚡ من الأسرع؟ ─────────────
    async def run_fast(self, session: gc.Session, channel: discord.abc.Messageable):
        wins: Dict[int, int] = {u: 0 for u in session.players}
        earned: Dict[int, int] = {u: 0 for u in session.players}
        fast_users = set()
        best: Dict[int, float] = {}
        for rnd in range(1, FAST_ROUNDS + 1):
            wait_msg = await channel.send(f"🔴 **الجولة {rnd}/{FAST_ROUNDS}** — انتظر الزر الأخضر… لا تضغط قبل ما يظهر!")
            await asyncio.sleep(random.uniform(2.0, 6.0))
            view = PressView(session.players)
            msg = await channel.send("🟢 **اضغط الحين!**", view=view)
            view.msg = msg
            try:
                user, t = await asyncio.wait_for(view.fut, timeout=10)
            except asyncio.TimeoutError:
                for c in view.children:
                    c.disabled = True
                await msg.edit(content="⌛ ما أحد ضغط في هذي الجولة.", view=view)
                continue
            for c in view.children:
                c.disabled = True
            amt = await gc.pay(session, user.id, FAST_PRIZE)
            wins[user.id] += 1
            earned[user.id] += amt
            best[user.id] = min(best.get(user.id, 99.0), t)
            if t < gc.FAST_LIMIT:
                fast_users.add(user.id)
            await msg.edit(content=f"🏆 {user.mention} الأسرع! {gc.fmt_time(t)} • 💰 +{gc.money(amt)}", view=view)
            try:
                await wait_msg.delete()
            except discord.HTTPException:
                pass
            await asyncio.sleep(1.5)
        top = max(wins.values()) if wins else 0
        winners = {u for u, w in wins.items() if w == top and top > 0}
        extra = []
        if best:
            bu = min(best, key=best.get)
            extra.append(f"أسرع وقت: {session.players[bu].display_name} {best[bu]:.2f} ث")
        session.settled = True
        await gc.finish(channel, session, "⚡ نتيجة من الأسرع؟", wins, earned, winners, fast_users, extra)

    # ───────────── 🧮 تحدي الحساب ─────────────
    async def _wait_answer(self, channel, players, answer: int, qmsg: discord.Message, timeout: float):
        end = time.monotonic() + timeout
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return None
            try:
                m = await self.bot.wait_for(
                    "message", timeout=remaining,
                    check=lambda m: m.channel.id == channel.id and m.author.id in players and not m.author.bot)
            except asyncio.TimeoutError:
                return None
            if parse_int(m.content) == answer:
                return m, gc.elapsed(m, qmsg)

    async def run_math(self, session: gc.Session, channel: discord.abc.Messageable):
        wins = {u: 0 for u in session.players}
        earned = {u: 0 for u in session.players}
        fast_users = set()
        for rnd in range(1, MATH_ROUNDS + 1):
            text, ans = make_question(rnd)
            q = await channel.send(f"🧮 **المسألة {rnd}/{MATH_ROUNDS}**\n# `{text} = ؟`\nاكتب الجواب بالشات ✍️")
            res = await self._wait_answer(channel, set(session.players), ans, q, 20)
            if not res:
                await channel.send(f"⌛ انتهى الوقت! الجواب كان **{ans}**")
            else:
                m, t = res
                amt = await gc.pay(session, m.author.id, MATH_PRIZE)
                wins[m.author.id] += 1
                earned[m.author.id] += amt
                if t < gc.FAST_LIMIT:
                    fast_users.add(m.author.id)
                try:
                    await m.add_reaction("✅")
                except discord.HTTPException:
                    pass
                await channel.send(f"🏆 {m.author.mention} جاوب صح! {gc.fmt_time(t)} • 💰 +{gc.money(amt)}",
                                   allowed_mentions=discord.AllowedMentions.none())
            await asyncio.sleep(2)
        top = max(wins.values()) if wins else 0
        winners = {u for u, w in wins.items() if w == top and top > 0}
        session.settled = True
        await gc.finish(channel, session, "🧮 نتيجة تحدي الحساب", wins, earned, winners, fast_users)

    # ───────────── ⌨️ حرب الكلمات ─────────────
    async def run_words(self, session: gc.Session, channel: discord.abc.Messageable):
        wins = {u: 0 for u in session.players}
        earned = {u: 0 for u in session.players}
        fast_users = set()
        pool = random.sample(WORD_BANK, k=min(WORDS_MAX_ROUNDS, len(WORD_BANK)))
        for rnd, target in enumerate(pool, 1):
            await channel.send(f"⌨️ **الجولة {rnd}/{WORDS_MAX_ROUNDS}** — استعدوا…")
            await asyncio.sleep(random.uniform(2.0, 4.0))
            q = await channel.send(f"اكتب بأسرع ما تقدر:\n# `{target}`")
            want = norm_text(target)
            end = time.monotonic() + 30
            winner = None
            while True:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    m = await self.bot.wait_for(
                        "message", timeout=remaining,
                        check=lambda m: m.channel.id == channel.id and m.author.id in session.players and not m.author.bot)
                except asyncio.TimeoutError:
                    break
                if norm_text(m.content) == want:
                    winner = (m, gc.elapsed(m, q))
                    break
            if not winner:
                await channel.send("⌛ ما أحد كتبها بالوقت.")
                continue
            m, t = winner
            wins[m.author.id] += 1
            if t < gc.FAST_LIMIT:
                fast_users.add(m.author.id)
            try:
                await m.add_reaction("✅")
            except discord.HTTPException:
                pass
            await channel.send(f"🏆 {m.author.mention} الأسرع! {gc.fmt_time(t)} — **{wins[m.author.id]}/{WORDS_TO_WIN}**",
                               allowed_mentions=discord.AllowedMentions.none())
            if wins[m.author.id] >= WORDS_TO_WIN:
                break
            await asyncio.sleep(2)
        top = max(wins.values()) if wins else 0
        winners = {u for u, w in wins.items() if w == top and top > 0}
        if not winners:                       # ما فاز أحد بأي جولة: ترجع الرسوم
            await gc.refund_entries(session)
        else:                                 # الجائزة تتقسم بالتساوي لو تعادلوا
            prize_total = gc.prize_of(session, WORDS_PRIZE)
            share = prize_total // len(winners)
            for u in winners:
                await db.update_credits(session.guild_id, u, share, earn=True)
                earned[u] += share
            session.settled = True
        await gc.finish(channel, session, "⌨️ نتيجة حرب الكلمات", wins, earned, winners, fast_users,
                        None if winners else ["ما فاز أحد: انرجعت الرسوم"])

    # ───────────── ✂️ حجر ورقة مقص ─────────────
    async def run_rps(self, session: gc.Session, channel: discord.abc.Messageable):
        me = session.players[session.starter_id]
        view = RPSView(me.id)
        msg = await channel.send(f"✂️ {me.mention} اختر: حجر 🪨 • ورقة 📄 • مقص ✂️", view=view)
        try:
            mine = await asyncio.wait_for(view.fut, timeout=30)
        except asyncio.TimeoutError:
            await gc.refund_entries(session)
            return await msg.edit(content="⌛ ما اخترت، انلغت اللعبة (ورجعت الرسوم).", view=None)
        bot_pick = random.choice(list(RPS_CHOICES))
        view.stop()
        line = f"{me.mention}: {RPS_CHOICES[mine][1]} {RPS_CHOICES[mine][0]}   🆚   🤖: {RPS_CHOICES[bot_pick][1]} {RPS_CHOICES[bot_pick][0]}\n"
        if mine == bot_pick:
            await gc.refund_entries(session)
            res, won = "🤝 تعادل!" + ("" if session.event else " رجع لك رهانك."), False
        elif RPS_BEATS[mine] == bot_pick:
            amt = await gc.pay(session, me.id, RPS_WIN)
            res, won = f"🏆 فزت! 💰 +{gc.money(amt)}", True
        else:
            res, won = "💀 خسرت.", False
        session.settled = True
        pts = await gc.award_points(session, me.id, won)
        await msg.edit(content=f"{line}{res}\n⭐ نقاط اللعب: +{pts}", view=None)

    # ───────────── 🔢 تخمين الرقم ─────────────
    async def run_guess(self, session: gc.Session, channel: discord.abc.Messageable):
        me = session.players[session.starter_id]
        secret = random.randint(1, GUESS_MAX)
        await channel.send(f"🔢 {me.mention} اخترت رقم من **1 إلى {GUESS_MAX}**. عندك **{GUESS_TRIES}** محاولات — اكتب تخمينك بالشات!")
        won_in = None
        for attempt in range(1, GUESS_TRIES + 1):
            guess = None
            end = time.monotonic() + 40
            while guess is None:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    m = await self.bot.wait_for(
                        "message", timeout=remaining,
                        check=lambda m: m.channel.id == channel.id and m.author.id == me.id)
                except asyncio.TimeoutError:
                    break
                v = parse_int(m.content)
                if v is not None and 1 <= v <= GUESS_MAX:
                    guess = v
            if guess is None:
                await channel.send(f"⌛ انتهى الوقت! الرقم كان **{secret}**.")
                break
            if guess == secret:
                won_in = attempt
                break
            hint = "⬆️ **أعلى**" if guess < secret else "⬇️ **أقل**"
            left = GUESS_TRIES - attempt
            await channel.send(f"{hint} — باقي **{left}** محاولات." if left else f"{hint}")
        session.settled = True
        if won_in:
            amt = await gc.pay(session, me.id, GUESS_PAYOUT[won_in])
            pts = await gc.award_points(session, me.id, True)
            await channel.send(f"🏆 {me.mention} صح! الرقم **{secret}** بالمحاولة **{won_in}** • 💰 +{gc.money(amt)} • ⭐ +{pts}",
                               allowed_mentions=discord.AllowedMentions.none())
        else:
            pts = await gc.award_points(session, me.id, False)
            await channel.send(f"💀 خسرت! الرقم كان **{secret}** • ⭐ +{pts}")

    # ───────────── ❓ أسئلة سريعة ─────────────
    async def run_quiz(self, session: gc.Session, channel: discord.abc.Messageable):
        me = session.players[session.starter_id]
        _quiz_last[(session.guild_id, me.id)] = time.time()
        right = wrong = 0
        net = 0
        for n, (q, correct, wrongs) in enumerate(random.sample(QUIZ_BANK, QUIZ_QUESTIONS), 1):
            options = [correct] + list(wrongs)
            random.shuffle(options)
            view = QuizView(me.id, options)
            msg = await channel.send(f"❓ **السؤال {n}/{QUIZ_QUESTIONS}** — {me.mention}\n# {q}\n⏳ {QUIZ_TIME} ثانية", view=view)
            try:
                pick = await asyncio.wait_for(view.fut, timeout=QUIZ_TIME)
            except asyncio.TimeoutError:
                pick = None
            view.stop()
            for i, c in enumerate(view.children):
                c.disabled = True
                c.style = (discord.ButtonStyle.success if options[i] == correct
                           else discord.ButtonStyle.danger if i == pick else discord.ButtonStyle.secondary)
            if pick is not None and options[pick] == correct:
                amt = await gc.pay(session, me.id, QUIZ_RIGHT)
                right += 1
                net += amt
                res = f"✅ صح! 💰 +{gc.money(amt)}"
            else:
                wrong += 1
                lost = 0
                if not session.event and await db.spend_credits(session.guild_id, me.id, QUIZ_WRONG):
                    lost = QUIZ_WRONG
                    net -= lost
                res = ("⌛ انتهى الوقت." if pick is None else "❌ غلط.") + f" الجواب: **{correct}**" + (f" • −{gc.money(lost)}" if lost else "")
            await msg.edit(content=f"❓ **السؤال {n}/{QUIZ_QUESTIONS}**\n# {q}\n{res}", view=view)
            await asyncio.sleep(1.5)
        session.settled = True
        won = right >= 3
        pts = await gc.award_points(session, me.id, won)
        sign = "+" if net >= 0 else "−"
        await channel.send(f"🏁 {me.mention} خلصت! ✅ **{right}** صح • ❌ **{wrong}** غلط • الصافي: **{sign}{gc.money(abs(net))}** • ⭐ +{pts}",
                           allowed_mentions=discord.AllowedMentions.none())

    # ───────────── قائمة / نقاط / فعاليات ─────────────
    # ───────────── قائمة الألعاب: مختصرة (اسم + أمر عربي/إنجليزي) والشرح داخل زر 📖 ─────────────
    @staticmethod
    def _cmd_line(emoji: str, title: str, en: str, ar: str) -> str:
        return f"{emoji} **{title}** — `Z.{en}` • `Z.{ar}`"

    async def send_list(self, message: discord.Message):
        event = await gc.is_event(message.guild.id, message.channel.id)
        L = self._cmd_line
        solo = [L(X + O, "XO ضد البوت", "xo", XO_AR)]
        solo += [L(sp["emoji"], sp["title"], sp["key"], sp["ar"]) for sp in SOLO_SPECS.values()]
        group = [L(X + O, "XO ضد لاعب", "xo", XO_AR)]
        group += [L(sp["emoji"], sp["title"], sp["key"], sp["ar"]) for sp in SPECS.values()]
        events = []
        buckets = {"solo": solo, "group": group, "event": events}
        for ent in gc.CATALOG.values():
            en, ar = ent.get("cmd") or (ent["key"], ent["key"])
            buckets[ent["section"]].append(L(ent["emoji"], ent["title"], en, ar))

        emb = discord.Embed(title="🎮 ألعاب زينو", color=discord.Color.blurple(),
                            description="🎉 **وضع الفعاليات شغال**" if event else None)
        emb.add_field(name="🎯 الفردية", value="\n".join(solo), inline=False)
        emb.add_field(name="👥 الجماعية", value="\n".join(group), inline=False)
        if events:
            emb.add_field(name="🎪 الفعاليات (وقت الفعالية بس)", value="\n".join(events), inline=False)
        emb.add_field(name="⭐ نقاط اللعب", value="`Z.points` • `Z.نقاط` — افتح بها بكجات الألقاب من `/store` ← البكجات 🎁", inline=False)
        emb.set_footer(text="📖 اضغط الزر تحت لشرح الألعاب والأسعار")
        await message.channel.send(embed=emb, view=self.help_view)

    async def send_details(self, interaction: discord.Interaction):
        """زر 📖: الشرح الكامل لكل لعبة (يظهر لك بس)."""
        await interaction.response.defer(ephemeral=True)
        if not interaction.guild_id:
            return
        event = await gc.is_event(interaction.guild_id, interaction.channel_id)
        for emb in self._detail_embeds(event):
            await interaction.followup.send(embed=emb, ephemeral=True)

    def _detail_embeds(self, event: bool) -> list:
        mult = gc.EVENT_MULT if event else 1
        banner = "🎉 **وضع الفعاليات شغال:** دخول مجاني وجوائز ×3\n\n" if event else ""

        def cmd(sp):
            return f"Z.{sp['key']} • Z.{sp['ar']}"

        def note(sp):
            return "\n🧵 تنلعب داخل ثريد" if sp.get("multi") and not event else ""

        def head(fee, prize_text):
            if event:
                return f"💰 الدخول: **مجاني 🎉** • 🏆 الفوز: **{prize_text}**"
            if not fee:
                return f"💰 الدخول: **مجاني** • 🏆 {prize_text}"
            return f"💰 الدخول: **{gc.money(fee)}** • ❌ لو خسرت: **−{gc.money(fee)}** • 🏆 الفوز: **{prize_text}**"

        def put(emb, ent_or_sp, value):
            emb.add_field(name=f"{ent_or_sp['emoji']} {ent_or_sp['title']}", value=value[:1024], inline=False)

        # ───────── 🎯 الفردية ─────────
        solo = discord.Embed(title="📖 الألعاب الفردية", color=discord.Color.green(), description=banner or None)
        xo_lv = "\n".join(f"{c['emoji']} {c['name']}: دخول {'مجاني' if event else gc.money(c['fee'])} ← فوز **{gc.money(c['win'] * mult)}**"
                          for c in XO_LEVELS.values())
        put(solo, dict(emoji=X + O, title="XO ضد البوت"),
            f"{XO_DESC}\n3 مستويات (لو خسرت تخسر الدخول):\n{xo_lv}\n`Z.xo` • `Z.{XO_AR}` ثم اختر المستوى")
        for sp in SOLO_SPECS.values():
            put(solo, sp, f"{sp['desc']}\n{head(sp['fee'], sp['prize'](mult))}\n`{cmd(sp)}`{note(sp)}")
        for ent in gc.CATALOG.values():
            if ent["section"] == "solo":
                put(solo, ent, (f"{ent['desc']}\n" if ent.get("desc") else "") + ent["value"](event, mult))

        # ───────── 👥 الجماعية ─────────
        multi = discord.Embed(title="📖 الألعاب الجماعية", color=discord.Color.blurple(), description=banner or None)
        put(multi, dict(emoji=X + O, title="XO ضد لاعب"),
            f"{XO_DESC}\n{head(XO_PVP['fee'], gc.money(XO_PVP['win'] * mult))}\n`Z.xo` أو `Z.xo @عضو`")
        for sp in SPECS.values():
            maxp = sp["max_event"] if event else sp["max"]
            put(multi, sp, f"{sp['desc']}\n{head(sp['fee'], sp['prize'](mult))}\n`{cmd(sp)}` ({sp['min']}-{maxp} لاعبين){note(sp)}")
        for ent in gc.CATALOG.values():
            if ent["section"] == "group":
                put(multi, ent, (f"{ent['desc']}\n" if ent.get("desc") else "") + ent["value"](event, mult))
        multi.add_field(name="⭐ نقاط اللعب", value="`Z.points` تشوف نقاطك. تحصلها في كل لعبة تلعبها، وتفتح بها بكجات الألقاب من `/store` ← البكجات 🎁", inline=False)

        embeds = [solo, multi]
        # ───────── 🎪 الفعاليات ─────────
        ev_ents = [e for e in gc.CATALOG.values() if e["section"] == "event"]
        if ev_ents:
            ev = discord.Embed(title="📖 ألعاب الفعاليات فقط", color=discord.Color.gold(),
                               description="" if event else "تشتغل بس لما تفعّل الإدارة الفعاليات بـ `Z.event on`")
            for ent in ev_ents:
                put(ev, ent, (f"{ent['desc']}\n" if ent.get("desc") else "") + ent["value"](True, gc.EVENT_MULT))
            embeds.append(ev)

        # حد ديسكورد: 6000 حرف للإمبد الواحد → نقسم الطويل نصفين
        out = []
        for emb in embeds:
            if len(emb) <= 5500:
                out.append(emb)
                continue
            half = len(emb.fields) // 2
            first = discord.Embed(title=emb.title, color=emb.color, description=emb.description)
            second = discord.Embed(title=f"{emb.title} (تابع)", color=emb.color)
            for i, f in enumerate(emb.fields):
                (first if i < half else second).add_field(name=f.name, value=f.value, inline=False)
            out += [first, second]
        return out

    async def show_points(self, message: discord.Message):
        target = next((m for m in message.mentions if not m.bot), message.author)
        pts = await db.get_game_points(message.guild.id, target.id)
        await message.channel.send(f"⭐ نقاط اللعب عند {target.mention}: **{pts:,}**",
                                   allowed_mentions=discord.AllowedMentions.none())

    async def _is_admin(self, member) -> bool:
        return member.guild_permissions.manage_guild or await self.bot.is_owner(member)

    async def _event_switch(self, channel, guild_id: int, on: bool):
        was = await gc.is_event(guild_id)
        if on == was:
            return await channel.send("ℹ️ الفعالية " + ("شغالة بالفعل." if on else "مطفية بالفعل."), delete_after=8)
        await gc.set_event(guild_id, on)
        if on:
            await channel.send(f"🎉 **بدأت الفعالية!** الدخول مجاني وكل الجوائز ×{gc.EVENT_MULT}\n"
                               "🎪 ألعاب الفعاليات (المزاد والكراسي) صارت متاحة. اكتب `Z.Game` تشوف الألعاب.")
        else:
            await channel.send("✅ انتهت الفعالية، رجعت الألعاب للوضع العادي.")

    async def toggle_event(self, message: discord.Message, arg: Optional[str]):
        if arg is None:
            on = await gc.is_event(message.guild.id, message.channel.id)
            return await message.channel.send(f"🎉 وضع الفعاليات: **{'شغال' if on else 'مطفي'}**")
        if not await self._is_admin(message.author):
            return await message.reply("❌ هذا الأمر للإدارة فقط.", mention_author=False, delete_after=8)
        if arg in ("on", "تشغيل", "شغل", "1"):
            await self._event_switch(message.channel, message.guild.id, True)
        elif arg in ("off", "ايقاف", "إيقاف", "طفي", "0"):
            await self._event_switch(message.channel, message.guild.id, False)
        else:
            await message.reply("الاستخدام: `Z.event on` أو `Z.event off`", mention_author=False, delete_after=8)

    async def _event_room_words(self, message: discord.Message, content: str) -> bool:
        """داخل روم الفعاليات (من الداشبورد): الإدارة تكتب «تشغيل» وتبدأ الفعالية فوراً، و«إيقاف» تنهيها."""
        word = " ".join(content.split())
        if word in EVENT_ON_WORDS:
            on = True
        elif word in EVENT_OFF_WORDS:
            on = False
        else:
            return False
        cfg = await gc.games_cfg(message.guild.id)
        if not cfg.get("event_channel_id") or cfg["event_channel_id"] != message.channel.id:
            return False
        if not await self._is_admin(message.author):
            return False
        await self._event_switch(message.channel, message.guild.id, on)
        return True

    async def stop_games(self, message: discord.Message):
        if not message.channel.permissions_for(message.author).manage_messages:
            return
        count = await gc.stop_channel(message.channel.id)
        text = f"🛑 تم إيقاف {count} لعبة، ورجعت رسوم الدخول." if count else "ما فيه ألعاب شغالة هنا."
        try:
            await message.channel.send(text, delete_after=15)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if content and await self._event_room_words(message, content):
            return
        if not content[:2].lower() == "z.":
            return
        parts = content[2:].split()
        if not parts:
            return
        name = parts[0].lower()
        if name in ("ايقاف", "إيقاف", "stop"):
            await self.stop_games(message)
        elif name in LIST_ALIASES:
            await self.send_list(message)
        elif name in ("xo", XO_AR, "اكسو"):
            await self.start_xo(message)
        elif name in ("points", "نقاط", "نقاطي"):
            await self.show_points(message)
        elif name in ("event", "فعالية", "فعاليات"):
            await self.toggle_event(message, parts[1].lower() if len(parts) > 1 else None)
        elif name in ALIAS_TO_KEY:
            key = ALIAS_TO_KEY[name]
            await gc.launch(message, SPECS[key], self.runners[key])
        elif name in SOLO_ALIAS:
            key = SOLO_ALIAS[name]
            if key == "quiz" and not await gc.is_event(message.guild.id, message.channel.id):
                wait = QUIZ_COOLDOWN - (time.time() - _quiz_last.get((message.guild.id, message.author.id), 0))
                if wait > 0:
                    return await message.reply(f"⏳ تقدر تلعب الأسئلة مرة ثانية بعد **{int(wait // 60) + 1}** دقيقة.",
                                               mention_author=False, delete_after=10)
            await gc.launch_solo(message, SOLO_SPECS[key], self.solo_runners[key])


async def setup(bot):
    await bot.add_cog(Games(bot))
