"""
نواة الألعاب المشتركة (ملف مساعد، ما يضيف أوامر):
  • القفل: لعبة وحدة من كل نوع بالروم + اللاعب ما يكون بأكثر من لعبة بنفس الوقت.
  • الاقتصاد: رسوم دخول وجوائز بعملة البوت. وضع الفعاليات = دخول مجاني + الجوائز ×3.
  • نقاط اللعب: تنحسب في كل لعبة (تخزين فقط حالياً، الاستخدام لاحقاً).
  • اللوبي: رسالة انضمام موحدة لكل الألعاب الجماعية.
  • الوقت: يظهر بخانتين (0.00) ويقاس من توقيتات ديسكورد نفسها (مو من توقيت البوت).
"""
import asyncio
import time
import traceback
from typing import Awaitable, Callable, Dict, Optional, Tuple, Union

import discord

from database import db

EVENT_MULT = 3                 # مضاعف الجوائز في الفعاليات
SESSION_MAX_AGE = 20 * 60      # أي لعبة عالقة أكثر من كذا ينفك قفلها تلقائياً
POINTS_PLAY = 5                # نقاط اللعب: مجرد المشاركة
POINTS_WIN = 15                # + الفوز
POINTS_FAST = 5                # + لعبة سرعة بوقت أقل من FAST_LIMIT
FAST_LIMIT = 1.0               # ثانية


# ═══════════════════════════ الجلسات والقفل ═══════════════════════════
class Session:
    def __init__(self, guild_id: int, channel_id: int, key: str, title: str, starter_id: int, event: bool):
        self.guild_id, self.channel_id, self.key, self.title = guild_id, channel_id, key, title
        self.starter_id = starter_id
        self.event = event
        self.players: Dict[int, discord.Member] = {}
        self.entry_paid: Dict[int, int] = {}      # كم دفع كل لاعب (للاسترجاع)
        self.created = time.time()
        self.released = False
        self.settled = False                      # انصرفت الجوائز/الاسترجاع؟
        self.thread: Optional[discord.Thread] = None   # ثريد اللعبة (ألعاب الثريد)
        self.task = None                          # مهمة تشغيل اللعبة (للإيقاف)
        self.views: list = []                     # واجهات اللعبة (للإيقاف)
        self.muted: set = set()                   # لاعبين انطردوا/ماتوا: ممنوع يتكلمون بالثريد


_sessions: Dict[Tuple[int, int, str], Session] = {}
_busy: Dict[Tuple[int, int], Session] = {}


def release(session: Optional[Session]):
    """يفك القفل عن اللعبة وكل لاعبيها (آمن لو انندهى أكثر من مرة)."""
    if session is None or session.released:
        return
    session.released = True
    _sessions.pop((session.guild_id, session.channel_id, session.key), None)
    for uid in list(_busy):
        if _busy[uid] is session:
            _busy.pop(uid, None)


def _purge():
    now = time.time()
    for s in list(_sessions.values()):
        if now - s.created > SESSION_MAX_AGE:
            release(s)


def start_check(guild_id: int, channel_id: int, key: str, title: str, user_id: int) -> Optional[str]:
    _purge()
    if (guild_id, channel_id, key) in _sessions:
        return f"❌ فيه لعبة **{title}** شغالة في هذا الروم، انتظر لين تخلص."
    busy = _busy.get((guild_id, user_id))
    if busy:
        return f"❌ أنت داخل لعبة **{busy.title}** حالياً، لازم تخلصها أول."
    return None


async def open_session(member: discord.Member, channel_id: int, key: str, title: str):
    """يفتح جلسة ويضيف اللي بدأها كلاعب. يرجع (session, None) أو (None, رسالة_خطأ)."""
    err = await channel_error(member.guild, channel_id) or start_check(member.guild.id, channel_id, key, title, member.id)
    if err:
        return None, err
    s = Session(member.guild.id, channel_id, key, title, member.id, await is_event(member.guild.id, channel_id))
    _sessions[(s.guild_id, s.channel_id, s.key)] = s
    add_player(s, member)
    return s, None


