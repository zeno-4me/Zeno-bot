"""
ألعاب جماعية إضافية (أوامر بالبريفكس Z.):
    Z.tf        ← ✅❌ صح أو خطأ جماعي (كل جولة تنجو فيها تربح جائزة صغيرة، والناجين بالنهاية جائزة كبيرة)
    Z.chain     ← 🔗 كلمة بآخر حرف (سلسلة الكلمات)
    Z.auction   ← 🔨 المزاد (للفعاليات فقط)
    Z.chairs    ← 🪑 الكراسي: آخر واحد يبقى (للفعاليات فقط)
القواعد العامة (قفل الألعاب، وضع الفعاليات ×3، نقاط اللعب) من game_core.
"""
import asyncio
import arabic_dict
import random
import time
import unicodedata
from typing import Dict, List, Optional

import discord
from discord.ext import commands

from database import db
try:
    from cogs import game_core as gc
except ImportError:
    import game_core as gc

# ═══════════════════════════ الثوابت ═══════════════════════════
TF_ROUNDS, TF_TIME, TF_ROUND_PRIZE, TF_FINAL = 7, 12, 20, 250
CHAIN_PRIZE = 200
QUIZ_ROUNDS, QUIZ_TIME, QUIZ_PRIZE = 5, 20, 200
WORDS = ("مدرسة مكتبة حديقة طائرة سيارة برتقال تفاحة مستشفى سفينة قلم كتاب نافذة شجرة "
         "جبل بحر قمر شمس مطار مدينة حاسوب هاتف مفتاح ساعة وردة أسد زرافة فيل").split()
AUCTION_ITEMS, AUCTION_START_BID, AUCTION_TIME, AUCTION_EXTEND, AUCTION_MAX = 3, 50, 20, 8, 60
CHAIRS_PRIZES = [400, 150, 75]            # المركز الأول / الثاني / الثالث (×3 بالفعاليات)

