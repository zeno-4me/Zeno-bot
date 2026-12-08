"""
ألعاب الثريد (تنلعب داخل Thread من رسالة البوت، الكل يشوفه وبس المشاركين يتكلمون):
    Z.roulette  ← 🔫 الروليت الروسي (لاعبين اثنين)
    Z.outsider  ← 🕵️ من برا السالفة؟
    Z.mafia     ← 🔪 مافيا
الثريد يحذف رسائل أي أحد مو مشارك (واللي يموت/يطلع من اللعبة ينكتم).
يحتاج البوت صلاحيات: إنشاء ثريدات عامة + إرسال رسائل بالثريدات + إدارة الرسائل (+ إدارة الثريدات لقفلها بالنهاية).
"""
import asyncio
import random
import time
from collections import Counter
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

import discord
from discord.ext import commands

try:
    from cogs import game_core as gc
except ImportError:
    import game_core as gc

# ═══════════════════════════ الثوابت ═══════════════════════════
ROULETTE_WIN, ROULETTE_CHAMBERS, ROULETTE_TURN_TIME = 190, 6, 30
OUT_TEAM, OUT_SOLO = 120, 250                  # من برا السالفة: لكل واحد من الفريق / للدخيل
OUT_READ, OUT_DISCUSS, OUT_VOTE, OUT_GUESS = 40, 150, 45, 30
MAFIA_CITY, MAFIA_TEAM = 140, 220               # لكل لاعب بالفريق الفائز
MAFIA_NIGHT, MAFIA_DAY, MAFIA_VOTE, MAFIA_MAX_ROUNDS = 40, 60, 40, 8

SPECS = {
    "roulette": dict(
        key="roulette", ar="الروليت", title="الروليت الروسي", emoji="🔫", fee=100, min=2, max=2, max_event=2,
        thread=True, auto_full=True,
        aliases={"roulette", "روليت", "الروليت", "روليت_روسي", "الروليت_الروسي"},
        desc=(f"لاعبين اثنين ومسدس بـ{ROULETTE_CHAMBERS} خانات وفيه رصاصة وحدة.\n"
              "كل دور تختار: 🔫 **أطلق على نفسك** (لو نجوت يرجع لك الدور) أو 🎯 **أطلق على خصمك** (لو نجا ياخذ الدور).\n"
              "اللي تجيه الرصاصة يخسر."),
        prize=lambda m: f"{gc.money(ROULETTE_WIN * m)} للناجي"),
    "outsider": dict(
        key="outsider", ar="برا", title="من برا السالفة؟", emoji="🕵️", fee=60, min=3, max=10, max_event=20, thread=True,
        aliases={"outsider", "برا", "برا_السالفة", "من_برا_السالفة", "السالفة", "spy"},
        desc=("الكل يعرف الكلمة السرية إلا واحد (**برا السالفة**) يعرف التصنيف بس. "
              "تناقشون وتوصفون الكلمة بدون ما تقولونها صريحة، وبعدين تصوتون على اللي تشكون فيه.\n"
              "الدخيل لو انكشف يقدر ينقذ نفسه بتخمين الكلمة!"),
        prize=lambda m: f"{gc.money(OUT_TEAM * m)} لكل واحد من الفريق لو كشفوه • {gc.money(OUT_SOLO * m)} للدخيل لو نجا"),
    "mafia": dict(
        key="mafia", ar="مافيا", title="مافيا", emoji="🔪", fee=80, min=5, max=12, max_event=20, thread=True,
        aliases={"mafia", "مافيا"},
        desc=("🔪 المافيا تقتل بالليل، 🩺 الدكتور ينقذ، 🔍 المحقق يكشف، والباقي مواطنين.\n"
              "بالنهار تناقشون وتصوتون على من تشكون فيه. المواطنين يفوزون لو انكشفت كل المافيا، "
              "والمافيا تفوز لو صاروا بعدد المواطنين أو أكثر."),
        prize=lambda m: f"{gc.money(MAFIA_CITY * m)} لكل مواطن فائز • {gc.money(MAFIA_TEAM * m)} لكل مافيا فائز"),
}
ALIAS_TO_KEY = {a: k for k, sp in SPECS.items() for a in sp["aliases"]}