def join_check(session: Session, user_id: int) -> Optional[str]:
    if session.released:
        return "❌ هذي اللعبة انتهت."
    if user_id in session.players:
        return "ℹ️ أنت منضم بالفعل."
    busy = _busy.get((session.guild_id, user_id))
    if busy and busy is not session:
        return f"❌ أنت داخل لعبة **{busy.title}** حالياً، لازم تخلصها أول."
    return None


def add_player(session: Session, member: discord.Member):
    session.players[member.id] = member
    _busy[(session.guild_id, member.id)] = session


def remove_player(session: Session, user_id: int):
    session.players.pop(user_id, None)
    if _busy.get((session.guild_id, user_id)) is session:
        _busy.pop((session.guild_id, user_id), None)


# ═══════════════════════════ كتالوج الألعاب (لقائمة Z.Game) ═══════════════════════════
CATALOG: Dict[str, dict] = {}


def catalog(key: str, section: str, emoji: str, title: str, value, cmd=None, desc: Optional[str] = None):
    """section: solo / group / event.  value(event: bool, mult: int) -> نص الأسعار.
    cmd = (أمر إنجليزي، أمر عربي) للقائمة المختصرة، desc = شرح اللعبة (يظهر بزر 📖)."""
    CATALOG[key] = dict(key=key, section=section, emoji=emoji, title=title, value=value, cmd=cmd, desc=desc)


def info(fee: int, win: int, cmd: str, extra: str = ""):
    """يبني وصف موحد: الدخول، الخسارة، الفوز (بعملة البوت)."""
    def f(event: bool, mult: int) -> str:
        if event:
            top = f"💰 الدخول: **مجاني 🎉** • 🏆 الفوز: **{money(win * mult)}**"
        else:
            top = (f"💰 الدخول: **{money(fee)}** • ❌ لو خسرت: **−{money(fee)}** • "
                   f"🏆 لو فزت: **{money(win)}** (ربح +{money(max(0, win - fee))})")
        return top + (f"\n{extra}" if extra else "") + f"\n`{cmd}`"
    return f


# ═══════════════════════════ ثريدات الألعاب ═══════════════════════════
_threads: Dict[int, Session] = {}


def wants_thread(spec: dict, session: Session, channel) -> bool:
    """ثريد اختياري: الألعاب متعددة الرسائل (multi) تنلعب داخل ثريد، إلا بالفعاليات أو لو الأمر انكتب داخل ثريد.
    (الألعاب اللي تحتاج ثريد دايماً تستخدم spec["thread"] بدل هذا.)"""
    return bool(spec.get("multi")) and not session.event and not isinstance(channel, discord.Thread)


async def make_thread(session: Session, msg: discord.Message, name: str) -> Optional[discord.Thread]:
    """ينشئ ثريد من رسالة اللوبي. الكل يشوفه، بس اللاعبين يتكلمون (الباقي تنحذف رسائلهم)."""
    try:
        th = await msg.create_thread(name=name[:90], auto_archive_duration=60)
    except (discord.Forbidden, discord.HTTPException):
        return None
    session.thread = th
    _threads[th.id] = session
    await grant_thread_talk(th, list(session.players.values()))
    return th


async def close_thread(session: Session, delay: int = 45):
    th = session.thread
    if not th:
        return
    try:
        await th.send(f"🔒 انتهت اللعبة. يتقفل الثريد بعد {delay} ثانية.")
    except discord.HTTPException:
        pass
    await asyncio.sleep(delay)
    try:
        await th.edit(locked=True, archived=True)
    except (discord.Forbidden, discord.HTTPException):
        pass
    await restore_thread_talk(th.guild, th.id)
    _threads.pop(th.id, None)