SPECS = {
    "tf": dict(
        key="tf", ar="صح", multi=True, title="صح أو خطأ", emoji="✅", fee=40, min=2, max=12, max_event=30,
        aliases={"tf", "صح", "صح_او_خطأ", "صح_أو_خطأ", "صحغلط"},
        desc=(f"{TF_ROUNDS} جولات. كل جولة سؤال: صح أو خطأ؟ ({TF_TIME} ثانية). الغلطان أو اللي ما جاوب يطلع.\n"
              f"✅ كل جولة تنجو فيها تربح جائزة صغيرة، والناجين لين آخر الجولات يقتسمون الجائزة الكبيرة."),
        prize=lambda m: f"{gc.money(TF_ROUND_PRIZE * m)} لكل جولة تنجو فيها + {gc.money(TF_FINAL * m)} للناجين بالنهاية"),
    "chain": dict(
        key="chain", ar="سلسلة", multi=True, title="كلمة بآخر حرف", emoji="🔗", fee=40, min=2, max=8, max_event=20,
        aliases={"chain", "سلسلة", "سلسلة_الكلمات", "اخر_حرف", "آخر_حرف", "كلمة_بآخر_حرف"},
        desc=("كل واحد بدوره يكتب **كلمة** تبدأ بآخر حرف من الكلمة اللي قبله، وما تتكرر كلمة. "
              "الوقت يقل مع الوقت، ومن يتأخر أو يغلط يطلع. آخر واحد يبقى يفوز."),
        prize=lambda m: f"{gc.money(CHAIN_PRIZE * m)} للفائز"),
    "auction": dict(
        key="auction", ar="المزاد", title="المزاد", emoji="🔨", fee=0, min=2, max=10, max_event=30, event_only=True,
        aliases={"auction", "مزاد", "المزاد"},
        desc=(f"{AUCTION_ITEMS} صناديق غامضة تنباع بالمزاد. تزايد بكريدتك، وأعلى مزايد ياخذ الصندوق ويدفع سعره. "
              "نوع الصندوق يلمّح لقيمته (🥉 < 🥈 < 🥇) والقيمة الحقيقية تنكشف بعد البيع.\n"
              "⚠️ لو دفعت أكثر من قيمته تخسر!"),
        prize=lambda m: f"صناديق بقيمة {gc.money(80 * m)} – {gc.money(1200 * m)}"),
    "chairs": dict(
        key="chairs", ar="الكراسي", title="الكراسي", emoji="🪑", fee=0, min=3, max=15, max_event=20, event_only=True,
        aliases={"chairs", "كراسي", "الكراسي"},
        desc=("الموسيقى شغالة… وفجأة توقف! اضغط كرسي بسرعة. الكراسي أقل من اللاعبين بواحد، "
              "واللي ما يلقى كرسي يطلع. آخر واحد يبقى يفوز."),
        prize=lambda m: f"🥇 {gc.money(CHAIRS_PRIZES[0] * m)} • 🥈 {gc.money(CHAIRS_PRIZES[1] * m)} • 🥉 {gc.money(CHAIRS_PRIZES[2] * m)}"),
    "math": dict(
        key="math", ar="حساب", multi=True, title="الحساب السريع", emoji="🧮", fee=40, min=2, max=12, max_event=30,
        aliases={"math", "حساب", "رياضيات"},
        desc=f"{QUIZ_ROUNDS} مسائل، أول واحد يكتب الجواب الصحيح ياخذ نقطة. الأكثر نقاطاً يفوز.",
        prize=lambda m: f"{gc.money(QUIZ_PRIZE * m)} للفائز"),
    "scramble": dict(
        key="scramble", ar="رتب", multi=True, title="رتّب الحروف", emoji="🔤", fee=40, min=2, max=12, max_event=30,
        aliases={"scramble", "رتب", "ترتيب"},
        desc=f"{QUIZ_ROUNDS} كلمات حروفها ملخبطة، أسرع واحد يرتبها ياخذ نقطة.",
        prize=lambda m: f"{gc.money(QUIZ_PRIZE * m)} للفائز"),
    "guess": dict(
        key="guess", ar="خمن", multi=True, title="خمّن الرقم", emoji="🎯", fee=40, min=2, max=12, max_event=30,
        aliases={"guess", "خمن", "تخمين"},
        desc="رقم سري من 1 إلى 100، والبوت يقول لكم أكبر أو أصغر. أول من يصيبه يفوز.",
        prize=lambda m: f"{gc.money(QUIZ_PRIZE * m)} للفائز"),
}
ALIAS_TO_KEY = {a: k for k, sp in SPECS.items() for a in sp["aliases"]}


def _register_catalog():
    for sp in SPECS.values():
        cmd = f"Z.{sp['key']}"

        def value(event, mult, sp=sp, cmd=cmd):
            maxp = sp["max_event"] if event else sp["max"]
            if sp.get("event_only"):
                return (f"💰 الدخول: **مجاني 🎉** • 🏆 {sp['prize'](mult)}\n"
                        f"🎪 تشتغل فقط وقت الفعاليات • `{cmd}` ({sp['min']}-{sp['max_event']} لاعبين)")
            if event:
                head = f"💰 الدخول: **مجاني 🎉** • 🏆 {sp['prize'](mult)}"
            else:
                head = (f"💰 الدخول: **{gc.money(sp['fee'])}** • ❌ لو خسرت: **−{gc.money(sp['fee'])}** • "
                        f"🏆 {sp['prize'](1)}")
            thread = "\n🧵 تنلعب داخل ثريد" if sp.get("multi") and not event else ""
            return f"{head}\n`{cmd}` ({sp['min']}-{maxp} لاعبين){thread}"
        gc.catalog(sp["key"], "event" if sp.get("event_only") else "group", sp["emoji"], sp["title"], value,
                   cmd=(sp["key"], sp["ar"]), desc=sp["desc"])


_register_catalog()


