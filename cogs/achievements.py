"""الإنجازات (110) + المهام اليومية والأسبوعية + بطاقة /rank.

العدادات كلها بالذاكرة وتنرفع للداتابيز كل 5 دقايق (عشان ما نصحّي القاعدة).
الأحداث: رسائل، ريأكشنات، صوت، أوامر + أحداث من باقي الكوجات عبر db.ach_hook(guild, user, key, n)."""
import asyncio
import io
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

import achievements_data as AD
from database import db, reply, edit_reply, level_progress
from zutils import normalize
try:
    from cogs import rank_art as ra
    from cogs import decor
except ImportError:
    import rank_art as ra
    import decor

TZ = timezone(timedelta(hours=3))
EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
PTS = {a["id"]: AD.TIERS[a["tier"]]["pts"] for a in AD.ACHIEVEMENTS}
TIER_EMOJI = {"easy": "🟤", "medium": "⚪", "hard": "🟡", "extreme": "🔴", "secret": "🟣"}
NO_PINGS = discord.AllowedMentions.none()
FLUSH_MIN = 5


def day_key(now=None) -> str:
    return (now or datetime.now(TZ)).strftime("%Y%m%d")


def week_key(now=None) -> str:
    y, w, _ = (now or datetime.now(TZ)).isocalendar()
    return f"{y}W{w:02d}"


def money(n: int) -> str:
    return f"{n:,}"


def bar(frac: float, n: int = 10) -> str:
    full = int(max(0.0, min(1.0, frac)) * n)
    return "▰" * full + "▱" * (n - full)