async def grant_thread_talk(th: discord.Thread, players: list):
    """يعطي اللاعبين «إرسال رسائل في الثريدات» مؤقتاً لو الروم مانعها عنهم."""
    parent, granted, failed = th.parent, {}, False
    for m in players:
        if parent is None or parent.permissions_for(m).send_messages_in_threads:
            continue
        ow = parent.overwrites_for(m)
        before = ow.send_messages_in_threads
        ow.send_messages_in_threads = True
        try:
            await parent.set_permissions(m, overwrite=ow, reason="لاعب في ثريد لعبة")
            granted[str(m.id)] = before
        except discord.HTTPException:
            failed = True
    if granted:
        await db.kv_set(th.guild.id, "threadperm", th.id, {"channel": parent.id, "users": granted})
    if failed:
        try:
            await th.send("⚠️ بعض اللاعبين ما يقدرون يكتبون. يا إدارة: فعّلوا **إرسال رسائل في الثريدات** لهذا الروم، "
                          "أو أعطوا البوت **إدارة الصلاحيات** فيه.")
        except discord.HTTPException:
            pass


async def restore_thread_talk(guild: discord.Guild, thread_id: int):
    data = await db.kv_get(guild.id, "threadperm", thread_id)
    if not data:
        return
    parent = guild.get_channel(data["channel"])
    for uid, before in data["users"].items():
        member = guild.get_member(int(uid))
        if parent is None or member is None:
            continue
        ow = parent.overwrites_for(member)
        ow.send_messages_in_threads = before
        try:
            await parent.set_permissions(member, overwrite=None if ow.is_empty() else ow)
        except discord.HTTPException:
            pass
    await db.kv_del(guild.id, "threadperm", thread_id)


async def stop_channel(channel_id: int) -> int:
    """يوقف كل ألعاب الروم (أو ثريدها)، يرجع الرسوم، ويرجع عدد الألعاب."""
    hits = [s for s in list(_sessions.values())
            if s.channel_id == channel_id or (s.thread and s.thread.id == channel_id)]
    for s in hits:
        await refund_entries(s)
        s.settled = True
        for view in s.views:
            view.stop()
            view.started = True
            message = getattr(view, "message", None)
            if message:
                try:
                    await message.edit(view=None)
                except discord.HTTPException:
                    pass
        if s.task and not s.task.done():
            s.task.cancel()      # _run_safely يفك القفل ويقفل الثريد
        else:
            release(s)
            if s.thread:
                await close_thread(s, 0)
    return len(hits)


def thread_may_speak(thread_id: int, user_id: int) -> Optional[bool]:
    """None = مو ثريد لعبة، True = مسموح، False = ممنوع."""
    s = _threads.get(thread_id)
    if s is None:
        return None
    return user_id in s.players and user_id not in s.muted


# ═══════════════════════════ الاقتصاد ═══════════════════════════
_event_cache: Dict[int, Tuple[float, bool]] = {}


async def games_cfg(guild_id: int) -> dict:
    try:
        return await db.get_games_cfg(guild_id)
    except Exception:
        return {"channels": [], "event_channel_id": 0}


async def is_event(guild_id: int, channel_id: Optional[int] = None) -> bool:
    """وضع الفعاليات. لو محدد روم فعاليات من الداشبورد، الفعالية تشتغل فيه بس (وبقية الرومات تلعب عادي)."""
    hit = _event_cache.get(guild_id)
    if hit and time.time() - hit[0] < 20:
        flag = hit[1]
    else:
        try:
            flag = await db.get_game_event(guild_id)
        except Exception:
            flag = False
        _event_cache[guild_id] = (time.time(), flag)
    if not flag or channel_id is None:
        return flag
    ev = (await games_cfg(guild_id)).get("event_channel_id") or 0
    return (channel_id == ev) if ev else flag