# ═══════════════════════════ بنك صح أو خطأ ═══════════════════════════
# (العبارة، هل هي صح؟)
TF_BANK = [
    ("الشمس نجم وليست كوكب.", True),
    ("القمر يدور حول الشمس مباشرة.", False),
    ("عاصمة أستراليا هي سيدني.", False),
    ("الذهب أثقل من الفضة.", True),
    ("عدد أيام شهر فبراير في السنة العادية 29 يوماً.", False),
    ("الحوت الأزرق من الثدييات.", True),
    ("نهر النيل يصب في البحر الأحمر.", False),
    ("الماء يتكون من الهيدروجين والأكسجين.", True),
    ("الخفاش من الطيور.", False),
    ("أكبر قارة في العالم هي آسيا.", True),
    ("كوكب الزهرة هو أقرب كوكب للشمس.", False),
    ("الإنسان البالغ عنده 32 سناً عادةً.", True),
    ("عاصمة كندا هي تورنتو.", False),
    ("العنكبوت من الحشرات.", False),
    ("البرق أسرع من الصوت.", True),
    ("اللغة الرسمية في البرازيل هي الإسبانية.", False),
    ("المريخ يُعرف بالكوكب الأحمر.", True),
    ("الأوكتوبس (الأخطبوط) له ثمانية أذرع.", True),
    ("الصين هي أكثر دولة في العالم مساحةً.", False),
    ("القلب البشري فيه أربع حجرات.", True),
    ("برج إيفل موجود في إيطاليا.", False),
    ("الكرة الأرضية تدور حول نفسها مرة كل 24 ساعة تقريباً.", True),
    ("الدلفين سمكة.", False),
    ("أطول نهر في العالم يُعد نهر النيل أو الأمازون حسب القياس.", True),
    ("النمل الأبيض (الأرضة) من أنواع النمل.", False),
    ("درجة تجمد الماء 0 درجة مئوية.", True),
    ("العملة الرسمية لبريطانيا هي اليورو.", False),
    ("الألماس مصنوع من الكربون.", True),
    ("الكنغر حيوان يعيش بشكل طبيعي في أفريقيا.", False),
    ("كوكب زحل له حلقات.", True),
    ("عدد لاعبي فريق كرة السلة داخل الملعب 6.", False),
    ("البطريق يقدر يطير.", False),
    ("أكبر محيط في العالم هو المحيط الهادئ.", True),
    ("الشوكولاتة تُصنع من حبوب الكاكاو.", True),
    ("تقع مدينة طوكيو في كوريا الجنوبية.", False),
    ("العسل لا يفسد بسهولة لو انحفظ صح.", True),
    ("الأسد يعيش غالباً في الغابات الاستوائية المطيرة.", False),
    ("الضوء يحتاج حوالي 8 دقائق ليصل من الشمس للأرض.", True),
    ("عدد الأضلاع في المثلث 4.", False),
    ("كأس العالم لكرة القدم يقام كل 4 سنوات.", True),
    ("الجمل يخزن الماء في سنامه.", False),
    ("القهوة تحتوي على الكافيين.", True),
    ("الفراشة تمر بمرحلة شرنقة قبل ما تصير فراشة.", True),
    ("مكة المكرمة في المنطقة الشرقية من السعودية.", False),
    ("عدد ساعات اليوم 24 ساعة.", True),
]


class TFView(discord.ui.View):
    def __init__(self, alive: set):
        super().__init__(timeout=TF_TIME + 5)
        self.alive = set(alive)
        self.answers: Dict[int, bool] = {}
        self.done = asyncio.Event()

    async def _answer(self, interaction: discord.Interaction, value: bool):
        if interaction.user.id not in self.alive:
            return await interaction.response.send_message("❌ أنت مو من اللاعبين الباقين.", ephemeral=True)
        if interaction.user.id in self.answers:
            return await interaction.response.send_message("ℹ️ جاوبت بالفعل، ما تقدر تغيّر.", ephemeral=True)
        self.answers[interaction.user.id] = value
        await interaction.response.send_message("✅ انسجل جوابك." , ephemeral=True)
        if len(self.answers) >= len(self.alive):
            self.done.set()

    @discord.ui.button(label="صح", style=discord.ButtonStyle.success, emoji="✅")
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, True)

    @discord.ui.button(label="خطأ", style=discord.ButtonStyle.danger, emoji="❌")
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._answer(interaction, False)