def _register_catalog():
    for sp in SPECS.values():
        cmd = f"Z.{sp['key']}"

        def value(event, mult, sp=sp, cmd=cmd):
            maxp = sp["max_event"] if event else sp["max"]
            if event:
                head = f"💰 الدخول: **مجاني 🎉** • 🏆 {sp['prize'](mult)}"
            else:
                head = (f"💰 الدخول: **{gc.money(sp['fee'])}** • ❌ لو خسرت: **−{gc.money(sp['fee'])}** • "
                        f"🏆 {sp['prize'](1)}")
            players = f"{sp['min']} لاعبين" if sp["min"] == maxp else f"{sp['min']}-{maxp} لاعبين"
            return f"{head}\n🧵 تنلعب داخل ثريد • `{cmd}` ({players})"
        gc.catalog(sp["key"], "group", sp["emoji"], sp["title"], value, cmd=(sp["key"], sp["ar"]), desc=sp["desc"])


_register_catalog()


def norm_text(t: str) -> str:
    t = " ".join((t or "").split()).lower()
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        t = t.replace(a, b)
    return t


def mentions(ids) -> str:
    return " ".join(f"<@{u}>" for u in ids)


NO_PING = discord.AllowedMentions.none()


# ═══════════════════════════ أدوات واجهة مشتركة ═══════════════════════════
class PickView(discord.ui.View):
    """قائمة اختيار لاعب. on_pick(interaction, uid) هي اللي ترد على التفاعل."""

    def __init__(self, options: List[Tuple[str, int]], on_pick: Callable[[discord.Interaction, int], Awaitable],
                 placeholder: str = "اختر لاعب", timeout: float = 60):
        super().__init__(timeout=timeout)
        self.on_pick = on_pick
        sel = discord.ui.Select(placeholder=placeholder, min_values=1, max_values=1,
                                options=[discord.SelectOption(label=name[:100], value=str(uid)) for name, uid in options[:25]])
        sel.callback = self._cb
        self.add_item(sel)

    async def _cb(self, interaction: discord.Interaction):
        await self.on_pick(interaction, int(self.children[0].values[0]))


class OneButtonView(discord.ui.View):
    def __init__(self, label: str, emoji: str, handler: Callable[[discord.Interaction], Awaitable], timeout: float = 600,
                 style=discord.ButtonStyle.primary):
        super().__init__(timeout=timeout)
        b = discord.ui.Button(label=label, emoji=emoji, style=style)
        b.callback = handler
        self.add_item(b)