async def channel_error(guild: discord.Guild, channel_id: int) -> Optional[str]:
    """لو الإدارة حددت رومات للألعاب، الألعاب ما تنلعب إلا فيها (أو بروم الفعاليات). يرجع نص الخطأ أو None."""
    cfg = await games_cfg(guild.id)
    allowed = set(cfg.get("channels") or [])
    if not allowed:
        return None
    ev = cfg.get("event_channel_id") or 0
    ids = {channel_id}
    ch = guild.get_channel_or_thread(channel_id)
    if ch is not None:
        pid = getattr(ch, "parent_id", None) if isinstance(ch, discord.Thread) else None
        if pid:
            ids.add(pid)
            ch = guild.get_channel(pid)
        cat = getattr(ch, "category_id", None)
        if cat:
            ids.add(cat)
    if ids & allowed or (ev and ev in ids):
        return None
    where = [f"<#{i}>" for i in list(allowed)[:6]] + ([f"<#{ev}>"] if ev and ev not in allowed else [])
    return f"🎮 الألعاب تنلعب بس في: {' '.join(where)}"


async def set_event(guild_id: int, active: bool):
    await db.set_game_event(guild_id, active)
    _event_cache[guild_id] = (time.time(), active)


def money(n: int) -> str:
    return f"${n:,}"


def prize_of(session: Session, amount: int) -> int:
    return amount * EVENT_MULT if session.event else amount


def entry_of(session: Session, fee: int) -> int:
    return 0 if session.event else fee


async def balance(guild_id: int, user_id: int) -> int:
    row = await db.get_economy_data(guild_id, user_id)
    return int(row["credits"])


async def pay(session: Session, user_id: int, amount: int) -> int:
    """يدفع جائزة (×3 بالفعاليات). يرجع المبلغ الفعلي."""
    amt = prize_of(session, amount)
    if amt > 0:
        await db.update_credits(session.guild_id, user_id, amt, earn=True)
    return amt


async def refund_entries(session: Session):
    """يرجع رسوم الدخول لكل اللي دفعوا (لو انلغت اللعبة أو ما فاز أحد)."""
    if session.settled:
        return
    session.settled = True
    for uid, amt in list(session.entry_paid.items()):
        if amt > 0:
            try:
                await db.update_credits(session.guild_id, uid, amt)
            except Exception as e:
                print(f"⚠️ فشل استرجاع {amt} للعضو {uid}: {e}")
    session.entry_paid.clear()


# ═══════════════════════════ الوقت ═══════════════════════════
def elapsed(later: Union[discord.Message, discord.Interaction], earlier: discord.Message) -> float:
    """الفرق بين توقيتين من ديسكورد نفسه (رسالة الجواب - رسالة السؤال) بالثواني."""
    return max(0.0, (later.created_at - earlier.created_at).total_seconds())


def fmt_time(seconds: float) -> str:
    return f"⏱️ {seconds:.2f} ثانية"


# ═══════════════════════════ النتائج والنقاط ═══════════════════════════
async def ach_hook(gid: int, uid: int, key: str, channel=None, n: int = 1):
    """يبلغ نظام الإنجازات (لو شغال)."""
    hook = getattr(db, "ach_hook", None)
    if hook:
        await hook(gid, uid, key, n, channel)