# ═══════════════════════════ سلسلة الكلمات ═══════════════════════════
START_LETTERS = "ابتجحدرسشعفقكلمنهوي"
_TASHKEEL = {chr(c) for c in range(0x064B, 0x0653)} | {"\u0670", "\u0640"}
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})


def norm_word(w: str) -> str:
    w = "".join(ch for ch in (w or "").strip().lower() if ch not in _TASHKEEL)
    return w.translate(_AR_MAP)


def valid_word(w: str) -> bool:
    return len(w) >= 2 and all(unicodedata.category(ch).startswith("L") for ch in w)


# ═══════════════════════════ المزاد ═══════════════════════════
# (الرمز، الاسم، أقل قيمة، أعلى قيمة) — القيمة الحقيقية تنضرب ×3 بالفعاليات
AUCTION_TIERS = [("🥉", "صندوق برونزي", 80, 200), ("🥈", "صندوق فضي", 200, 500), ("🥇", "صندوق ذهبي", 500, 1200)]


class AuctionView(discord.ui.View):
    STEPS = (50, 100, 250, 500)

    def __init__(self, session: gc.Session):
        super().__init__(timeout=AUCTION_TIME + AUCTION_MAX + 10)
        self.session = session
        self.bid = 0
        self.bidder: Optional[discord.Member] = None
        self.end = time.time() + AUCTION_TIME
        self.hard_end = time.time() + AUCTION_MAX
        self.message: Optional[discord.Message] = None
        self.title_line = ""
        self.lock = asyncio.Lock()
        for step in self.STEPS:
            b = discord.ui.Button(label=f"+{step}", style=discord.ButtonStyle.primary, emoji="🔨")
            b.callback = self._make_cb(step)
            self.add_item(b)

    def text(self) -> str:
        top = (f"🔝 أعلى مزايدة: **{gc.money(self.bid)}** من {self.bidder.mention}" if self.bidder
               else f"🔝 ما فيه مزايدة بعد (سعر البداية **{gc.money(AUCTION_START_BID)}**)")
        return f"{self.title_line}\n{top}\n⏳ ينتهي <t:{int(self.end)}:R>"

    def _make_cb(self, step: int):
        async def cb(interaction: discord.Interaction):
            u = interaction.user
            if u.id not in self.session.players:
                return await interaction.response.send_message("❌ أنت مو من المشاركين.", ephemeral=True)
            async with self.lock:
                if time.time() >= self.end:
                    return await interaction.response.send_message("⌛ انتهى المزاد على هذا الصندوق.", ephemeral=True)
                if self.bidder and self.bidder.id == u.id:
                    return await interaction.response.send_message("ℹ️ أنت أعلى مزايد بالفعل.", ephemeral=True)
                new = (self.bid + step) if self.bidder else (AUCTION_START_BID + step - self.STEPS[0])
                new = max(new, AUCTION_START_BID)
                if await gc.balance(self.session.guild_id, u.id) < new:
                    return await interaction.response.send_message(f"❌ رصيدك ما يكفي لمزايدة **{gc.money(new)}**.", ephemeral=True)
                self.bid, self.bidder = new, u
                self.end = min(self.hard_end, max(self.end, time.time() + AUCTION_EXTEND))
            await interaction.response.edit_message(content=self.text(), view=self)
        return cb