# ═══════════════════════════ الروليت الروسي ═══════════════════════════
class RouletteView(discord.ui.View):
    def __init__(self, player_id: int):
        super().__init__(timeout=ROULETTE_TURN_TIME + 5)
        self.player_id = player_id
        self.fut: asyncio.Future = asyncio.get_running_loop().create_future()

    async def _choose(self, interaction: discord.Interaction, choice: str):
        if interaction.user.id != self.player_id:
            return await interaction.response.send_message("⏳ مو دورك.", ephemeral=True)
        if self.fut.done():
            return await interaction.response.send_message("ℹ️ اخترت بالفعل.", ephemeral=True)
        self.fut.set_result(choice)
        await interaction.response.defer()

    @discord.ui.button(label="أطلق على نفسي", style=discord.ButtonStyle.danger, emoji="🔫")
    async def me(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._choose(interaction, "self")

    @discord.ui.button(label="أطلق على خصمي", style=discord.ButtonStyle.primary, emoji="🎯")
    async def foe(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._choose(interaction, "foe")


# ═══════════════════════════ من برا السالفة؟ — بنك الكلمات ═══════════════════════════
OUTSIDER_BANK = {
    "🍽️ أكل": ["كبسة", "شاورما", "بيتزا", "برجر", "مندي", "سوشي", "فلافل", "حمص", "كنافة", "مطبق"],
    "📍 أماكن": ["مطار", "مستشفى", "مدرسة", "سوق", "حديقة", "شاطئ", "مسجد", "ملعب", "مكتبة", "فندق"],
    "🐾 حيوانات": ["أسد", "جمل", "صقر", "حصان", "قطة", "دلفين", "نمر", "فيل", "ثعلب", "أرنب"],
    "🚗 مواصلات": ["طيارة", "قطار", "دباب", "سفينة", "باص", "دراجة", "تاكسي", "هليكوبتر", "مترو", "شاحنة"],
    "💼 مهن": ["طبيب", "معلم", "طيار", "طباخ", "شرطي", "مهندس", "نجار", "حلاق", "محامي", "صحفي"],
    "⚽ رياضة": ["كرة قدم", "سباحة", "تنس", "ملاكمة", "جري", "سلة", "غوص", "فروسية", "بلياردو", "شطرنج"],
    "📱 أشياء": ["جوال", "مفتاح", "نظارة", "ساعة", "مظلة", "شاحن", "مرآة", "كاميرا", "حقيبة", "قلم"],
    "🌍 دول": ["السعودية", "اليابان", "مصر", "البرازيل", "تركيا", "فرنسا", "الهند", "المغرب", "كندا", "إيطاليا"],
}


# ═══════════════════════════ مافيا — أدوار ═══════════════════════════
ROLE_NAMES = {"mafia": "🔪 مافيا", "doctor": "🩺 دكتور", "detective": "🔍 محقق", "citizen": "🧑 مواطن"}


def mafia_count(n: int) -> int:
    return 1 if n <= 6 else 2 if n <= 10 else 3


class ThreadGames(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.runners = {"roulette": self.run_roulette, "outsider": self.run_outsider, "mafia": self.run_mafia}
        self._warned = set()

    # ───────────── حارس الثريد ─────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        if isinstance(message.channel, discord.Thread):
            ok = gc.thread_may_speak(message.channel.id, message.author.id)
            if ok is False:
                try:
                    await message.delete()
                except discord.Forbidden:
                    if message.channel.id not in self._warned:
                        self._warned.add(message.channel.id)
                        try:
                            await message.channel.send("⚠️ أحتاج صلاحية **إدارة الرسائل** عشان أحذف رسائل غير المشاركين.")
                        except discord.HTTPException:
                            pass
                except discord.HTTPException:
                    pass
            return
        content = message.content.strip()
        if content[:2].lower() != "z.":
            return
        parts = content[2:].split()
        if not parts:
            return
        key = ALIAS_TO_KEY.get(parts[0].lower())
        if key:
            await gc.launch(message, SPECS[key], self.runners[key], wait=60)

    # ───────────── 🔫 الروليت الروسي ─────────────
    async def run_roulette(self, session: gc.Session, channel):
        ids = list(session.players)
        random.shuffle(ids)
        cur, other = ids[0], ids[1]
        bullet, pos = random.randrange(ROULETTE_CHAMBERS), 0
        await channel.send(
            f"🔫 مسدس بـ**{ROULETTE_CHAMBERS}** خانات وفيه **رصاصة وحدة**، واللفّة عشوائية.\n"
            f"البداية لـ <@{cur}> 🎲\n"
            "🔫 **على نفسك**: لو نجوت يرجع لك الدور • 🎯 **على خصمك**: لو نجا ياخذ الدور", allowed_mentions=NO_PING)
        winner = loser = None
        while winner is None:
            left = ROULETTE_CHAMBERS - pos
            view = RouletteView(cur)
            msg = await channel.send(
                f"🎯 دور <@{cur}> — الخانة **{pos + 1}/{ROULETTE_CHAMBERS}** • احتمال الرصاصة: **{100 // left}%**\n"
                f"⏳ {ROULETTE_TURN_TIME} ثانية", view=view, allowed_mentions=NO_PING)
            try:
                choice = await asyncio.wait_for(view.fut, timeout=ROULETTE_TURN_TIME)
            except asyncio.TimeoutError:
                choice = "self"
                await channel.send(f"⌛ <@{cur}> تأخر، المسدس انطلق على نفسه!", allowed_mentions=NO_PING)
            view.stop()
            for c in view.children:
                c.disabled = True
            try:
                await msg.edit(view=view)
            except discord.HTTPException:
                pass
            fired = (pos == bullet)
            pos += 1
            await channel.send("🔫 ... *تك* ...")
            await asyncio.sleep(1.5)
            if choice == "self":
                if fired:
                    winner, loser = other, cur
                else:
                    await channel.send(f"😮‍💨 <@{cur}> نجا (فاضية)! الدور يرجع له.", allowed_mentions=NO_PING)
            else:
                if fired:
                    winner, loser = cur, other
                else:
                    await channel.send(f"😮‍💨 <@{other}> نجا (فاضية)! الدور له.", allowed_mentions=NO_PING)
                    cur, other = other, cur
            await asyncio.sleep(1)
        session.muted.add(loser)
        await channel.send(f"💥 **بوووم!** الرصاصة جت على <@{loser}> 💀", allowed_mentions=NO_PING)
        amt = await gc.pay(session, winner, ROULETTE_WIN)
        session.settled = True
        await gc.finish(channel, session, "🔫 نتيجة الروليت الروسي", {winner: 1, loser: 0}, {winner: amt}, {winner}, unit="فوز")
        return f"🔫 **الروليت الروسي:** فاز <@{winner}> وخسر <@{loser}> 💥"

    # ───────────── 🕵️ من برا السالفة؟ ─────────────
    async def run_outsider(self, session: gc.Session, channel):
        ids = list(session.players)
        outsider = random.choice(ids)
        cat, words = random.choice(list(OUTSIDER_BANK.items()))
        word = random.choice(words)
        seen = set()
        all_seen = asyncio.Event()

        async def show_role(interaction: discord.Interaction):
            if interaction.user.id not in session.players:
                return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
            if interaction.user.id == outsider:
                txt = f"🕵️ أنت **برا السالفة**!\nالتصنيف: **{cat}**\nما تعرف الكلمة، حاول تتخفى وتفهمها من كلامهم."
            else:
                txt = f"📍 التصنيف: **{cat}**\n🔑 الكلمة السرية: **{word}**\nوصفها بدون ما تقولها صريحة، ولا تفضح نفسك للدخيل!"
            seen.add(interaction.user.id)
            if len(seen) >= len(session.players):
                all_seen.set()
            await interaction.response.send_message(txt, ephemeral=True)

        rv = OneButtonView("اعرف دورك", "🎭", show_role, timeout=OUT_READ + 30)
        await channel.send(f"🕵️ **من برا السالفة؟** — التصنيف: **{cat}**\nواحد منكم **برا السالفة**! اضغط الزر تشوف دورك (سري) 👇\n"
                           f"⏳ {OUT_READ} ثانية", view=rv)
        try:
            await asyncio.wait_for(all_seen.wait(), timeout=OUT_READ)
        except asyncio.TimeoutError:
            pass
        end_ts = int(time.time()) + OUT_DISCUSS
        await channel.send(f"💬 **بدأ النقاش!** كل واحد يوصف الكلمة بجملة أو سؤال، ولا تقولونها صريحة.\n"
                           f"⏳ التصويت يبدأ <t:{end_ts}:R>")
        await asyncio.sleep(OUT_DISCUSS)

        votes: Dict[int, int] = {}
        voted_all = asyncio.Event()

        async def on_vote(interaction: discord.Interaction, target: int):
            u = interaction.user.id
            if u not in session.players:
                return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
            if target == u:
                return await interaction.response.send_message("❌ ما تقدر تصوت لنفسك.", ephemeral=True)
            votes[u] = target
            if len(votes) >= len(session.players):
                voted_all.set()
            await interaction.response.send_message(f"🗳️ صوتك على **{session.players[target].display_name}** (تقدر تغيّره).", ephemeral=True)

        pv = PickView([(m.display_name, uid) for uid, m in session.players.items()], on_vote,
                      placeholder="مين برا السالفة؟", timeout=OUT_VOTE + 5)
        await channel.send(f"🗳️ **وقت التصويت!** مين برا السالفة؟ ⏳ {OUT_VOTE} ثانية", view=pv)
        try:
            await asyncio.wait_for(voted_all.wait(), timeout=OUT_VOTE)
        except asyncio.TimeoutError:
            pass
        pv.stop()

        tally = Counter(votes.values())
        accused = None
        if tally:
            top = max(tally.values())
            leaders = [u for u, c in tally.items() if c == top]
            accused = leaders[0] if len(leaders) == 1 else None
        board = " • ".join(f"{session.players[u].display_name}: {c}" for u, c in tally.most_common()) or "ما أحد صوت"
        await channel.send(f"📊 النتيجة: {board}")

        outsider_wins = True
        reason = ""
        if accused is None:
            reason = "تعادلت الأصوات أو ما صوتوا، والدخيل نجا! 😎"
        elif accused != outsider:
            reason = f"اتهموا <@{accused}> وهو بريء! الدخيل نجا 😎"
        else:
            guess_fut: asyncio.Future = asyncio.get_running_loop().create_future()

            class GuessModal(discord.ui.Modal, title="خمّن الكلمة السرية"):
                answer = discord.ui.TextInput(label="الكلمة", max_length=40)

                async def on_submit(self, interaction: discord.Interaction):
                    if not guess_fut.done():
                        guess_fut.set_result(str(self.answer.value))
                    await interaction.response.send_message("✅ انسجل تخمينك.", ephemeral=True)

            async def open_modal(interaction: discord.Interaction):
                if interaction.user.id != outsider:
                    return await interaction.response.send_message("❌ هذا الزر للدخيل بس.", ephemeral=True)
                await interaction.response.send_modal(GuessModal())

            gv = OneButtonView("خمّن الكلمة", "🕵️", open_modal, timeout=OUT_GUESS + 5, style=discord.ButtonStyle.danger)
            await channel.send(f"🎯 كشفوك يا <@{outsider}>! عندك فرصة أخيرة: خمّن الكلمة السرية وتنقذ نفسك ⏳ {OUT_GUESS} ثانية",
                               view=gv, allowed_mentions=NO_PING)
            try:
                guess = await asyncio.wait_for(guess_fut, timeout=OUT_GUESS)
            except asyncio.TimeoutError:
                guess = None
            gv.stop()
            if guess and norm_text(guess) == norm_text(word):
                reason = f"الدخيل انكشف لكنه خمّن الكلمة (**{word}**) صح! 🤯"
            else:
                outsider_wins = False
                reason = "انكشف الدخيل وما عرف الكلمة! 🎉"

        earned: Dict[int, int] = {}
        if outsider_wins:
            earned[outsider] = await gc.pay(session, outsider, OUT_SOLO)
            winners = {outsider}
        else:
            winners = set(ids) - {outsider}
            for u in winners:
                earned[u] = await gc.pay(session, u, OUT_TEAM)
        session.settled = True
        await channel.send(f"🎭 الدخيل كان <@{outsider}> • الكلمة: **{word}**\n{reason}", allowed_mentions=NO_PING)
        await gc.finish(channel, session, "🕵️ نتيجة من برا السالفة؟", {u: (1 if u in winners else 0) for u in ids},
                        earned, winners, unit="فوز")
        side = f"الدخيل <@{outsider}>" if outsider_wins else "الفريق"
        return f"🕵️ **من برا السالفة؟** انتهت — الفائز: {side} (الكلمة **{word}**)"

    # ───────────── 🔪 مافيا ─────────────
    async def run_mafia(self, session: gc.Session, channel):
        ids = list(session.players)
        random.shuffle(ids)
        n = len(ids)
        roles: Dict[int, str] = {u: "citizen" for u in ids}
        for u in ids[:mafia_count(n)]:
            roles[u] = "mafia"
        roles[ids[mafia_count(n)]] = "doctor"
        roles[ids[mafia_count(n) + 1]] = "detective"
        mafia_ids = [u for u in ids if roles[u] == "mafia"]
        alive = set(ids)

        def name(u):
            return session.players[u].display_name

        async def show_role(interaction: discord.Interaction):
            u = interaction.user.id
            if u not in roles:
                return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
            r = roles[u]
            txt = f"دورك: **{ROLE_NAMES[r]}**"
            if r == "mafia":
                mates = [name(x) for x in mafia_ids if x != u]
                txt += "\nتقتل بالليل. " + (f"زملاءك: **{'، '.join(mates)}**" if mates else "أنت المافيا الوحيد!")
            elif r == "doctor":
                txt += "\nكل ليلة تختار واحد تنقذه من القتل (حتى نفسك)."
            elif r == "detective":
                txt += "\nكل ليلة تكشف واحد: مافيا ولا بريء؟"
            else:
                txt += "\nبالنهار ناقش وصوّت عشان تكشف المافيا."
            await interaction.response.send_message(txt, ephemeral=True)

        counts = f"🔪 مافيا: **{len(mafia_ids)}** • 🩺 دكتور: **1** • 🔍 محقق: **1** • 🧑 مواطنين: **{n - len(mafia_ids) - 2}**"
        await channel.send(f"🔪 **مافيا!** — {counts}\nاضغط الزر تشوف دورك (سري) 👇",
                           view=OneButtonView("دوري", "🎭", show_role, timeout=1800))
        await asyncio.sleep(20)

        def win_check() -> Optional[str]:
            m = sum(1 for u in alive if roles[u] == "mafia")
            if m == 0:
                return "citizens"
            if m >= len(alive) - m:
                return "mafia"
            return None

        def kill(u: int):
            alive.discard(u)
            session.muted.add(u)

        result = None
        for rnd in range(1, MAFIA_MAX_ROUNDS + 1):
            # ───── الليل ─────
            await channel.send(f"🌙 **الليل {rnd}** — الكل نايم… اللي له دور يضغط الزر ⏳ {MAFIA_NIGHT} ثانية")
            mafia_votes: Dict[int, int] = {}
            state = {"protect": None, "acted": set()}
            specials = {u for u in alive if roles[u] in ("mafia", "doctor", "detective")}
            night_done = asyncio.Event()

            def mark(u):
                state["acted"].add(u)
                if specials <= state["acted"]:
                    night_done.set()

            async def night_action(interaction: discord.Interaction):
                u = interaction.user.id
                if u not in roles:
                    return await interaction.response.send_message("❌ أنت مو من اللاعبين.", ephemeral=True)
                if u not in alive:
                    return await interaction.response.send_message("💀 أنت ميت.", ephemeral=True)
                r = roles[u]
                if r == "citizen":
                    return await interaction.response.send_message("😴 أنت مواطن عادي، نام لين الصبح.", ephemeral=True)

                async def on_pick(i2: discord.Interaction, target: int):
                    if u in state["acted"] and r != "mafia":
                        return await i2.response.edit_message(content="ℹ️ استخدمت قدرتك هالليلة.", view=None)
                    if r == "mafia":
                        mafia_votes[u] = target
                        mark(u)
                        return await i2.response.edit_message(content=f"🔪 اخترت **{name(target)}**.", view=None)
                    if r == "doctor":
                        state["protect"] = target
                        mark(u)
                        return await i2.response.edit_message(content=f"🩺 راح تحمي **{name(target)}**.", view=None)
                    mark(u)
                    verdict = "🔪 **مافيا**!" if roles[target] == "mafia" else "😇 **بريء**."
                    await i2.response.edit_message(content=f"🔍 **{name(target)}**: {verdict}", view=None)

                if r == "mafia":
                    opts = [(name(x), x) for x in alive if roles[x] != "mafia"]
                    ph = "مين تقتل؟"
                elif r == "doctor":
                    opts = [(name(x), x) for x in alive]
                    ph = "مين تحمي؟"
                else:
                    opts = [(name(x), x) for x in alive if x != u]
                    ph = "مين تكشف؟"
                await interaction.response.send_message(f"{ROLE_NAMES[r]} — اختر:", ephemeral=True,
                                                        view=PickView(opts, on_pick, placeholder=ph, timeout=MAFIA_NIGHT))

            nv = OneButtonView("تصرّف بالليل", "🌙", night_action, timeout=MAFIA_NIGHT + 10)
            nmsg = await channel.send("🌙 اضغط الزر (الكل يضغط عشان ما ينعرف مين له دور).", view=nv)
            try:
                await asyncio.wait_for(night_done.wait(), timeout=MAFIA_NIGHT)
            except asyncio.TimeoutError:
                pass
            nv.stop()
            try:
                await nmsg.edit(view=None)
            except discord.HTTPException:
                pass

            victim = None
            if mafia_votes:
                c = Counter(mafia_votes.values())
                top = max(c.values())
                victim = random.choice([u for u, k in c.items() if k == top])
            if victim is None:
                await channel.send("☀️ **الصباح** — الليلة عدّت بسلام، ما أحد انقتل.")
            elif victim == state["protect"]:
                await channel.send("☀️ **الصباح** — المافيا حاولت تقتل أحد لكن الدكتور أنقذه! 🩺")
            else:
                kill(victim)
                await channel.send(f"☀️ **الصباح** — انقتل <@{victim}> 💀 وكان **{ROLE_NAMES[roles[victim]]}**",
                                   allowed_mentions=NO_PING)
            result = win_check()
            if result:
                break

            # ───── النهار ─────
            end_ts = int(time.time()) + MAFIA_DAY
            await channel.send(f"🗣️ **النهار {rnd}** — الباقين: {mentions(alive)}\n"
                               f"ناقشوا مين المافيا! التصويت يبدأ <t:{end_ts}:R>", allowed_mentions=NO_PING)
            await asyncio.sleep(MAFIA_DAY)

            votes: Dict[int, int] = {}
            voted_all = asyncio.Event()

            async def on_vote(interaction: discord.Interaction, target: int):
                u = interaction.user.id
                if u not in alive:
                    return await interaction.response.send_message("❌ بس الأحياء يصوتون.", ephemeral=True)
                if target == u:
                    return await interaction.response.send_message("❌ ما تقدر تصوت لنفسك.", ephemeral=True)
                votes[u] = target
                if len(votes) >= len(alive):
                    voted_all.set()
                await interaction.response.send_message(f"🗳️ صوتك على **{name(target)}** (تقدر تغيّره).", ephemeral=True)

            pv = PickView([(name(x), x) for x in alive], on_vote, placeholder="مين تشك فيه؟", timeout=MAFIA_VOTE + 5)
            await channel.send(f"🗳️ **التصويت!** مين تعدمونه؟ ⏳ {MAFIA_VOTE} ثانية", view=pv)
            try:
                await asyncio.wait_for(voted_all.wait(), timeout=MAFIA_VOTE)
            except asyncio.TimeoutError:
                pass
            pv.stop()
            tally = Counter(votes.values())
            out = None
            if tally:
                top = max(tally.values())
                leaders = [u for u, c in tally.items() if c == top]
                out = leaders[0] if len(leaders) == 1 else None
            if out is None:
                await channel.send("⚖️ تعادلت الأصوات أو ما صوتوا، ما أحد انعدم.")
            else:
                kill(out)
                await channel.send(f"⚖️ انعدم <@{out}> بـ**{tally[out]}** أصوات 💀 وكان **{ROLE_NAMES[roles[out]]}**",
                                   allowed_mentions=NO_PING)
            result = win_check()
            if result:
                break
            await asyncio.sleep(2)

        if result is None:
            result = "mafia"          # انتهت الجولات والمواطنين ما كشفوهم
            await channel.send(f"⌛ انتهت {MAFIA_MAX_ROUNDS} جولات والمافيا لسا موجودة!")
        winners = {u for u in ids if (roles[u] == "mafia") == (result == "mafia")}
        earned = {}
        for u in winners:
            earned[u] = await gc.pay(session, u, MAFIA_TEAM if result == "mafia" else MAFIA_CITY)
        session.settled = True
        reveal = " • ".join(f"{name(u)}: {ROLE_NAMES[roles[u]]}" for u in ids)
        title = "🔪 فازت المافيا!" if result == "mafia" else "🎉 فاز المواطنين!"
        await channel.send(f"**{title}**\n{reveal}")
        await gc.finish(channel, session, "🔪 نتيجة المافيا", {u: (1 if u in winners else 0) for u in ids},
                        earned, winners, unit="فوز")
        return f"🔪 **مافيا** انتهت — {title}"


async def setup(bot):
    await bot.add_cog(ThreadGames(bot))