async def finish(channel: discord.abc.Messageable, session: Session, title: str, wins: Dict[int, int],
                 earned: Dict[int, int], winners: set, fast_users: set = frozenset(),
                 footer_lines: Optional[list] = None, unit: str = "جولة"):
    """يمنح نقاط اللعب لكل المشاركين ويرسل جدول النتيجة."""
    rows = []
    order = sorted(session.players, key=lambda u: (-wins.get(u, 0), -earned.get(u, 0)))
    medals = ["🥇", "🥈", "🥉"]
    for i, uid in enumerate(order):
        pts = POINTS_PLAY + (POINTS_WIN if uid in winners else 0) + (POINTS_FAST if uid in fast_users else 0)
        await ach_hook(session.guild_id, uid, "game_play", channel)
        if uid in winners:
            await ach_hook(session.guild_id, uid, "game_win", channel)
        try:
            await db.add_game_points(session.guild_id, uid, pts)
        except Exception as e:
            print(f"⚠️ فشل منح نقاط اللعب للعضو {uid}: {e}")
        m = session.players[uid]
        earn = earned.get(uid, 0)
        rows.append(f"{medals[i] if i < 3 else '▫️'} {m.mention} — **{wins.get(uid, 0)}** {unit}"
                    + (f" • 💰 +{money(earn)}" if earn else "") + f" • ⭐ +{pts}")
    emb = discord.Embed(title=title, description="\n".join(rows), color=discord.Color.gold())
    foot = ["⭐ نقاط اللعب: +5 مشاركة • +15 فوز • +5 سرعة (أقل من ثانية)"]
    if session.event:
        foot.append("🎉 وضع الفعاليات: الجوائز ×3")
    emb.set_footer(text=" | ".join(foot + (footer_lines or [])))
    await channel.send(embed=emb)


async def award_points(session: Session, user_id: int, won: bool, fast: bool = False) -> int:
    """يمنح نقاط اللعب للاعب ويرجع عددها."""
    pts = POINTS_PLAY + (POINTS_WIN if won else 0) + (POINTS_FAST if fast else 0)
    try:
        await db.add_game_points(session.guild_id, user_id, pts)
    except Exception as e:
        print(f"⚠️ فشل منح نقاط اللعب للعضو {user_id}: {e}")
    return pts