# ═══════════════════════════ الكراسي ═══════════════════════════
class ChairsView(discord.ui.View):
    def __init__(self, alive: List[int], chairs: int, msg_ref: Dict):
        super().__init__(timeout=15)
        self.alive = set(alive)
        self.chairs = chairs
        self.seated: Dict[int, float] = {}
        self.taken: Dict[int, int] = {}
        self.msg_ref = msg_ref                       # {"msg": discord.Message} لحساب الوقت
        self.done = asyncio.Event()
        self.lock = asyncio.Lock()
        for i in range(chairs):
            b = discord.ui.Button(label="🪑", style=discord.ButtonStyle.secondary, row=i // 5)
            b.callback = self._make_cb(i)
            self.add_item(b)

    def _make_cb(self, idx: int):
        async def cb(interaction: discord.Interaction):
            u = interaction.user
            if u.id not in self.alive:
                return await interaction.response.send_message("❌ أنت مو من اللاعبين الباقين.", ephemeral=True)
            async with self.lock:
                if u.id in self.seated:
                    return await interaction.response.send_message("ℹ️ أنت جالس بالفعل.", ephemeral=True)
                if idx in self.taken:
                    return await interaction.response.send_message("🐢 الكرسي انحجز! جرّب غيره.", ephemeral=True)
                msg = self.msg_ref.get("msg")
                t = gc.elapsed(interaction, msg) if msg else 0.0
                self.seated[u.id] = t
                self.taken[idx] = u.id
                btn = self.children[idx]
                btn.label = u.display_name[:18]
                btn.style = discord.ButtonStyle.success
                btn.disabled = True
                if len(self.seated) >= self.chairs:
                    self.done.set()
            await interaction.response.edit_message(view=self)
        return cb


# ═══════════════════════════ الكوج ═══════════════════════════
class PartyGames(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.runners = {"tf": self.run_tf, "chain": self.run_chain, "auction": self.run_auction, "chairs": self.run_chairs,
                        "math": self.run_math, "scramble": self.run_scramble, "guess": self.run_guess}

    async def cog_load(self):
        # نحمّل المعجم بالخلفية من تشغيل البوت، عشان أول لعبة سلسلة ما تتأخر
        self._preload = asyncio.create_task(arabic_dict.ensure())

    # ───────────── ✅❌ صح أو خطأ جماعي ─────────────
    async def run_tf(self, session: gc.Session, channel):
        alive = set(session.players)
        earned = {u: 0 for u in session.players}
        survived = {u: 0 for u in session.players}
        qs = random.sample(TF_BANK, k=min(TF_ROUNDS, len(TF_BANK)))
        for rnd, (q, ans) in enumerate(qs, 1):
            if len(alive) <= 1 and rnd > 1:
                break
            view = TFView(alive)
            msg = await channel.send(
                f"✅❌ **الجولة {rnd}/{TF_ROUNDS}** — الباقين: **{len(alive)}**\n# {q}\n⏳ {TF_TIME} ثانية — صح أو خطأ؟",
                view=view)
            try:
                await asyncio.wait_for(view.done.wait(), timeout=TF_TIME)
            except asyncio.TimeoutError:
                pass
            view.stop()
            for c in view.children:
                c.disabled = True
            correct = {u for u, a in view.answers.items() if a == ans}
            out = alive - correct
            verdict = "✅ **صح**" if ans else "❌ **خطأ**"
            if not correct:
                await msg.edit(content=f"✅❌ **الجولة {rnd}/{TF_ROUNDS}**\n# {q}\nالجواب: {verdict}", view=view)
                await channel.send("😅 الكل غلط أو ما جاوب! ما أحد يطلع في هذي الجولة، نكمل بنفس اللاعبين.")
            else:
                for u in correct:
                    survived[u] += 1
                    earned[u] += await gc.pay(session, u, TF_ROUND_PRIZE)
                alive = correct
                lines = [f"الجواب: {verdict}", f"✅ نجا: {' '.join(f'<@{u}>' for u in correct)} • 💰 +{gc.money(gc.prize_of(session, TF_ROUND_PRIZE))} لكل واحد"]
                if out:
                    lines.append(f"💀 طلع: {' '.join(f'<@{u}>' for u in out)}")
                await msg.edit(content=f"✅❌ **الجولة {rnd}/{TF_ROUNDS}**\n# {q}\n" + "\n".join(lines), view=view)
            await asyncio.sleep(2.5)
        # الجائزة الكبيرة للناجين
        share = gc.prize_of(session, TF_FINAL) // max(1, len(alive))
        for u in alive:
            await db.update_credits(session.guild_id, u, share, earn=True)
            earned[u] += share
        session.settled = True
        await gc.finish(channel, session, "✅❌ نتيجة صح أو خطأ", survived, earned, set(alive), unit="جولة نجاة",
                        footer_lines=[f"الناجين اقتسموا {gc.money(gc.prize_of(session, TF_FINAL))}"])

    # ───────────── 🔗 كلمة بآخر حرف ─────────────
    async def _wait_word(self, channel, uid: int, letter: str, used: set, timeout: float):
        end = time.monotonic() + timeout
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return None
            try:
                m = await self.bot.wait_for(
                    "message", timeout=remaining,
                    check=lambda m: m.channel.id == channel.id and m.author.id == uid and not m.author.bot)
            except asyncio.TimeoutError:
                return None
            w = norm_word(m.content)
            ok = " " not in w and valid_word(w) and w[0] == letter and w not in used
            if ok:
                ok = await arabic_dict.is_word(m.content)
            try:
                await m.add_reaction("✅" if ok else "❌")
            except discord.HTTPException:
                pass
            if ok:
                return w

    async def run_chain(self, session: gc.Session, channel):
        if not await arabic_dict.ensure():
            await channel.send("❌ المعجم العربي مو محمّل، فما أقدر أبدأ السلسلة. راجع `tools/fetch_arabic_dict.py`.")
            await gc.refund_entries(session)
            return
        order = list(session.players)
        random.shuffle(order)
        alive = order[:]
        words = {u: 0 for u in session.players}
        used: set = set()
        letter = random.choice(START_LETTERS)
        await channel.send(f"🔗 **تبدأ السلسلة!** الحرف الأول: # `{letter}`\nالترتيب: " + " ← ".join(f"<@{u}>" for u in alive),
                           allowed_mentions=discord.AllowedMentions.none())
        turn = 0
        while len(alive) > 1:
            uid = alive[turn % len(alive)]
            limit = max(8, 20 - len(used) // 3)
            await channel.send(f"👉 دور <@{uid}> — اكتب كلمة تبدأ بحرف **{letter}** ⏳ {limit} ثانية",
                               allowed_mentions=discord.AllowedMentions.none())
            w = await self._wait_word(channel, uid, letter, used, limit)
            if w is None:
                alive.remove(uid)
                await channel.send(f"💀 <@{uid}> طلع! (باقي {len(alive)})", allowed_mentions=discord.AllowedMentions.none())
                if turn >= len(alive) and alive:       # نحافظ على الدور الصحيح بعد الإزالة
                    turn = turn % len(alive)
                continue
            used.add(w)
            words[uid] += 1
            letter = w[-1]
            turn += 1
        winner = alive[0]
        amt = await gc.pay(session, winner, CHAIN_PRIZE)
        session.settled = True
        await gc.finish(channel, session, "🔗 نتيجة كلمة بآخر حرف", words, {winner: amt}, {winner}, unit="كلمة",
                        footer_lines=[f"الفائز: {session.players[winner].display_name}"])

    # ───────────── 🔨 المزاد (فعاليات) ─────────────
    async def run_auction(self, session: gc.Session, channel):
        wins = {u: 0 for u in session.players}
        net = {u: 0 for u in session.players}
        tiers = random.choices(AUCTION_TIERS, weights=[5, 3, 2], k=AUCTION_ITEMS)
        for n, (icon, name, lo, hi) in enumerate(tiers, 1):
            base = random.randint(lo // 10, hi // 10) * 10
            value = gc.prize_of(session, base)
            view = AuctionView(session)
            view.title_line = (f"🔨 **المزاد {n}/{AUCTION_ITEMS}** — {icon} **{name}**\n"
                               f"💎 القيمة الحقيقية مخفية (بين {gc.money(gc.prize_of(session, lo))} و {gc.money(gc.prize_of(session, hi))})")
            view.message = await channel.send(view.text(), view=view)
            while time.time() < view.end:
                await asyncio.sleep(0.5)
            view.stop()
            for c in view.children:
                c.disabled = True
            async with view.lock:
                winner, bid = view.bidder, view.bid
            if winner is None:
                await view.message.edit(content=f"{view.title_line}\n🚫 ما أحد زايد، الصندوق راح.", view=view)
                continue
            if not await db.spend_credits(session.guild_id, winner.id, bid):
                await view.message.edit(content=f"{view.title_line}\n❌ {winner.mention} رصيده ما يكفي وقت الدفع، الصندوق ألغي.", view=view)
                continue
            await db.update_credits(session.guild_id, winner.id, value, earn=True)
            wins[winner.id] += 1
            net[winner.id] += value - bid
            diff = value - bid
            verdict = f"🤑 ربح **+{gc.money(diff)}**" if diff > 0 else (f"😬 خسر **−{gc.money(-diff)}**" if diff < 0 else "😐 تعادل")
            await view.message.edit(
                content=f"{view.title_line}\n🔨 **انباع!** {winner.mention} بـ **{gc.money(bid)}**\n"
                        f"🎁 القيمة الحقيقية كانت **{gc.money(value)}** — {verdict}", view=view)
            await asyncio.sleep(3)
        session.settled = True
        best = max(net.values()) if net else 0
        winners = {u for u, v in net.items() if v == best and best > 0}
        await gc.finish(channel, session, "🔨 نتيجة المزاد", wins, {u: max(0, v) for u, v in net.items()}, winners,
                        unit="صندوق", footer_lines=["💰 الرقم = صافي الربح من الصناديق"])

    # ───────────── 🪑 الكراسي (فعاليات) ─────────────
    async def run_chairs(self, session: gc.Session, channel):
        alive = list(session.players)
        rounds = {u: 0 for u in session.players}
        out_order: List[int] = []
        rnd = 0
        while len(alive) > 1:
            rnd += 1
            chairs = len(alive) - 1
            await channel.send(f"🎵 **الجولة {rnd}** — الموسيقى شغالة! اللاعبين **{len(alive)}** • الكراسي **{chairs}**\nجهزوا… 🎶🎶🎶")
            await asyncio.sleep(random.uniform(4.0, 10.0))
            ref: Dict = {}
            view = ChairsView(alive, chairs, ref)
            msg = await channel.send("🛑 **وقفت الموسيقى! اجلس بسرعة!**", view=view)
            ref["msg"] = msg
            try:
                await asyncio.wait_for(view.done.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass
            view.stop()
            for c in view.children:
                c.disabled = True
            seated = dict(view.seated)
            if not seated:
                await msg.edit(content="🛑 ما أحد جلس! نعيد الجولة.", view=view)
                continue
            out = [u for u in alive if u not in seated]
            for u in seated:
                rounds[u] += 1
            order = sorted(seated.items(), key=lambda kv: kv[1])
            times = " • ".join(f"{session.players[u].display_name} {gc.fmt_time(t)}" for u, t in order[:3])
            if out:
                out_order.extend(out)
            await msg.edit(content=f"🛑 انتهت الجولة {rnd}\n⚡ الأسرع: {times}\n💀 طلع: "
                                   + (" ".join(f"<@{u}>" for u in out) if out else "—"), view=view)
            alive = [u for u in alive if u in seated]
            await asyncio.sleep(2.5)
        winner = alive[0]
        podium = [winner] + list(reversed(out_order))[:2]
        earned = {}
        for i, u in enumerate(podium):
            earned[u] = await gc.pay(session, u, CHAIRS_PRIZES[i])
        session.settled = True
        await gc.finish(channel, session, "🪑 نتيجة الكراسي", rounds, earned, {winner}, unit="جولة نجاة",
                        footer_lines=["🥇🥈🥉 جوائز للأوائل"])

    # ───────────── 🧮 🔤 🎯 ألعاب السرعة ─────────────
    async def _first(self, session, channel, check, timeout):
        try:
            return await self.bot.wait_for("message", timeout=timeout, check=lambda m: (
                m.channel.id == channel.id and m.author.id in session.players and check(m.content.strip())))
        except asyncio.TimeoutError:
            return None

    async def _winners(self, session, channel, points, title):
        best = max(points.values(), default=0)
        winners = {u for u, v in points.items() if best and v == best}
        earned = {}
        if not winners:
            await gc.refund_entries(session)
        for u in winners:
            earned[u] = await gc.pay(session, u, QUIZ_PRIZE // len(winners))
        session.settled = True
        await gc.finish(channel, session, title, points, earned, winners, unit="نقطة", footer_lines=[])

    async def _quiz(self, session, channel, make, title):
        points = {u: 0 for u in session.players}
        for n in range(1, QUIZ_ROUNDS + 1):
            question, answer = make()
            await channel.send(f"**{n}/{QUIZ_ROUNDS}** {question} ⏳ {QUIZ_TIME} ثانية")
            m = await self._first(session, channel, lambda t: norm_word(t) == norm_word(answer), QUIZ_TIME)
            if m:
                points[m.author.id] += 1
                await channel.send(f"✅ {m.author.mention} أصاب!", allowed_mentions=discord.AllowedMentions.none())
            else:
                await channel.send(f"⌛ الجواب: **{answer}**")
            await asyncio.sleep(2)
        await self._winners(session, channel, points, title)

    async def run_math(self, session: gc.Session, channel):
        def make():
            a, b, op = random.randint(3, 30), random.randint(2, 12), random.choice("+-×")
            return f"🧮 `{a} {op} {b}` = ؟", str({"+": a + b, "-": a - b, "×": a * b}[op])
        await self._quiz(session, channel, make, "🧮 نتيجة الحساب السريع")

    async def run_scramble(self, session: gc.Session, channel):
        words = random.sample(WORDS, QUIZ_ROUNDS)

        def make():
            w = words.pop()
            letters = list(w)
            while "".join(letters) == w:
                random.shuffle(letters)
            return f"🔤 رتّب: **{' '.join(letters)}**", w
        await self._quiz(session, channel, make, "🔤 نتيجة ترتيب الحروف")

    async def run_guess(self, session: gc.Session, channel):
        secret, points = random.randint(1, 100), {u: 0 for u in session.players}
        await channel.send("🎯 اخترت رقم من **1** إلى **100**، ابدأوا التخمين! (دقيقتين)")
        end = time.monotonic() + 120
        while time.monotonic() < end:
            m = await self._first(session, channel, lambda t: t.isdecimal() and len(t) <= 3, end - time.monotonic())
            if not m:
                break
            n = int(m.content.strip())
            if n == secret:
                points[m.author.id] = 1
                break
            await m.add_reaction("⬆️" if n < secret else "⬇️")
        await channel.send(f"الرقم كان **{secret}**")
        await self._winners(session, channel, points, "🎯 نتيجة خمّن الرقم")

    # ───────────── الأوامر ─────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        content = message.content.strip()
        if content[:2].lower() != "z.":
            return
        parts = content[2:].split()
        if not parts:
            return
        key = ALIAS_TO_KEY.get(parts[0].lower())
        if key:
            await gc.launch(message, SPECS[key], self.runners[key])


async def setup(bot):
    await bot.add_cog(PartyGames(bot))