class Achievements(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.stats = {}          # (g,u) -> {key: value}
        self.dirty = {}          # (g,u) -> {keys}
        self.done = {}           # (g,u) -> {ach_id: [stage, ts]}
        self.done_dirty = set()  # (g,u,ach_id)
        self.locks = {}
        self.last_msg = {}       # (g,u) -> وقت آخر رسالة محسوبة
        self.last_cmd = {}
        self.last_lvl = {}
        self.react_seen = set()
        self.vsess = {}          # (g,u) -> [آخر احتساب، بداية الجلسة]
        self.board = {}          # g -> (وقت, {uid: نقاط})
        self.names = {}          # g -> (وقت, {channel_id: role})
        self._cd = {}
        self._cleaned = 0
        self.flush_loop.start()
        self.voice_loop.start()

    async def cog_load(self):
        db.ach_hook = self.hook

    async def cog_unload(self):
        self.flush_loop.cancel()
        self.voice_loop.cancel()
        if getattr(db, "ach_hook", None) == self.hook:
            db.ach_hook = None
        try:
            await self.flush()
        except Exception as e:
            print(f"⚠️ رفع الإنجازات قبل الإغلاق: {e}")

    # ═════════════════════ التخزين ═════════════════════
    async def cfg(self, gid: int) -> dict:
        c = await db.kv_get(gid, "ach", default={})
        return {"enabled": c.get("enabled", True), "announce": c.get("announce", "here"),
                "announce_channel": c.get("announce_channel", 0), "channels": c.get("channels", {}),
                "retro": c.get("retro", True)}

    async def load(self, gid: int, uid: int):
        key = (gid, uid)
        if key in self.stats:
            return
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key in self.stats:
                return
            await db._ensure_connection()
            async with db.pool.acquire() as conn:
                rows = await conn.fetch("SELECT key, value FROM ach_stats WHERE guild_id = $1 AND user_id = $2", gid, uid)
                done = await conn.fetch("SELECT ach_id, stage, ts FROM ach_done WHERE guild_id = $1 AND user_id = $2", gid, uid)
            stats = {r["key"]: int(r["value"]) for r in rows}
            self.done[key] = {r["ach_id"]: [r["stage"], r["ts"]] for r in done}
            self.stats[key] = stats
            if "_seed" not in stats:
                await self.seed(gid, uid, stats)
                # الإنجازات اللي يستحقها من نشاطه السابق: تنمنح بدون تنبيهات
                await self.evaluate(gid, uid, {k for k in stats if not k.startswith("_")}, None, silent=True)
        self.locks.pop(key, None)

    async def seed(self, gid: int, uid: int, stats: dict):
        """أول مرة نشوف العضو: نبدأ من نشاطه السابق (لو الإدارة مفعلة «يحسب الماضي»)."""
        cfg = await self.cfg(gid)
        stats["_seed"] = 1
        changed = {"_seed"}
        if cfg["retro"]:
            try:
                st = await db.get_timeframe_stats(gid, uid, "all")
                ud = await db.get_user_data(gid, uid)
                init = {"msg": st.get("message_count", 0), "img": st.get("image_count", 0), "vid": st.get("video_count", 0),
                        "voice_min": ud["voice_time_seconds"] // 60}
                for kind in ("private", "family", "clan"):
                    if await db.get_asset(gid, uid, kind):
                        init[f"shop_{kind}"] = 1
                        init["shop_buy"] = init.get("shop_buy", 0) + 1
                for k, v in init.items():
                    if v:
                        stats[k] = int(v)
                        changed.add(k)
                stats["shop_triple"] = sum(1 for k in ("shop_private", "shop_family", "shop_clan") if stats.get(k))
                changed.add("shop_triple")
            except Exception as e:
                print(f"⚠️ بذر الإنجازات: {e}")
        self.dirty.setdefault((gid, uid), set()).update(changed)

    async def flush(self):
        if not self.dirty and not self.done_dirty:
            return
        dirty, self.dirty = self.dirty, {}
        ddirty, self.done_dirty = self.done_dirty, set()
        rows = [(g, u, k, self.stats.get((g, u), {}).get(k, 0)) for (g, u), keys in dirty.items() for k in keys
                if (g, u) in self.stats]
        drows = []
        for g, u, aid in ddirty:
            rec = self.done.get((g, u), {}).get(aid)
            if rec:
                drows.append((g, u, aid, rec[0], rec[1]))
        try:
            await db._ensure_connection()
            async with db.pool.acquire() as conn:
                async with conn.transaction():
                    if rows:
                        await conn.executemany(
                            "INSERT INTO ach_stats (guild_id, user_id, key, value) VALUES ($1, $2, $3, $4) "
                            "ON CONFLICT (guild_id, user_id, key) DO UPDATE SET value = EXCLUDED.value", rows)
                    if drows:
                        await conn.executemany(
                            "INSERT INTO ach_done (guild_id, user_id, ach_id, stage, ts) VALUES ($1, $2, $3, $4, $5) "
                            "ON CONFLICT (guild_id, user_id, ach_id) DO UPDATE SET stage = EXCLUDED.stage, ts = EXCLUDED.ts", drows)
                    if time.time() - self._cleaned > 3600:   # تنظيف عدادات الفترات القديمة
                        self._cleaned = time.time()
                        await conn.execute("DELETE FROM ach_stats WHERE key LIKE 'd:%' AND substr(key, 3, 8) < $1",
                                           day_key(datetime.now(TZ) - timedelta(days=1)))
                        await conn.execute("DELETE FROM ach_stats WHERE key LIKE 'w:%' AND substr(key, 3, 7) < $1",
                                           week_key(datetime.now(TZ) - timedelta(days=8)))
                        await conn.execute("DELETE FROM ach_done WHERE ach_id LIKE 'q:%' AND substr(ach_id, 3, 8) < $1",
                                           day_key(datetime.now(TZ) - timedelta(days=2)))
        except Exception:
            for (g, u), keys in dirty.items():          # رجّعها للمحاولة الجاية
                self.dirty.setdefault((g, u), set()).update(keys)
            self.done_dirty |= ddirty
            raise
        if len(self.stats) > 8000:      # نفرغ اللي مرفوع
            for k in [k for k in self.stats if k not in self.dirty and not any(d[:2] == k for d in self.done_dirty)][:4000]:
                self.stats.pop(k, None)
                self.done.pop(k, None)

    @tasks.loop(minutes=FLUSH_MIN)
    async def flush_loop(self):
        try:
            await self.flush()
        except Exception as e:
            print(f"⚠️ رفع الإنجازات (يعيد المحاولة): {e}")

    @flush_loop.before_loop
    async def _w1(self):
        await self.bot.wait_until_ready()

    # ═════════════════════ العدادات والتقييم ═════════════════════
    async def hook(self, gid: int, uid: int, key: str, n: int = 1, channel=None):
        """نقطة الدخول للكوجات الثانية (db.ach_hook)."""
        try:
            await self.bump(gid, uid, {key: n}, channel=channel)
        except Exception as e:
            print(f"⚠️ إنجازات ({key}): {e!r}")

    @commands.Cog.listener()
    async def on_zeno_ach(self, gid, uid, key, n=1, channel=None):
        await self.hook(gid, uid, key, n, channel)

    async def bump(self, gid: int, uid: int, changes: dict, channel=None, mode: str = "add", silent: bool = False):
        cfg = await self.cfg(gid)
        if not cfg["enabled"]:
            return
        await self.load(gid, uid)
        stats, dirty = self.stats[(gid, uid)], self.dirty.setdefault((gid, uid), set())
        now = datetime.now(TZ)
        dk, wk = day_key(now), week_key(now)
        touched = set()
        for key, n in changes.items():
            if mode == "set":
                stats[key] = n
            elif mode == "max":
                stats[key] = max(stats.get(key, 0), n)
            else:
                stats[key] = stats.get(key, 0) + n
            dirty.add(key)
            touched.add(key)
            if key in AD.QUEST_KEYS and mode == "add":
                for pk in (f"d:{dk}:{key}", f"w:{wk}:{key}"):
                    stats[pk] = stats.get(pk, 0) + n
                    dirty.add(pk)
        # مشتقات
        if "daily_claim" in changes and mode == "add":
            today = now.date().toordinal()
            last = stats.get("daily_last", 0)
            cur = stats.get("streak_cur", 0)
            cur = cur + 1 if last == today - 1 else (cur if last == today else 1)
            stats["daily_last"], stats["streak_cur"] = today, cur
            stats["streak"] = max(stats.get("streak", 0), cur)
            dirty.update({"daily_last", "streak_cur", "streak"})
            touched.add("streak")
        if any(k.startswith("shop_") and k not in ("shop_buy", "shop_triple") for k in changes):
            stats["shop_triple"] = sum(1 for k in ("shop_private", "shop_family", "shop_clan") if stats.get(k))
            dirty.add("shop_triple")
            touched.add("shop_triple")
        await self.evaluate(gid, uid, touched, channel, silent)
        await self.evaluate_quests(gid, uid, touched, channel)

    async def evaluate(self, gid, uid, keys, channel, silent=False):
        stats, done = self.stats[(gid, uid)], self.done[(gid, uid)]
        finished = []
        for key in keys:
            for a in AD.BY_KEY.get(key, ()):
                prog = stats.get(a["key"], 0)
                stage = 2 if prog >= a["target"] else (1 if a["two_stage"] and prog >= (a["target"] + 1) // 2 else 0)
                cur = done.get(a["id"], [0, 0])[0]
                if stage > cur:
                    done[a["id"]] = [stage, time.time()]
                    self.done_dirty.add((gid, uid, a["id"]))
                    if stage == 2:
                        finished.append(a)
        if finished:
            for a in finished:
                await self.reward(gid, uid, a, channel, silent)
            # إنجازات «تكميلية»
            stats["easy_done"] = sum(1 for a in AD.ACHIEVEMENTS if a["tier"] == "easy" and done.get(a["id"], [0])[0] == 2)
            stats["all_done"] = sum(1 for a in AD.ACHIEVEMENTS if done.get(a["id"], [0])[0] == 2)
            self.dirty[(gid, uid)].update({"easy_done", "all_done"})
            await self.evaluate(gid, uid, {"easy_done", "all_done"}, channel, silent)

    async def pay(self, gid, uid, tokens, xp, channel):
        if tokens:
            await db.update_credits(gid, uid, tokens, earn=True)
        if xp:
            cfg = await db.get_level_cfg(gid)
            leveled, new, old = await db.add_text_xp(gid, uid, xp, cfg["base_xp"])
            if leveled:
                guild, lv = self.bot.get_guild(gid), self.bot.get_cog("Leveling")
                member = guild.get_member(uid) if guild else None
                if lv and member:
                    try:
                        await lv.on_level_up(guild, member, new, old, channel, await db.get_guild_settings(gid), cfg)
                    except Exception as e:
                        print(f"⚠️ تنبيه اللفل من الإنجازات: {e}")

    async def reward(self, gid, uid, a, channel, silent):
        try:
            await self.pay(gid, uid, a["tokens"], a["xp"], channel)
        except Exception as e:
            print(f"⚠️ جائزة الإنجاز {a['id']}: {e}")
        if not silent:
            await self.announce(gid, uid, channel, a)

    async def announce(self, gid, uid, channel, a=None, quest=None):
        cfg = await self.cfg(gid)
        mode = cfg["announce"]
        guild = self.bot.get_guild(gid)
        member = guild.get_member(uid) if guild else None
        if mode == "off" or not member:
            return
        if a:
            e = discord.Embed(title=f"🏆 إنجاز جديد: {a['name']}", color=discord.Color.from_rgb(*AD.TIERS[a['tier']]['color']),
                              description=f"{member.mention} {a['desc']}\n{TIER_EMOJI[a['tier']]} **{AD.TIERS[a['tier']]['ar']}** • "
                                          f"💰 **{money(a['tokens'])}** توكن • ✨ **{a['xp']}** XP")
            path = f"{ra.BADGES}/{a['id']}.png"
        else:
            e = discord.Embed(title=f"✅ {quest['title']}", color=discord.Color.green(),
                              description=f"{member.mention} {quest['name']}\n💰 **{money(quest['tokens'])}** توكن • ✨ **{quest['xp']}** XP")
            path = None
        file = None
        if path:
            try:
                file = discord.File(path, filename="badge.png")
                e.set_thumbnail(url="attachment://badge.png")
            except OSError:
                file = None
        kw = dict(embed=e, allowed_mentions=NO_PINGS, **({"file": file} if file else {}))
        target = None
        if mode == "channel":
            target = guild.get_channel(cfg["announce_channel"])
        elif mode == "here":
            target = channel
        try:
            if target:
                await target.send(delete_after=30 if (mode == "here" and not quest) else None, **kw)
            else:
                await member.send(**kw)
        except (discord.HTTPException, AttributeError):
            pass

    # ═════════════════════ المهام اليومية والأسبوعية ═════════════════════
    def picks(self, gid, uid, period: str, pool, count):
        rnd = random.Random(f"{gid}:{uid}:{period}")
        chosen, keys = [], set()
        for q in rnd.sample(pool, len(pool)):
            if q[0] not in keys:
                keys.add(q[0])
                chosen.append(q)
            if len(chosen) == count:
                break
        return chosen

    async def evaluate_quests(self, gid, uid, keys, channel):
        if not keys & AD.QUEST_KEYS:
            return
        stats, done = self.stats[(gid, uid)], self.done[(gid, uid)]
        now = datetime.now(TZ)
        for kind, period, pool, count, xp, bonus, title in (
                ("q", day_key(now), AD.DAILY_POOL, AD.DAILY_COUNT, AD.DAILY_XP, AD.DAILY_BONUS, "مهمة يومية"),
                ("wq", week_key(now), AD.WEEKLY_POOL, AD.WEEKLY_COUNT, AD.WEEKLY_XP, AD.WEEKLY_BONUS, "مهمة أسبوعية")):
            pre = "d" if kind == "q" else "w"
            chosen = self.picks(gid, uid, period, pool, count)
            for i, (key, target, name, tokens) in enumerate(chosen):
                mark = f"{kind}:{period}:{i}"
                if key in keys and done.get(mark, [0])[0] != 2 and stats.get(f"{pre}:{period}:{key}", 0) >= target:
                    done[mark] = [2, time.time()]
                    self.done_dirty.add((gid, uid, mark))
                    await self.pay(gid, uid, tokens, xp, channel)
                    await self.announce(gid, uid, channel, quest=dict(title=title, name=name, tokens=tokens, xp=xp))
            mark = f"{kind}:{period}:bonus"
            if done.get(mark, [0])[0] != 2 and all(done.get(f"{kind}:{period}:{i}", [0])[0] == 2 for i in range(len(chosen))):
                done[mark] = [2, time.time()]
                self.done_dirty.add((gid, uid, mark))
                await self.pay(gid, uid, bonus[0], bonus[1], channel)
                await self.announce(gid, uid, channel, quest=dict(title=f"{title}: أكملت كل المهام!", name="مكافأة الإكمال الكامل",
                                                                  tokens=bonus[0], xp=bonus[1]))

    # ═════════════════════ أدوار الرومات ═════════════════════
    def detect(self, guild: discord.Guild) -> dict:
        hit = self.names.get(guild.id)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
        found = {}
        for ch in guild.channels:
            name = normalize(ch.name)
            for role, (_, _, words) in AD.CHANNEL_ROLES.items():
                if role not in found.values() and any(normalize(w) in name for w in words):
                    found[ch.id] = role
                    break
        self.names[guild.id] = (time.time(), found)
        return found

    async def channel_role(self, guild, channel) -> Optional[str]:
        cid = getattr(channel, "parent_id", None) or channel.id
        cfg = await self.cfg(guild.id)
        for role, ch in cfg["channels"].items():
            if ch == cid:
                return role
        explicit = set(cfg["channels"])
        role = self.detect(guild).get(cid)
        return role if role and role not in explicit else None

    # ═════════════════════ الأحداث ═════════════════════
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or message.webhook_id:
            return
        gid, uid = message.guild.id, message.author.id
        if not (await self.cfg(gid))["enabled"]:
            return
        now = time.time()
        if now - self.last_msg.get((gid, uid), 0) < 3:
            return
        self.last_msg[(gid, uid)] = now
        try:
            ch = {"msg": 1}
            kinds = {"img": 0, "vid": 0, "audio": 0}
            for att in message.attachments:
                ct = att.content_type or ""
                for k, p in (("img", "image/"), ("vid", "video/"), ("audio", "audio/")):
                    if ct.startswith(p):
                        kinds[k] += 1
            if message.flags.voice:
                kinds["audio"] += 1
            kinds["emoji"] = min(5, len(EMOJI_RE.findall(message.content or "")))
            ch.update({k: v for k, v in kinds.items() if v})
            role = await self.channel_role(message.guild, message.channel)
            if role:
                for k in list(ch):
                    ch[f"{k}@{role}"] = ch[k]
            if message.reference and getattr(message.reference.resolved, "author", None) not in (None, message.author) \
                    and not getattr(message.reference.resolved.author, "bot", False):
                ch["reply"] = 1
            m = len([x for x in message.mentions if not x.bot and x.id != uid])
            if m:
                ch["mention"] = min(5, m)
            local = datetime.now(TZ)
            if local.hour == 4:
                ch["night_msg"] = 1
            await self.bump(gid, uid, ch, channel=message.channel)
            # أيام التفاعل المتتالية + اللفل
            await self.bump_streak_and_level(message, local)
        except Exception as e:
            print(f"⚠️ إنجازات (رسالة): {e!r}")

    async def bump_streak_and_level(self, message, local):
        gid, uid = message.guild.id, message.author.id
        stats = self.stats[(gid, uid)]
        today = local.date().toordinal()
        extra = {}
        if stats.get("active_last", 0) != today:
            cur = stats.get("active_cur", 0)
            cur = cur + 1 if stats.get("active_last", 0) == today - 1 else 1
            extra.update(active_last=today, active_cur=cur, active_streak=max(stats.get("active_streak", 0), cur))
        if time.time() - self.last_lvl.get((gid, uid), 0) > 30:
            self.last_lvl[(gid, uid)] = time.time()
            ud = await db.get_user_data(gid, uid)
            base = (await db.get_level_cfg(gid))["base_xp"]
            lvl, _, _ = level_progress(ud["text_xp"] + ud["voice_xp"], base)
            if lvl > stats.get("level", 0):
                extra["level"] = lvl
        if extra:
            await self.bump(gid, uid, extra, channel=message.channel, mode="set")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if not payload.guild_id or (payload.member and payload.member.bot):
            return
        mark = (payload.user_id, payload.message_id)
        if mark in self.react_seen:
            return
        if len(self.react_seen) > 30000:
            self.react_seen.clear()
        self.react_seen.add(mark)
        channel = self.bot.get_channel(payload.channel_id)
        await self.hook(payload.guild_id, payload.user_id, "react_given", 1, channel)
        author = getattr(payload, "message_author_id", None)
        if author and author != payload.user_id:
            await self.hook(payload.guild_id, author, "react_recv", 1, channel)

    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command):
        if not interaction.guild_id or interaction.user.bot:
            return
        gid, uid = interaction.guild_id, interaction.user.id
        now = time.time()
        if now - self.last_cmd.get((gid, uid), 0) < 2:
            return
        self.last_cmd[(gid, uid)] = now
        try:
            await self.load(gid, uid)
            name = command.qualified_name
            ch = {"cmd": 1, f"cmdname:{name}": 1}
            if self.stats[(gid, uid)].get(f"cmdname:{name}", 0) == 0:
                ch["cmd_distinct"] = 1
            role = await self.channel_role(interaction.guild, interaction.channel) if interaction.channel else None
            if role == "commands":
                ch["cmd@commands"] = 1
            await self.bump(gid, uid, ch, channel=interaction.channel)
        except Exception as e:
            print(f"⚠️ إنجازات (أمر): {e!r}")

    # ───────── الصوت ─────────
    @commands.Cog.listener()
    async def on_ready(self):
        now = time.time()
        for g in self.bot.guilds:
            for vc in g.voice_channels:
                for m in vc.members:
                    if not m.bot:
                        self.vsess.setdefault((g.id, m.id), [now, now])

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot:
            return
        key = (member.guild.id, member.id)
        if before.channel is None and after.channel is not None:
            self.vsess[key] = [time.time(), time.time()]
        elif before.channel is not None and after.channel is None:
            await self.credit_voice(member.guild, member.id, before.channel, drop=True)

    async def credit_voice(self, guild, uid, channel, drop=False):
        sess = self.vsess.get((guild.id, uid))
        if not sess:
            return
        now = time.time()
        minutes = int((now - sess[0]) // 60)
        if minutes < 1 and not drop:
            return
        if minutes >= 1:
            sess[0] += minutes * 60
            ch = {"voice_min": minutes}
            others = [m for m in (channel.members if channel else []) if not m.bot and m.id != uid]
            if channel and not others:
                ch["alone_min"] = minutes
            await self.bump(guild.id, uid, ch)
            await self.bump(guild.id, uid, {"voice_session_max": int((now - sess[1]) // 60)}, mode="max")
        if drop:
            self.vsess.pop((guild.id, uid), None)

    @tasks.loop(minutes=5)
    async def voice_loop(self):
        for (gid, uid) in list(self.vsess):
            guild = self.bot.get_guild(gid)
            member = guild.get_member(uid) if guild else None
            if not member or not member.voice or not member.voice.channel:
                self.vsess.pop((gid, uid), None)
                continue
            try:
                await self.credit_voice(guild, uid, member.voice.channel)
            except Exception as e:
                print(f"⚠️ إنجازات (صوت): {e!r}")

    @voice_loop.before_loop
    async def _w2(self):
        await self.bot.wait_until_ready()

    # ═════════════════════ الرانك ═════════════════════
    def points_of(self, gid, uid) -> int:
        return sum(PTS.get(i, 0) for i, (st, _) in self.done.get((gid, uid), {}).items() if st == 2 and i in PTS)

    async def position(self, gid, uid, mine: int) -> int:
        hit = self.board.get(gid)
        if not hit or time.time() - hit[0] > 300:
            await db._ensure_connection()
            async with db.pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT user_id, SUM(CASE substr(ach_id, 1, 1) WHEN 'e' THEN 1 WHEN 'm' THEN 2 WHEN 'h' THEN 4 "
                    "WHEN 'x' THEN 10 WHEN 's' THEN 8 ELSE 0 END) AS pts FROM ach_done "
                    "WHERE guild_id = $1 AND stage = 2 AND ach_id NOT LIKE 'q:%' AND ach_id NOT LIKE 'wq:%' GROUP BY user_id", gid)
            hit = (time.time(), {r["user_id"]: int(r["pts"]) for r in rows})
            self.board[gid] = hit
        return 1 + sum(1 for u, p in hit[1].items() if u != uid and p > mine)

    def showcase(self, gid, uid, n=5, chosen=None):
        """شعارات البطاقة: اللي اختارها العضو (من اللي أكملها)، وإلا أهم إنجازاته تلقائياً."""
        done = self.done.get((gid, uid), {})
        picks = [i for i in (chosen or []) if done.get(i, [0])[0] == 2 and i in AD.BY_ID][:n]
        if not picks:
            weight = {"s": 4, "x": 5, "h": 3, "m": 2, "e": 1}
            items = sorted(((weight[i[0]], rec[1], i) for i, rec in done.items() if rec[0] == 2 and i in AD.BY_ID), reverse=True)
            picks = [i for _, _, i in items[:n]]
        return [ra.badge_image(i, 2, False, size=112) for i in picks]

    async def rank_cfg(self, gid, uid) -> dict:
        """إعدادات بطاقة الرانك المحفوظة: theme, bg, accent, badges."""
        c = await db.kv_get(gid, "rank_cfg", uid, default=None)
        if c is None:
            old = await db.kv_get(gid, "ach_theme", uid, default=None)
            c = {"theme": old} if old else {}
        return c

    async def build_card(self, guild, member, cfg=None):
        gid, uid = guild.id, member.id
        await self.load(gid, uid)
        cfg = cfg if cfg is not None else await self.rank_cfg(gid, uid)
        theme_key = cfg.get("theme") if cfg.get("theme") in ra.THEMES else ra.DEFAULT_THEME
        info = await decor.build_info(self.bot, guild, member, want_banner=False)
        ud = await db.get_user_data(gid, uid)
        pts = self.points_of(gid, uid)
        done = sum(1 for i, r in self.done[(gid, uid)].items() if r[0] == 2 and i in AD.BY_ID)
        bg = info["eq_bg"]
        if cfg.get("bg"):
            owned = await db.get_user_items(gid, uid)
            if cfg["bg"] in owned:
                bg = cfg["bg"]
        accent = tuple(cfg["accent"]) if cfg.get("accent") else info["accent"]
        data = dict(name=info["name"], avatar=info["avatar"], level=info["level"], into=info["into"], need=info["need"],
                    rank_tier=AD.rank_tier(pts), rank_pos=await self.position(gid, uid, pts),
                    voice_hours=ud["voice_time_seconds"] / 3600, messages=info["messages"],
                    ach_count=done, ach_total=len(AD.ACHIEVEMENTS), bg=bg, accent=accent)
        shows = self.showcase(gid, uid, chosen=cfg.get("badges"))
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: ra.render_rank_sync(data, theme_key, shows))

    @app_commands.command(name="rank", description="بطاقة الرانك: مستواك وإنجازاتك وترتيبك")
    @app_commands.guild_only()
    async def rank(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        key, now = (interaction.guild_id, interaction.user.id), time.time()
        left = 20 - (now - self._cd.get(key, 0))
        if left > 0:
            return await reply(interaction, f"⏳ انتظر الكولداون يخلص (باقي {int(left) + 1} ثانية).", ephemeral=True)
        self._cd[key] = now
        target = member or interaction.user
        if target.bot:
            return await reply(interaction, "❌ البوتات ما عندها رانك.", ephemeral=True)
        if not interaction.response.is_done():
            await interaction.response.defer()
        png = await self.build_card(interaction.guild, target, await self.rank_cfg(interaction.guild_id, target.id))
        view = RankView(self, interaction.user.id, target)
        view.message = await interaction.followup.send(file=discord.File(io.BytesIO(png), filename="rank.png"), view=view, wait=True)

    # ═════════════════════ /achievements ═════════════════════
    async def grid(self, guild, member, tier: str, page: int):
        gid, uid = guild.id, member.id
        await self.load(gid, uid)
        stats, done = self.stats[(gid, uid)], self.done[(gid, uid)]
        items = [a for a in AD.ACHIEVEMENTS if a["tier"] == tier]
        pages = max(1, (len(items) + 19) // 20)
        page = max(0, min(page, pages - 1))
        cells = []
        for a in items[page * 20:(page + 1) * 20]:
            stage = done.get(a["id"], [0])[0]
            prog = stats.get(a["key"], 0)
            hidden = a["secret"] and stage < 2
            cells.append(dict(
                img=ra.badge_image(a["id"], stage, stage == 0, a["secret"], 104), name="مهمة سرية" if hidden else a["name"],
                line="؟؟؟" if hidden else ("مكتمل ✓" if stage == 2 else f"{min(prog, a['target']):,}/{a['target']:,}"),
                frac=1 if stage == 2 else (0 if hidden else min(1, prog / a["target"])), done=stage == 2,
                color=AD.TIERS[tier]["color"]))
        total = sum(1 for a in items if done.get(a["id"], [0])[0] == 2)
        loop = asyncio.get_running_loop()
        title = f"إنجازات {AD.TIERS[tier]['ar']} — {total}/{len(items)}"
        png = await loop.run_in_executor(None, lambda: ra.render_grid_sync(title, f"{member.display_name} • صفحة {page + 1}/{pages}", cells))
        return png, page, pages

    @app_commands.command(name="achievements", description="إنجازاتك وشعاراتك وتقدمك")
    @app_commands.guild_only()
    async def achievements(self, interaction: discord.Interaction, member: Optional[discord.Member] = None):
        target = member or interaction.user
        if target.bot:
            return await reply(interaction, "❌ البوتات ما عندها إنجازات.", ephemeral=True)
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        await self.show_achievements(interaction, target, "easy", 0)

    async def show_achievements(self, interaction, target, tier, page):
        png, page, pages = await self.grid(interaction.guild, target, tier, page)
        done = self.done[(interaction.guild_id, target.id)]
        counts = {t: sum(1 for a in AD.ACHIEVEMENTS if a["tier"] == t and done.get(a["id"], [0])[0] == 2) for t in AD.TIER_ORDER}
        emb = discord.Embed(title=f"🏆 إنجازات {target.display_name}", color=discord.Color.gold(), description=" • ".join(
            f"{TIER_EMOJI[t]} {AD.TIERS[t]['ar']} **{counts[t]}/{sum(1 for a in AD.ACHIEVEMENTS if a['tier'] == t)}**"
            for t in AD.TIER_ORDER))
        emb.set_image(url="attachment://achievements.png")
        view = AchView(self, interaction.user.id, target, tier, page, pages)
        await edit_reply(interaction, content=None, embed=emb, view=view,
                         attachments=[discord.File(io.BytesIO(png), filename="achievements.png")])

    # ═════════════════════ شرح الإنجازات ═════════════════════
    async def show_guide(self, interaction, tier, page, edit=False):
        guild = interaction.guild
        cfg = await self.cfg(guild.id)
        explicit = cfg["channels"]
        items = [a for a in AD.ACHIEVEMENTS if a["tier"] == tier]
        per = 13
        pages = max(1, (len(items) + per - 1) // per)
        page = max(0, min(page, pages - 1))
        lines = []
        for a in items[page * per:(page + 1) * per]:
            hint = ""
            if "@" in a["key"]:
                role = a["key"].split("@", 1)[1]
                cid = explicit.get(role) or next((c for c, r in self.detect(guild).items() if r == role), 0)
                hint = f" (في <#{cid}>)" if cid else ""
            extra = " ↔️ شعار عند النصف وشعار عند الاكتمال" if a["two_stage"] else ""
            lines.append(f"**{a['name']}** — {a['desc']}{hint}\n└ 💰 {money(a['tokens'])} • ✨ {a['xp']} XP{extra}")
        emb = discord.Embed(title=f"📖 شرح الإنجازات — {AD.TIERS[tier]['ar']} ({page + 1}/{pages})", color=discord.Color.from_rgb(*AD.TIERS[tier]["color"]),
                            description="\n".join(lines))
        emb.set_footer(text="🕵️ فيه 5 إنجازات سرية، اكتشفها بنفسك! • الرسائل تُحسب مرة كل 3 ثواني")
        view = GuideView(self, interaction.user.id, tier, page, pages)
        if edit:
            await edit_reply(interaction, embed=emb, view=view)
        else:
            await reply(interaction, embed=emb, view=view, ephemeral=True)

    # ═════════════════════ /quests ═════════════════════
    @app_commands.command(name="quests", description="مهامك اليومية والأسبوعية وجوائزها")
    @app_commands.guild_only()
    async def quests(self, interaction: discord.Interaction):
        gid, uid = interaction.guild_id, interaction.user.id
        await self.load(gid, uid)
        stats, done = self.stats[(gid, uid)], self.done[(gid, uid)]
        now = datetime.now(TZ)
        emb = discord.Embed(title="📅 مهامك", color=discord.Color.blurple())
        for kind, period, pool, count, xp, bonus, title, pre, ends in (
                ("q", day_key(now), AD.DAILY_POOL, AD.DAILY_COUNT, AD.DAILY_XP, AD.DAILY_BONUS, "☀️ اليومية", "d",
                 int((now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).timestamp())),
                ("wq", week_key(now), AD.WEEKLY_POOL, AD.WEEKLY_COUNT, AD.WEEKLY_XP, AD.WEEKLY_BONUS, "🗓️ الأسبوعية", "w",
                 int((now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=7 - now.weekday())).timestamp()))):
            lines = []
            for i, (key, target, name, tokens) in enumerate(self.picks(gid, uid, period, pool, count)):
                got = done.get(f"{kind}:{period}:{i}", [0])[0] == 2
                prog = min(target, stats.get(f"{pre}:{period}:{key}", 0))
                lines.append(f"{'✅' if got else '▫️'} **{name}**\n{bar(prog / target)} `{prog}/{target}` • 💰 {money(tokens)} • ✨ {xp}")
            all_done = done.get(f"{kind}:{period}:bonus", [0])[0] == 2
            lines.append(f"{'✅' if all_done else '🎁'} مكافأة إكمال الكل: 💰 {money(bonus[0])} • ✨ {bonus[1]}")
            emb.add_field(name=f"{title} — تتجدد <t:{ends}:R>", value="\n".join(lines), inline=False)
        emb.set_footer(text="التقدم يُحسب تلقائياً، والجوائز توصل لحظة الإكمال")
        await reply(interaction, embed=emb, ephemeral=True)


class RankView(discord.ui.View):
    def __init__(self, cog, owner_id, target):
        super().__init__(timeout=300)
        self.cog, self.owner_id, self.target, self.message = cog, owner_id, target, None

    @discord.ui.button(label="الإنجازات", emoji="🏆", style=discord.ButtonStyle.primary)
    async def open_ach(self, interaction: discord.Interaction, button):
        if not interaction.response.is_done():
            await interaction.response.defer(ephemeral=True)
        await self.cog.show_achievements(interaction, self.target, "easy", 0)

    @discord.ui.button(label="تحرير بطاقتي", emoji="🎨", style=discord.ButtonStyle.secondary)
    async def edit_card(self, interaction: discord.Interaction, button):
        if interaction.user.id != self.owner_id:
            return await reply(interaction, "❌ افتح /rank لنفسك عشان تحرر بطاقتك.", ephemeral=True)
        await interaction.client.get_cog("RankEdit").open(interaction)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


class GuideView(discord.ui.View):
    def __init__(self, cog, uid, tier, page, pages):
        super().__init__(timeout=300)
        self.cog, self.uid, self.tier = cog, uid, tier
        sel = discord.ui.Select(placeholder="اختر المستوى", row=0, options=[
            discord.SelectOption(label=AD.TIERS[t]["ar"], value=t, emoji=TIER_EMOJI[t], default=(t == tier))
            for t in AD.TIER_ORDER if t != "secret"])

        async def picked(i):
            await self.go(i, sel.values[0], 0)

        sel.callback = picked
        self.add_item(sel)
        for label, d, off in (("◀ السابق", -1, page <= 0), ("التالي ▶", 1, page >= pages - 1)):
            b = discord.ui.Button(label=label, row=1, disabled=off)

            async def step(i, d=d, page=page):
                await self.go(i, self.tier, page + d)

            b.callback = step
            self.add_item(b)

    async def go(self, i, tier, page):
        if i.user.id != self.uid:
            return await reply(i, "❌ افتح /achievements لنفسك.", ephemeral=True)
        await self.cog.show_guide(i, tier, page, edit=True)


class AchView(discord.ui.View):
    def __init__(self, cog, viewer_id, target, tier, page, pages):
        super().__init__(timeout=300)
        self.cog, self.viewer_id, self.target, self.tier, self.page = cog, viewer_id, target, tier, page
        sel = discord.ui.Select(placeholder="اختر المستوى", row=0, options=[
            discord.SelectOption(label=AD.TIERS[t]["ar"], value=t, emoji=TIER_EMOJI[t], default=(t == tier)) for t in AD.TIER_ORDER])

        async def picked(i):
            await self.go(i, sel.values[0], 0)

        sel.callback = picked
        self.add_item(sel)
        for label, delta, disabled in (("◀ السابق", -1, page <= 0), ("التالي ▶", 1, page >= pages - 1)):
            b = discord.ui.Button(label=label, row=1, disabled=disabled)

            async def step(i, d=delta):
                await self.go(i, self.tier, self.page + d)

            b.callback = step
            self.add_item(b)
        guide = discord.ui.Button(label="شرح الإنجازات", emoji="📖", style=discord.ButtonStyle.success, row=1)

        async def explain(i):
            await self.cog.show_guide(i, tier if tier != "secret" else "easy", 0)

        guide.callback = explain
        self.add_item(guide)

    async def go(self, i: discord.Interaction, tier, page):
        if i.user.id != self.viewer_id:
            return await reply(i, "❌ افتح /achievements لنفسك.", ephemeral=True)
        if not i.response.is_done():
            await i.response.defer()
        await self.cog.show_achievements(i, self.target, tier, page)


async def setup(bot):
    await bot.add_cog(Achievements(bot))