# ═══════════════════════════ اللوبي ═══════════════════════════
async def _run_safely(runner, session: Session, channel, parent=None):
    session.task = asyncio.current_task()
    try:
        res = await runner(session, channel)
        if parent is not None and isinstance(res, str) and res:
            try:
                await parent.send(res, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass
    except Exception as e:
        traceback.print_exc()
        try:
            await refund_entries(session)
            await channel.send(f"⚠️ صار خطأ بالعبة وانلغت، وتم استرجاع رسوم الدخول.\n`{e}`")
        except Exception:
            pass
    finally:
        session.settled = True
        release(session)
        if session.thread:
            asyncio.create_task(close_thread(session))


class LobbyView(discord.ui.View):
    def __init__(self, session: Session, spec: dict, runner: Callable[[Session, discord.abc.Messageable], Awaitable],
                 wait: int = 45):
        super().__init__(timeout=wait)
        self.session, self.spec, self.runner, self.wait = session, spec, runner, wait
        session.views.append(self)
        self.message: Optional[discord.Message] = None
        self.started = False
        self.min_players = spec["min"]
        self.max_players = spec["max_event"] if session.event else spec["max"]

    def embed(self, started: bool = False) -> discord.Embed:
        s, sp = self.session, self.spec
        mult = EVENT_MULT if s.event else 1
        emb = discord.Embed(title=f"{sp['emoji']} {sp['title']}", color=discord.Color.blurple())
        emb.add_field(name="💰 الدخول", value="مجاني 🎉" if s.event else money(sp["fee"]), inline=True)
        emb.add_field(name="🏆 الجائزة", value=sp["prize"](mult), inline=True)
        emb.add_field(name=f"👥 اللاعبين ({len(s.players)}/{self.max_players})",
                      value="\n".join(m.mention for m in s.players.values()) or "—", inline=False)
        foot = "بدأت اللعبة!" if started else f"تبدأ تلقائياً بعد {self.wait} ثانية • الحد الأدنى {self.min_players} لاعبين"
        if s.event:
            foot += " • 🎉 وضع الفعاليات"
        emb.set_footer(text=foot)
        return emb

    async def _cancel(self, text: str):
        self.started = True
        self.stop()
        release(self.session)
        if self.message:
            try:
                await self.message.edit(content=text, embed=None, view=None)
            except discord.HTTPException:
                pass

    async def _begin(self, channel):
        if self.started:
            return
        self.started = True
        self.stop()
        s, fee = self.session, entry_of(self.session, self.spec["fee"])
        if fee > 0:
            for uid in list(s.players):
                if await db.spend_credits(s.guild_id, uid, fee):
                    s.entry_paid[uid] = fee
                else:
                    m = s.players[uid]
                    remove_player(s, uid)
                    try:
                        await channel.send(f"❌ {m.mention} رصيدك ما يكفي، انشال من اللعبة.",
                                           allowed_mentions=discord.AllowedMentions.none())
                    except discord.HTTPException:
                        pass
            if len(s.players) < self.min_players:
                await refund_entries(s)
                release(s)
                if self.message:
                    try:
                        await self.message.edit(content="❌ ما اكتمل العدد بعد الخصم، انلغت اللعبة (وتم استرجاع الرسوم).",
                                                embed=None, view=None)
                    except discord.HTTPException:
                        pass
                return
        if self.message:
            try:
                await self.message.edit(embed=self.embed(started=True), view=None)
            except discord.HTTPException:
                pass
        run_ch, parent = channel, None
        required = bool(self.spec.get("thread"))
        host = self.message.channel if self.message else channel
        if required or wants_thread(self.spec, s, host):
            th = await make_thread(s, self.message, f"{self.spec['emoji']} {self.spec['title']}") if self.message else None
            if th is None and required:
                await refund_entries(s)
                release(s)
                if self.message:
                    try:
                        await self.message.edit(
                            content="❌ ما قدرت أنشئ ثريد للعبة. أعطوني صلاحيات: إنشاء ثريدات عامة + إرسال رسائل بالثريدات + إدارة الرسائل (وتم استرجاع الرسوم).",
                            embed=None, view=None)
                    except discord.HTTPException:
                        pass
                return
            if th is not None:     # الثريد الاختياري: لو فشل إنشاؤه تكمل اللعبة بالروم عادي
                run_ch, parent = th, self.message.channel
                try:
                    await th.send(" ".join(m.mention for m in s.players.values())
                                  + "\n🔇 **الثريد للاعبين فقط** — أي أحد غير المشاركين تنحذف رسالته.")
                except discord.HTTPException:
                    pass
        asyncio.create_task(_run_safely(self.runner, s, run_ch, parent))

    @discord.ui.button(label="انضمام", style=discord.ButtonStyle.success, emoji="🎮")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button):
        u, s = interaction.user, self.session
        if u.bot:
            return
        err = join_check(s, u.id)
        if err:
            return await interaction.response.send_message(err, ephemeral=True)
        if len(s.players) >= self.max_players:
            return await interaction.response.send_message("❌ اللوبي ممتلئ.", ephemeral=True)
        fee = entry_of(s, self.spec["fee"])
        if fee and await balance(s.guild_id, u.id) < fee:
            return await interaction.response.send_message(f"❌ رصيدك ما يكفي. الدخول: **{money(fee)}**", ephemeral=True)
        add_player(s, u)
        await interaction.response.edit_message(embed=self.embed(), view=self)
        if self.spec.get("auto_full") and len(s.players) >= self.max_players:
            await self._begin(interaction.channel)

    @discord.ui.button(label="خروج", style=discord.ButtonStyle.secondary, emoji="🚪")
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button):
        u, s = interaction.user, self.session
        if u.id == s.starter_id:
            return await interaction.response.send_message("❌ أنت المنظم، استخدم **إلغاء** لو تبي تلغي.", ephemeral=True)
        if u.id not in s.players:
            return await interaction.response.send_message("❌ أنت مو منضم.", ephemeral=True)
        remove_player(s, u.id)
        await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="ابدأ", style=discord.ButtonStyle.primary, emoji="▶️")
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.session.starter_id:
            return await interaction.response.send_message("❌ بس المنظم يبدأ اللعبة.", ephemeral=True)
        if len(self.session.players) < self.min_players:
            return await interaction.response.send_message(f"❌ نحتاج **{self.min_players}** لاعبين على الأقل.", ephemeral=True)
        await interaction.response.defer()
        await self._begin(interaction.channel)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.danger, emoji="✖️")
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.session.starter_id:
            return await interaction.response.send_message("❌ بس المنظم يلغي اللعبة.", ephemeral=True)
        await interaction.response.defer()
        await self._cancel("❌ تم إلغاء اللعبة.")

    @discord.ui.button(label="شرح", style=discord.ButtonStyle.secondary, emoji="📖")
    async def howto(self, interaction: discord.Interaction, button: discord.ui.Button):
        sp = self.spec
        emb = discord.Embed(title=f"📖 {sp['emoji']} {sp['title']}", description=sp["desc"], color=discord.Color.blurple())
        await interaction.response.send_message(embed=emb, ephemeral=True)

    async def on_timeout(self):
        if self.started:
            return
        if len(self.session.players) >= self.min_players and self.message:
            await self._begin(self.message.channel)
        else:
            await self._cancel("⌛ ما اكتمل العدد، تم إلغاء اللعبة.")


async def launch(message: discord.Message, spec: dict, runner, wait: int = 45):
    """يفتح لوبي للعبة جماعية من رسالة أمر (Z.xxx)."""
    if spec.get("event_only") and not await is_event(message.guild.id, message.channel.id):
        ev = (await games_cfg(message.guild.id)).get("event_channel_id")
        where = f"في روم الفعاليات <#{ev}> وقت الفعالية" if ev else "وقت الفعاليات (`Z.event on`)"
        return await message.reply(f"🎪 **{spec['title']}** للفعاليات فقط، تنلعب {where}.",
                                   mention_author=False, delete_after=12)
    if spec.get("thread") and isinstance(message.channel, discord.Thread):
        return await message.reply("❌ ما أقدر أسوي ثريد داخل ثريد، ابدأ اللعبة من روم عادي.", mention_author=False, delete_after=10)
    session, err = await open_session(message.author, message.channel.id, spec["key"], spec["title"])
    if err:
        return await message.reply(err, mention_author=False, delete_after=10)
    view = LobbyView(session, spec, runner, wait)
    try:
        view.message = await message.channel.send(embed=view.embed(), view=view)
    except Exception:
        release(session)
        raise


async def launch_solo(message: discord.Message, spec: dict, runner):
    """يبدأ لعبة فردية: قفل + خصم الدخول (إلا بالفعاليات) ثم يشغل اللعبة."""
    session, err = await open_session(message.author, message.channel.id, spec["key"], spec["title"])
    if err:
        return await message.reply(err, mention_author=False, delete_after=10)
    fee = entry_of(session, spec.get("fee", 0))
    if fee:
        if not await db.spend_credits(session.guild_id, message.author.id, fee):
            release(session)
            return await message.reply(f"❌ رصيدك ما يكفي. الدخول: **{money(fee)}**", mention_author=False, delete_after=10)
        session.entry_paid[message.author.id] = fee
    run_ch = message.channel
    if wants_thread(spec, session, message.channel):     # اللعبة متعددة الرسائل → ثريد (لو فشل ننلعب بالروم)
        title = f"{spec['emoji']} {spec['title']}"
        start = th = None
        try:
            start = await message.channel.send(f"{title} — {message.author.mention}\n🧵 تنلعب داخل الثريد 👇",
                                               allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass
        if start is not None:
            th = await make_thread(session, start, title)
            if th is None:
                try:
                    await start.delete()
                except discord.HTTPException:
                    pass
        if th is not None:
            run_ch = th
            try:
                await th.send(f"{message.author.mention} 🧵 العب هنا — الثريد لك بس.")
            except discord.HTTPException:
                pass
    asyncio.create_task(_run_safely(runner, session, run_ch))


async def setup(bot):
    """ملف مساعد فقط، لا يضيف أوامر."""
    pass
