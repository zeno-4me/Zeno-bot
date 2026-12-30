"""
سجلات السيرفر الشاملة (Audit Log):
  • تنبني تلقائياً من لوحة التحكم (الإدارة ← السجلات): كاتيجوري مخفي عن الجميع ما عدا الرتب الإدارية والعليا.
  • تتبع كل حركة في السيرفر ما عدا إرسال الرسائل: تعديل/حذف رسائل، تفاعلات، أعضاء، رتب، رومات، صوت،
    إعدادات السيرفر، إيموجيات، دعوات، ... مع اسم المنفّذ (من سجل التدقيق الرسمي لديسكورد).
  • تتبع البوت: أوامر الإدارة (سلاش ونصي + محاولات الرفض) وتعديلات لوحة التحكم.
"""
import asyncio
import collections
import io
from datetime import timedelta
from typing import Optional

import discord
from discord.ext import commands

import delete_ctx
from database import db

A = discord.AuditLogAction

# مفتاح القسم -> (اسم الروم، العنوان، الوصف)
LOG_SECTIONS = {
    "messages":     ("📝-الرسائل", "الرسائل", "تعديل وحذف الرسائل"),
    "reactions":    ("😀-التفاعلات", "التفاعلات", "إضافة وإزالة التفاعلات"),
    "members":      ("👥-الأعضاء", "الأعضاء", "دخول وخروج، الألقاب، الصور، إضافة البوتات"),
    "moderation":   ("🔨-العقوبات", "العقوبات", "حظر، فك حظر، طرد، كتم"),
    "member_roles": ("🎖️-رتب-الأعضاء", "رتب الأعضاء", "إعطاء وسحب الرتب من الأعضاء"),
    "roles":        ("🏷️-الرتب", "الرتب", "إنشاء وحذف وتعديل الرتب"),
    "channels":     ("📺-الرومات", "الرومات", "الرومات والكاتيجوريات والثريدات والصلاحيات"),
    "voice":        ("🔊-الصوت", "الصوت", "دخول وخروج ونقل وكتم الصوت"),
    "server":       ("⚙️-السيرفر", "السيرفر", "إعدادات السيرفر، إيموجي، ستيكرز، دعوات، ويبهوك، فعاليات، أوتو مود"),
    "commands":     ("🤖-أوامر-الإدارة", "أوامر الإدارة", "استخدام الأوامر الإدارية ومحاولات الرفض"),
    "dashboard":    ("🛠️-لوحة-التحكم", "لوحة التحكم والبوت", "تعديلات اللوحة وحركات البوت (المتجر...)"),
}

GREEN, RED, ORANGE, BLUE, GREY = (discord.Color.green(), discord.Color.red(), discord.Color.orange(),
                                  discord.Color.blurple(), discord.Color.dark_grey())

PERM_AR = {
    "create_instant_invite": "إنشاء دعوة", "kick_members": "طرد الأعضاء", "ban_members": "حظر الأعضاء",
    "administrator": "مدير", "manage_channels": "إدارة القنوات", "manage_guild": "إدارة السيرفر",
    "add_reactions": "إضافة تفاعلات", "view_audit_log": "عرض سجل التدقيق", "priority_speaker": "أولوية التحدث",
    "stream": "بث", "view_channel": "عرض القناة", "send_messages": "إرسال رسائل", "send_tts_messages": "رسائل TTS",
    "manage_messages": "إدارة الرسائل", "embed_links": "تضمين روابط", "attach_files": "إرفاق ملفات",
    "read_message_history": "قراءة السجل", "mention_everyone": "منشن الكل", "use_external_emojis": "إيموجي خارجية",
    "view_guild_insights": "إحصائيات السيرفر", "connect": "اتصال صوتي", "speak": "تحدث", "mute_members": "كتم صوتي",
    "deafen_members": "تصميم صوتي", "move_members": "نقل الأعضاء", "use_voice_activation": "كشف الصوت",
    "change_nickname": "تغيير اللقب", "manage_nicknames": "إدارة الألقاب", "manage_roles": "إدارة الرتب",
    "manage_webhooks": "إدارة الويبهوك", "manage_expressions": "إدارة الإيموجي", "use_application_commands": "أوامر التطبيقات",
    "request_to_speak": "طلب التحدث", "manage_events": "إدارة الفعاليات", "manage_threads": "إدارة الثريدات",
    "create_public_threads": "ثريدات عامة", "create_private_threads": "ثريدات خاصة", "external_stickers": "ستيكرز خارجية",
    "send_messages_in_threads": "رسائل بالثريدات", "use_embedded_activities": "الأنشطة", "moderate_members": "كتم الأعضاء (تايم أوت)",
    "use_soundboard": "لوحة الأصوات", "send_voice_messages": "رسائل صوتية", "create_polls": "إنشاء استطلاعات",
    "send_polls": "إرسال استطلاعات",
}


def pname(n: str) -> str:
    return PERM_AR.get(n, n)


def clip(text, n: int = 1000) -> str:
    text = str(text) if text is not None else ""
    return text if len(text) <= n else text[: n - 1] + "…"


def uref(uid) -> str:
    return f"<@{uid}> (`{uid}`)"


def make(title: str, color, desc: Optional[str] = None, fields=(), footer: Optional[str] = None) -> discord.Embed:
    emb = discord.Embed(title=title, description=clip(desc, 3900) if desc else None, color=color,
                        timestamp=discord.utils.utcnow())
    for name, value, inline in fields:
        if value:
            emb.add_field(name=name, value=clip(value), inline=inline)
    if footer:
        emb.set_footer(text=footer)
    return emb


def perms_diff(before: discord.Permissions, after: discord.Permissions):
    add = [pname(n) for n, v in after if v and not getattr(before, n)]
    rem = [pname(n) for n, v in before if v and not getattr(after, n)]
    return add, rem


def _state(v) -> str:
    return "✅" if v is True else ("❌" if v is False else "➖")


def ow_diff(before: dict, after: dict) -> list:
    lines = []
    for t in list(before) + [x for x in after if x not in before]:
        label = getattr(t, "mention", None) or str(t)
        b, a = before.get(t), after.get(t)
        if b is None:
            lines.append(f"➕ صلاحيات خاصة جديدة لـ {label}")
        elif a is None:
            lines.append(f"➖ أُزيلت صلاحيات {label}")
        elif b != a:
            bp, ap = dict(iter(b)), dict(iter(a))
            ch = [f"{pname(n)}: {_state(bp.get(n))}→{_state(ap[n])}" for n in ap if bp.get(n) != ap[n]]
            lines.append(f"✏️ {label}: " + "، ".join(ch[:10]))
    return lines


def fmt_val(v) -> str:
    if v is None or v == "":
        return "—"
    if isinstance(v, bool):
        return "✅" if v else "❌"
    if isinstance(v, (discord.abc.GuildChannel, discord.Role, discord.Member, discord.User)):
        return getattr(v, "mention", str(v))
    if hasattr(v, "name") and hasattr(v, "value") and not isinstance(v, (str, int)):
        return f"`{v.name}`"
    return f"`{clip(v, 80)}`"


SETTING_AR = {
    "welcome_config": "الترحيب والمغادرة", "level_config": "اللفل والخبرة", "messages_config": "الرسائل التلقائية",
    "shop_config": "المتجر", "games_config": "الألعاب", "events_config": "الأحداث", "link_embed_config": "تحويل روابط السوشل", "admin_config": "الإدارة",
    "log_channel_id": "قناة السجلات القديمة", "auto_role_id": "الرتبة التلقائية", "automod_enabled": "الحماية العامة",
    "anti_links": "منع الروابط", "anti_invites": "منع الدعوات", "anti_spam": "منع السبام",
    "automod_badwords": "الكلمات الممنوعة", "link_embed_enabled": "تحويل الروابط", "text_xp_enabled": "خبرة الكتابة",
    "voice_xp_enabled": "خبرة الصوت", "text_xp_rate": "معدل خبرة الكتابة", "voice_xp_rate": "معدل خبرة الصوت",
    "level_up_channel_id": "قناة اللفل أب",
}


def diff_values(old, new, path: str = "", out: Optional[list] = None, limit: int = 14) -> list:
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(old, dict) and isinstance(new, dict):
        for k in list(new) + [k for k in old if k not in new]:
            diff_values(old.get(k), new.get(k), f"{path}.{k}" if path else str(k), out, limit)
        return out
    if old == new:
        return out
    last = path.rsplit(".", 1)[-1]
    fmt = (lambda x: f"<@&{x}>") if last.endswith("role_id") or last.endswith("roles") else \
          (lambda x: f"<#{x}>") if last.endswith("channel_id") or last.endswith("channels") else (lambda x: x)
    if isinstance(old, list) or isinstance(new, list):
        o, n = old if isinstance(old, list) else [], new if isinstance(new, list) else []
        try:
            added, removed = [x for x in n if x not in o], [x for x in o if x not in n]
        except Exception:
            added, removed = [], []
        if all(isinstance(x, (int, str)) for x in added + removed) and (added or removed):
            bits = []
            if added:
                bits.append("➕ " + " ".join(str(fmt(x)) for x in added[:8]))
            if removed:
                bits.append("➖ " + " ".join(str(fmt(x)) for x in removed[:8]))
            out.append(f"**{path}**: " + " | ".join(bits))
            return out
        out.append(f"**{path}**: (تغيّرت القائمة)")
        return out
    o = f"`{clip(fmt(old), 60)}`" if old not in (None, "") else "—"
    n = f"`{clip(fmt(new), 60)}`" if new not in (None, "") else "—"
    if last.endswith("role_id") or last.endswith("channel_id"):
        o = fmt(old) if old else "—"
        n = fmt(new) if new else "—"
    out.append(f"**{path}**: {o} ⟵ {n}")
    return out


class AuditLog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=5000)
        self._worker = None
        self._building = set()
        self._rebuild_cd = {}
        self._recent = collections.deque(maxlen=300)   # إدخالات التدقيق الواصلة من البوابة
        self._seen, self._credit = {}, {}              # عدّاد إدخالات حذف الرسائل
        self._del_lock = asyncio.Lock()
        self._del_memo = collections.OrderedDict()

    # ───────────────────────── تشغيل/إيقاف ─────────────────────────
    async def cog_load(self):
        db.setting_hook = self._on_setting
        db.note_hook = self._on_note
        self._worker = asyncio.create_task(self._run())

    async def cog_unload(self):
        if db.setting_hook == self._on_setting:
            db.setting_hook = None
        if db.note_hook == self._on_note:
            db.note_hook = None
        if self._worker:
            self._worker.cancel()

    async def _run(self):
        while True:
            gid, key, emb, files = await self.queue.get()
            try:
                await self._deliver(gid, key, emb, files)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"⚠️ فشل إرسال سجل: {e}")

    # ───────────────────────── البناء ─────────────────────────
    @staticmethod
    def overwrites(guild: discord.Guild, acfg: dict) -> dict:
        ow = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
              guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True,
                                                    read_message_history=True, attach_files=True, manage_channels=True)}
        for rid in set(acfg["staff_roles"]) | set(acfg["senior_roles"]):
            role = guild.get_role(rid)
            if role and not role.is_default():
                ow[role] = discord.PermissionOverwrite(
                    view_channel=True, read_message_history=True, send_messages=False, add_reactions=False,
                    create_public_threads=False, create_private_threads=False, send_messages_in_threads=False)
        return ow

    async def build(self, guild: discord.Guild):
        """ينشئ (أو يكمل) كاتيجوري السجلات وكل رومات الأقسام ويفعّلها. يرجع (نجح؟، رسالة)."""
        me = guild.me
        need = [n for n, ok in (("إدارة القنوات (Manage Channels)", me.guild_permissions.manage_channels),
                                ("إدارة الرتب (Manage Roles)", me.guild_permissions.manage_roles)) if not ok]
        if need:
            return False, "❌ البوت يحتاج صلاحية: " + "، ".join(need)
        if guild.id in self._building:
            return False, "⏳ البناء شغّال الحين، انتظر شوي."
        self._building.add(guild.id)
        try:
            acfg = await db.get_admin_cfg(guild.id)
            lg = acfg["log"]
            ow = self.overwrites(guild, acfg)
            cat = guild.get_channel(lg["category_id"]) if lg["category_id"] else None
            created = []
            if not isinstance(cat, discord.CategoryChannel):
                cat = await guild.create_category("📜 سجلات السيرفر", overwrites=ow, reason="بناء سجلات السيرفر (لوحة الإدارة)")
                created.append("الكاتيجوري")
            else:
                await cat.edit(overwrites=ow, reason="مزامنة صلاحيات السجلات")
            lg["category_id"] = cat.id
            for key, (cname, title, desc) in LOG_SECTIONS.items():
                ch = guild.get_channel(lg["channels"].get(key, 0))
                if isinstance(ch, discord.TextChannel):
                    if ch.category_id != cat.id or ch.overwrites != ow:
                        await ch.edit(category=cat, overwrites=ow, reason="مزامنة صلاحيات السجلات")
                    continue
                ch = await guild.create_text_channel(cname, category=cat, overwrites=ow, topic=desc,
                                                     reason="بناء سجلات السيرفر (لوحة الإدارة)")
                lg["channels"][key] = ch.id
                created.append(title)
            lg["enabled"] = True
            await db.set_admin_cfg(guild.id, acfg, silent=True)
            if not acfg["staff_roles"] and not acfg["senior_roles"]:
                warn = "\n⚠️ ما حددت رتب إدارية بعد، فالسجلات ما يشوفها غير الأدمن. حددها من نفس الشاشة."
            else:
                warn = ""
            return True, (f"✅ تم بناء السجلات ({len(created)} جديد)." if created else "✅ السجلات مكتملة وتمت مزامنة الصلاحيات.") + warn
        except discord.Forbidden:
            return False, "❌ ما قدرت أنشئ الرومات: تأكد إن رتبة البوت عندها صلاحيات كافية."
        except discord.HTTPException as e:
            return False, f"❌ فشل البناء: `{clip(e, 150)}`"
        finally:
            self._building.discard(guild.id)

    async def sync_permissions(self, guild: discord.Guild):
        """يحدّث صلاحيات الكاتيجوري والرومات حسب الرتب الإدارية الحالية (تُستدعى بعد تغيير الرتب)."""
        acfg = await db.get_admin_cfg_ro(guild.id)
        lg = acfg["log"]
        if not lg["category_id"] or guild.id in self._building:
            return
        ow = self.overwrites(guild, acfg)
        self._building.add(guild.id)
        try:
            cat = guild.get_channel(lg["category_id"])
            if cat:
                await cat.edit(overwrites=ow, reason="مزامنة صلاحيات السجلات")
            for cid in lg["channels"].values():
                ch = guild.get_channel(cid)
                if ch:
                    await ch.edit(overwrites=ow, reason="مزامنة صلاحيات السجلات")
        except discord.HTTPException:
            pass
        finally:
            self._building.discard(guild.id)

    # ───────────────────────── الإرسال ─────────────────────────
    async def enabled(self, guild: Optional[discord.Guild], key: str) -> bool:
        if guild is None or guild.id in self._building:
            return False
        lg = (await db.get_admin_cfg_ro(guild.id))["log"]
        return bool(lg["enabled"] and lg["channels"] and key not in lg["disabled"])

    async def log(self, guild: discord.Guild, key: str, emb: discord.Embed, files=()):
        if await self.enabled(guild, key):
            try:
                self.queue.put_nowait((guild.id, key, emb, files))
            except asyncio.QueueFull:
                pass

    async def _deliver(self, gid: int, key: str, emb: discord.Embed, files=()):
        guild = self.bot.get_guild(gid)
        if not guild or gid in self._building:
            return
        lg = (await db.get_admin_cfg_ro(gid))["log"]
        ch = guild.get_channel(lg["channels"].get(key, 0))
        if ch is None:   # انحذف الروم: نعيد بناءه (مرة كل دقيقة بالكثير)
            now = asyncio.get_running_loop().time()
            if now - self._rebuild_cd.get(gid, -999) < 60:
                return
            self._rebuild_cd[gid] = now
            ok, _ = await self.build(guild)
            if not ok:
                return
            lg = (await db.get_admin_cfg_ro(gid))["log"]
            ch = guild.get_channel(lg["channels"].get(key, 0))
        if ch is None:
            return
        try:
            await ch.send(embed=emb)
        except discord.HTTPException:
            return
        for name, data in files:   # كل ملف لحاله عشان ملف كبير ما يضيّع الباقي
            try:
                await ch.send(file=discord.File(io.BytesIO(data), filename=name))
            except discord.HTTPException:
                pass

    def _is_log_channel(self, guild: discord.Guild, channel_id: int) -> bool:
        acfg = db._admin_cache.get(guild.id)
        if not acfg:
            return False
        lg = acfg["log"]
        return channel_id in lg["channels"].values()

    # ───────────────────────── المنفّذ من سجل التدقيق ─────────────────────────
    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        self._recent.appendleft(entry)

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:   # نحفظ العدّادات الحالية عشان ما ننسب حذف قديم
            if not guild.me.guild_permissions.view_audit_log:
                print(f"⚠️ البوت ما عنده صلاحية View Audit Log في {guild.name}: المنفّذ بيظهر مجهول")
                continue
            try:
                async for e in guild.audit_logs(limit=50, action=A.message_delete):
                    self._seen[e.id] = getattr(e.extra, "count", 1)
            except discord.HTTPException:
                pass

    @staticmethod
    def _match(e, guild, actions, target_id) -> bool:
        return (e.guild.id == guild.id and e.action in actions
                and (discord.utils.utcnow() - e.created_at).total_seconds() <= 30
                and (target_id is None or getattr(e.target, "id", None) == target_id))

    async def actor(self, guild: discord.Guild, actions, target_id: Optional[int] = None, delay: float = 1.2):
        """أحدث إدخال تدقيق يطابق الإجراء والهدف (من البوابة أولاً ثم API مع إعادة محاولة)."""
        if not guild.me.guild_permissions.view_audit_log:
            return None
        actions = set(actions if isinstance(actions, (list, tuple, set)) else [actions])
        for wait in (delay, 2.5):
            await asyncio.sleep(wait)
            for e in list(self._recent):
                if self._match(e, guild, actions, target_id):
                    return e
            try:
                async for e in guild.audit_logs(limit=20):
                    if self._match(e, guild, actions, target_id):
                        return e
            except (discord.Forbidden, discord.HTTPException):
                return None
        return None

    async def delete_entry(self, guild, channel_id: int, message_id: int, author_id: Optional[int]):
        """منفّذ حذف رسالة واحدة. Discord يجمع الحذف المتكرر في إدخال واحد ويزيد العدّاد فقط."""
        if message_id not in self._del_memo:
            self._del_memo[message_id] = asyncio.ensure_future(self._delete_entry(guild, channel_id, author_id))
            while len(self._del_memo) > 500:
                self._del_memo.popitem(last=False)
        return await self._del_memo[message_id]

    async def _delete_entry(self, guild, channel_id, author_id):
        if not guild.me.guild_permissions.view_audit_log:
            return None
        for wait in (1.5, 2.5):
            await asyncio.sleep(wait)
            async with self._del_lock:
                try:
                    async for e in guild.audit_logs(limit=15, action=A.message_delete):
                        ch = getattr(e.extra, "channel", None)
                        if not ch or ch.id != channel_id:
                            continue
                        if author_id and getattr(e.target, "id", None) != author_id:
                            continue
                        count = getattr(e.extra, "count", 1)
                        fresh = (discord.utils.utcnow() - e.created_at).total_seconds() < 30
                        prev = self._seen.get(e.id, 0 if fresh else count)
                        self._seen[e.id] = count
                        self._credit[e.id] = self._credit.get(e.id, 0) + max(0, count - prev)
                        if self._credit[e.id] > 0:
                            self._credit[e.id] -= 1
                            return e
                except (discord.Forbidden, discord.HTTPException):
                    return None
        return None

    def who(self, entry) -> str:
        if entry is None:
            return "غير معروف"
        uid = entry.user.id if entry.user else getattr(entry, "user_id", None)
        if not uid:
            return "غير معروف"
        if uid == self.bot.user.id:
            return f"🤖 البوت (<@{uid}>)"
        return uref(uid)

    # ───────────────────────── الرسائل ─────────────────────────
    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        if not payload.guild_id or not payload.data.get("edited_timestamp"):
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild or not await self.enabled(guild, "messages") or self._is_log_channel(guild, payload.channel_id):
            return
        author = (payload.data.get("author") or {}).get("id")
        if author and int(author) == self.bot.user.id:
            return
        after = payload.data.get("content")
        before = payload.cached_message
        if after is None or (before is not None and before.content == after):
            return
        author = author or (before.author.id if before else None)
        link = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
        await self.log(guild, "messages", make(
            "✏️ تعديل رسالة", ORANGE,
            f"**الكاتب:** {uref(author) if author else 'غير معروف'}\n**القناة:** <#{payload.channel_id}> • [الانتقال للرسالة]({link})",
            [("قبل", before.content if before else "*(غير محفوظة بالكاش)*", False), ("بعد", after, False)],
            f"ID الرسالة: {payload.message_id}"))

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild or not await self.enabled(guild, "messages") or self._is_log_channel(guild, payload.channel_id):
            return
        msg = payload.cached_message
        if msg is not None and msg.author.id == self.bot.user.id:
            return
        entry = await self.delete_entry(guild, payload.channel_id, payload.message_id, msg.author.id if msg else None)
        store = self.bot.get_cog("DeleteNotify")
        saved = await store.files_for(payload.message_id) if store else []
        files = "\n".join(a.filename for a in msg.attachments) if msg is not None and msg.attachments else None
        desc = (f"**الكاتب:** {uref(msg.author.id)}\n" if msg else "**الكاتب:** غير معروف (الرسالة غير محفوظة)\n") + \
               f"**القناة:** <#{payload.channel_id}>"
        if entry is not None:
            desc += f"\n**حذفها:** {self.who(entry)}"
            note = delete_ctx.lookup(payload.message_id, payload.channel_id)
            if note and entry.user and entry.user.id == self.bot.user.id:
                desc += f"\n**السبب:** {note}"
        elif msg is not None and guild.me.guild_permissions.view_audit_log:
            desc += f"\n**حذفها:** الأرجح صاحبها {uref(msg.author.id)} (ما فيه إدخال تدقيق)"
        await self.log(guild, "messages", make(
            "🗑️ حذف رسالة", RED, desc,
            [("المحتوى", msg.content if msg and msg.content else None, False), ("مرفقات", files, False)],
            f"ID الرسالة: {payload.message_id}"), saved)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent):
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild or not await self.enabled(guild, "messages") or self._is_log_channel(guild, payload.channel_id):
            return
        entry = await self.actor(guild, A.message_bulk_delete, payload.channel_id)
        lines = [f"**{m.author}**: {clip(m.content or '(بدون نص)', 80)}" for m in (payload.cached_messages or [])[:12]]
        await self.log(guild, "messages", make(
            "🧹 حذف جماعي للرسائل", RED,
            f"**العدد:** {len(payload.message_ids)}\n**القناة:** <#{payload.channel_id}>\n**المنفّذ:** {self.who(entry)}",
            [("عينة من الرسائل المحفوظة", "\n".join(lines), False)]))

    # ───────────────────────── التفاعلات ─────────────────────────
    async def _reaction(self, payload, title, color):
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if not guild or not await self.enabled(guild, "reactions") or self._is_log_channel(guild, payload.channel_id):
            return
        link = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
        await self.log(guild, "reactions", make(
            title, color, f"**العضو:** {uref(payload.user_id)}\n**التفاعل:** {payload.emoji}\n"
                          f"**القناة:** <#{payload.channel_id}> • [الانتقال للرسالة]({link})"))

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        await self._reaction(payload, "➕ إضافة تفاعل", GREEN)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        await self._reaction(payload, "➖ إزالة تفاعل", ORANGE)

    @commands.Cog.listener()
    async def on_raw_reaction_clear(self, payload):
        if not payload.guild_id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild and await self.enabled(guild, "reactions"):
            link = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{payload.message_id}"
            await self.log(guild, "reactions", make("🧹 مسح كل التفاعلات", RED,
                                                    f"**القناة:** <#{payload.channel_id}> • [الانتقال للرسالة]({link})"))

    # ───────────────────────── الأعضاء ─────────────────────────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        guild = member.guild
        if not await self.enabled(guild, "members"):
            return
        desc = f"**العضو:** {uref(member.id)}\n**أنشأ حسابه:** {discord.utils.format_dt(member.created_at, 'R')}"
        if member.bot:
            e = await self.actor(guild, A.bot_add, member.id)
            desc += f"\n🤖 **بوت** — أضافه: {self.who(e)}"
        emb = make("📥 دخل السيرفر", GREEN, desc, footer=f"عدد الأعضاء: {guild.member_count}")
        emb.set_thumbnail(url=member.display_avatar.url)
        await self.log(guild, "members", emb)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        guild = member.guild
        roles = " ".join(r.mention for r in member.roles[1:][:20]) or None
        if await self.enabled(guild, "members"):
            emb = make("📤 غادر السيرفر", ORANGE,
                       f"**العضو:** {uref(member.id)}\n**انضم:** "
                       f"{discord.utils.format_dt(member.joined_at, 'R') if member.joined_at else '—'}",
                       [("الرتب", roles, False)], f"عدد الأعضاء: {guild.member_count}")
            emb.set_thumbnail(url=member.display_avatar.url)
            await self.log(guild, "members", emb)
        if await self.enabled(guild, "moderation"):
            e = await self.actor(guild, A.kick, member.id)
            if e is not None:
                await self.log(guild, "moderation", make(
                    "👢 طرد عضو", RED, f"**العضو:** {uref(member.id)}\n**المنفّذ:** {self.who(e)}",
                    [("السبب", e.reason, False)]))

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user):
        if not await self.enabled(guild, "moderation"):
            return
        e = await self.actor(guild, A.ban, user.id)
        await self.log(guild, "moderation", make(
            "🔨 حظر عضو", RED, f"**العضو:** {uref(user.id)}\n**المنفّذ:** {self.who(e)}", [("السبب", e.reason if e else None, False)]))

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user):
        if not await self.enabled(guild, "moderation"):
            return
        e = await self.actor(guild, A.unban, user.id)
        await self.log(guild, "moderation", make(
            "🔓 فك حظر", GREEN, f"**العضو:** {uref(user.id)}\n**المنفّذ:** {self.who(e)}", [("السبب", e.reason if e else None, False)]))

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild = after.guild
        if before.nick != after.nick and await self.enabled(guild, "members"):
            e = await self.actor(guild, A.member_update, after.id)
            await self.log(guild, "members", make(
                "📝 تغيير لقب", BLUE, f"**العضو:** {uref(after.id)}\n**المنفّذ:** {self.who(e)}",
                [("قبل", before.nick or "—", True), ("بعد", after.nick or "—", True)]))
        if before.guild_avatar != after.guild_avatar and await self.enabled(guild, "members"):
            await self.log(guild, "members", make("🖼️ تغيير صورة السيرفر للعضو", BLUE, f"**العضو:** {uref(after.id)}"))
        if before.roles != after.roles and await self.enabled(guild, "member_roles"):
            added = [r for r in after.roles if r not in before.roles]
            removed = [r for r in before.roles if r not in after.roles]
            e = await self.actor(guild, A.member_role_update, after.id)
            await self.log(guild, "member_roles", make(
                "🎖️ تغيير رتب عضو", BLUE, f"**العضو:** {uref(after.id)}\n**المنفّذ:** {self.who(e)}",
                [("➕ أُضيفت", " ".join(r.mention for r in added), False), ("➖ أُزيلت", " ".join(r.mention for r in removed), False)]))
        if before.timed_out_until != after.timed_out_until and await self.enabled(guild, "moderation"):
            e = await self.actor(guild, A.member_update, after.id)
            if after.timed_out_until:
                await self.log(guild, "moderation", make(
                    "⏳ كتم عضو (تايم أوت)", ORANGE,
                    f"**العضو:** {uref(after.id)}\n**ينتهي:** {discord.utils.format_dt(after.timed_out_until, 'R')}\n**المنفّذ:** {self.who(e)}",
                    [("السبب", e.reason if e else None, False)]))
            else:
                await self.log(guild, "moderation", make(
                    "🔊 فك كتم", GREEN, f"**العضو:** {uref(after.id)}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_user_update(self, before: discord.User, after: discord.User):
        changes = []
        if before.name != after.name:
            changes.append(("اسم المستخدم", f"{before.name} ⟵ {after.name}", False))
        if before.global_name != after.global_name:
            changes.append(("الاسم المعروض", f"{before.global_name or '—'} ⟵ {after.global_name or '—'}", False))
        if before.avatar != after.avatar:
            changes.append(("الصورة", "تغيّرت الصورة الشخصية", False))
        if not changes:
            return
        for g in self.bot.guilds:
            if g.get_member(after.id) and await self.enabled(g, "members"):
                await self.log(g, "members", make("👤 تغيير حساب عضو", BLUE, f"**العضو:** {uref(after.id)}", changes))

    # ───────────────────────── الرتب ─────────────────────────
    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        if not await self.enabled(role.guild, "roles"):
            return
        e = await self.actor(role.guild, A.role_create, role.id)
        await self.log(role.guild, "roles", make(
            "🏷️ إنشاء رتبة", GREEN, f"**الرتبة:** {role.mention} (`{role.id}`)\n**الاسم:** {role.name}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        if not await self.enabled(role.guild, "roles"):
            return
        e = await self.actor(role.guild, A.role_delete, role.id)
        await self.log(role.guild, "roles", make(
            "🗑️ حذف رتبة", RED, f"**الاسم:** {role.name} (`{role.id}`)\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role):
        if not await self.enabled(after.guild, "roles"):
            return
        ch = []
        if before.name != after.name:
            ch.append(f"**الاسم:** `{before.name}` ⟵ `{after.name}`")
        if before.color != after.color:
            ch.append(f"**اللون:** `{before.color}` ⟵ `{after.color}`")
        if before.hoist != after.hoist:
            ch.append(f"**عرض منفصل:** {fmt_val(before.hoist)} ⟵ {fmt_val(after.hoist)}")
        if before.mentionable != after.mentionable:
            ch.append(f"**قابلة للمنشن:** {fmt_val(before.mentionable)} ⟵ {fmt_val(after.mentionable)}")
        if before.icon != after.icon:
            ch.append("**الأيقونة:** تغيّرت")
        add, rem = perms_diff(before.permissions, after.permissions)
        if add:
            ch.append("**➕ صلاحيات:** " + "، ".join(add[:15]))
        if rem:
            ch.append("**➖ صلاحيات:** " + "، ".join(rem[:15]))
        if not ch:
            return
        e = await self.actor(after.guild, A.role_update, after.id)
        await self.log(after.guild, "roles", make(
            "🏷️ تعديل رتبة", ORANGE, f"**الرتبة:** {after.mention} (`{after.id}`)\n**المنفّذ:** {self.who(e)}\n\n" + "\n".join(ch)))

    # ───────────────────────── الرومات والثريدات ─────────────────────────
    @staticmethod
    def _ctype(ch) -> str:
        return {discord.ChannelType.text: "نصي", discord.ChannelType.voice: "صوتي", discord.ChannelType.category: "كاتيجوري",
                discord.ChannelType.news: "إعلانات", discord.ChannelType.stage_voice: "ستيج",
                discord.ChannelType.forum: "فورم"}.get(ch.type, str(ch.type))

    @commands.Cog.listener()
    async def on_guild_channel_create(self, ch):
        if not await self.enabled(ch.guild, "channels"):
            return
        e = await self.actor(ch.guild, A.channel_create, ch.id)
        await self.log(ch.guild, "channels", make(
            "📺 إنشاء روم", GREEN,
            f"**الروم:** {ch.mention} (`{ch.id}`)\n**النوع:** {self._ctype(ch)}\n"
            f"**الكاتيجوري:** {ch.category.name if getattr(ch, 'category', None) else '—'}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, ch):
        if not await self.enabled(ch.guild, "channels"):
            return
        e = await self.actor(ch.guild, A.channel_delete, ch.id)
        await self.log(ch.guild, "channels", make(
            "🗑️ حذف روم", RED, f"**الاسم:** {ch.name} (`{ch.id}`)\n**النوع:** {self._ctype(ch)}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before, after):
        if not await self.enabled(after.guild, "channels"):
            return
        ch = []
        for attr, label in (("name", "الاسم"), ("topic", "الموضوع"), ("nsfw", "مقيد عمرياً"), ("slowmode_delay", "الوضع البطيء (ث)"),
                            ("bitrate", "جودة الصوت"), ("user_limit", "حد المستخدمين"), ("rtc_region", "المنطقة"),
                            ("default_auto_archive_duration", "أرشفة الثريدات (د)")):
            b, a = getattr(before, attr, None), getattr(after, attr, None)
            if b != a:
                ch.append(f"**{label}:** {fmt_val(b)} ⟵ {fmt_val(a)}")
        if getattr(before, "category_id", None) != getattr(after, "category_id", None):
            ch.append(f"**الكاتيجوري:** {before.category.name if getattr(before, 'category', None) else '—'} ⟵ "
                      f"{after.category.name if getattr(after, 'category', None) else '—'}")
        ows = ow_diff(before.overwrites, after.overwrites)
        if not ch and not ows:
            return
        e = await self.actor(after.guild, {A.channel_update, A.overwrite_create, A.overwrite_update, A.overwrite_delete}, after.id)
        await self.log(after.guild, "channels", make(
            "📺 تعديل روم", ORANGE, f"**الروم:** {after.mention} (`{after.id}`)\n**المنفّذ:** {self.who(e)}",
            [("التغييرات", "\n".join(ch), False), ("الصلاحيات", "\n".join(ows[:10]), False)]))

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        if await self.enabled(thread.guild, "channels"):
            e = await self.actor(thread.guild, A.thread_create, thread.id)
            await self.log(thread.guild, "channels", make(
                "🧵 إنشاء ثريد", GREEN, f"**الثريد:** {thread.mention} (`{thread.id}`)\n**في:** <#{thread.parent_id}>\n"
                                        f"**المنشئ:** {uref(thread.owner_id) if thread.owner_id else self.who(e)}"))

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread):
        if await self.enabled(thread.guild, "channels"):
            e = await self.actor(thread.guild, A.thread_delete, thread.id)
            await self.log(thread.guild, "channels", make(
                "🗑️ حذف ثريد", RED, f"**الاسم:** {thread.name} (`{thread.id}`)\n**في:** <#{thread.parent_id}>\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread):
        if not await self.enabled(after.guild, "channels"):
            return
        ch = []
        for attr, label in (("name", "الاسم"), ("archived", "مؤرشف"), ("locked", "مقفل"), ("slowmode_delay", "الوضع البطيء (ث)")):
            b, a = getattr(before, attr, None), getattr(after, attr, None)
            if b != a:
                ch.append(f"**{label}:** {fmt_val(b)} ⟵ {fmt_val(a)}")
        if ch:
            e = await self.actor(after.guild, A.thread_update, after.id)
            await self.log(after.guild, "channels", make(
                "🧵 تعديل ثريد", ORANGE, f"**الثريد:** {after.mention}\n**المنفّذ:** {self.who(e)}\n\n" + "\n".join(ch)))

    # ───────────────────────── الصوت ─────────────────────────
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        guild = member.guild
        if not await self.enabled(guild, "voice"):
            return
        ev = []
        if before.channel != after.channel:
            if before.channel is None:
                ev.append(("🔊 دخول صوتي", GREEN, f"دخل {after.channel.mention}"))
            elif after.channel is None:
                ev.append(("🔇 خروج صوتي", ORANGE, f"خرج من {before.channel.mention}"))
            else:
                ev.append(("🔀 نقل صوتي", BLUE, f"{before.channel.mention} ⟵ {after.channel.mention}"))
        if before.mute != after.mute:
            ev.append(("🎙️ كتم من السيرفر" if after.mute else "🎙️ فك كتم من السيرفر", ORANGE, "بواسطة إداري"))
        if before.deaf != after.deaf:
            ev.append(("🎧 تصميم من السيرفر" if after.deaf else "🎧 فك تصميم من السيرفر", ORANGE, "بواسطة إداري"))
        if before.self_stream != after.self_stream:
            ev.append(("📺 بدأ بث" if after.self_stream else "📺 أنهى البث", BLUE, ""))
        if before.self_video != after.self_video:
            ev.append(("📹 فتح الكاميرا" if after.self_video else "📹 أغلق الكاميرا", BLUE, ""))
        for title, color, text in ev:
            await self.log(guild, "voice", make(title, color, f"**العضو:** {uref(member.id)}" + (f"\n{text}" if text else "")))

    # ───────────────────────── السيرفر ─────────────────────────
    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild):
        if not await self.enabled(after, "server"):
            return
        ch = []
        for attr, label in (("name", "الاسم"), ("description", "الوصف"), ("afk_channel", "روم AFK"), ("afk_timeout", "مهلة AFK (ث)"),
                            ("system_channel", "روم النظام"), ("rules_channel", "روم القوانين"),
                            ("public_updates_channel", "روم التحديثات"), ("verification_level", "مستوى التحقق"),
                            ("default_notifications", "الإشعارات الافتراضية"), ("explicit_content_filter", "فلتر المحتوى"),
                            ("mfa_level", "التحقق بخطوتين"), ("owner_id", "المالك"), ("preferred_locale", "اللغة"),
                            ("vanity_url_code", "الرابط المخصص"), ("premium_progress_bar_enabled", "شريط البوست")):
            b, a = getattr(before, attr, None), getattr(after, attr, None)
            if b != a:
                if hasattr(b, "name") and not hasattr(b, "mention"):
                    b = b.name
                if hasattr(a, "name") and not hasattr(a, "mention"):
                    a = a.name
                if attr == "owner_id":
                    b, a = f"<@{b}>", f"<@{a}>"
                    ch.append(f"**{label}:** {b} ⟵ {a}")
                else:
                    ch.append(f"**{label}:** {fmt_val(b)} ⟵ {fmt_val(a)}")
        for attr, label in (("icon", "الشعار"), ("banner", "البانر"), ("splash", "خلفية الدعوة")):
            if getattr(before, attr) != getattr(after, attr):
                ch.append(f"**{label}:** تغيّر")
        if not ch:
            return
        e = await self.actor(after, A.guild_update)
        await self.log(after, "server", make("⚙️ تعديل السيرفر", ORANGE, f"**المنفّذ:** {self.who(e)}\n\n" + "\n".join(ch)))

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before, after):
        if not await self.enabled(guild, "server"):
            return
        b, a = {x.id: x for x in before}, {x.id: x for x in after}
        ch = [f"➕ {x} `{x.name}`" for i, x in a.items() if i not in b]
        ch += [f"➖ `{x.name}`" for i, x in b.items() if i not in a]
        ch += [f"✏️ `{b[i].name}` ⟵ `{x.name}`" for i, x in a.items() if i in b and b[i].name != x.name]
        if ch:
            e = await self.actor(guild, {A.emoji_create, A.emoji_update, A.emoji_delete})
            await self.log(guild, "server", make("😀 تغيير الإيموجي", BLUE, f"**المنفّذ:** {self.who(e)}\n\n" + "\n".join(ch[:20])))

    @commands.Cog.listener()
    async def on_guild_stickers_update(self, guild: discord.Guild, before, after):
        if not await self.enabled(guild, "server"):
            return
        b, a = {x.id: x for x in before}, {x.id: x for x in after}
        ch = [f"➕ `{x.name}`" for i, x in a.items() if i not in b]
        ch += [f"➖ `{x.name}`" for i, x in b.items() if i not in a]
        ch += [f"✏️ `{b[i].name}` ⟵ `{x.name}`" for i, x in a.items() if i in b and b[i].name != x.name]
        if ch:
            e = await self.actor(guild, {A.sticker_create, A.sticker_update, A.sticker_delete})
            await self.log(guild, "server", make("🏷️ تغيير الستيكرز", BLUE, f"**المنفّذ:** {self.who(e)}\n\n" + "\n".join(ch[:20])))

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        g = invite.guild
        if isinstance(g, discord.Guild) is False and g is not None:
            g = self.bot.get_guild(g.id)
        if g and await self.enabled(g, "server"):
            await self.log(g, "server", make(
                "🔗 إنشاء دعوة", GREEN,
                f"**الكود:** `{invite.code}`\n**المنشئ:** {uref(invite.inviter.id) if invite.inviter else 'غير معروف'}\n"
                f"**الروم:** {invite.channel.mention if invite.channel else '—'}\n"
                f"**الحد:** {invite.max_uses or '∞'} استخدام • {('%d ث' % invite.max_age) if invite.max_age else 'دائمة'}"))

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite):
        g = invite.guild
        if isinstance(g, discord.Guild) is False and g is not None:
            g = self.bot.get_guild(g.id)
        if g and await self.enabled(g, "server"):
            e = await self.actor(g, A.invite_delete)
            await self.log(g, "server", make("🔗 حذف دعوة", RED, f"**الكود:** `{invite.code}`\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        g = channel.guild
        if await self.enabled(g, "server"):
            e = await self.actor(g, {A.webhook_create, A.webhook_update, A.webhook_delete})
            what = {A.webhook_create: "إنشاء", A.webhook_update: "تعديل", A.webhook_delete: "حذف"}.get(e.action if e else None, "تغيير")
            await self.log(g, "server", make(f"🪝 {what} ويبهوك", BLUE, f"**الروم:** {channel.mention}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_scheduled_event_create(self, ev: discord.ScheduledEvent):
        if await self.enabled(ev.guild, "server"):
            await self.log(ev.guild, "server", make(
                "📅 إنشاء فعالية", GREEN, f"**الاسم:** {ev.name}\n**البداية:** {discord.utils.format_dt(ev.start_time, 'F')}\n"
                                          f"**المنشئ:** {uref(ev.creator_id) if ev.creator_id else 'غير معروف'}"))

    @commands.Cog.listener()
    async def on_scheduled_event_delete(self, ev: discord.ScheduledEvent):
        if await self.enabled(ev.guild, "server"):
            e = await self.actor(ev.guild, A.scheduled_event_delete, ev.id)
            await self.log(ev.guild, "server", make("📅 حذف فعالية", RED, f"**الاسم:** {ev.name}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_scheduled_event_update(self, before: discord.ScheduledEvent, after: discord.ScheduledEvent):
        if not await self.enabled(after.guild, "server"):
            return
        ch = []
        for attr, label in (("name", "الاسم"), ("description", "الوصف"), ("status", "الحالة"), ("start_time", "البداية")):
            b, a = getattr(before, attr), getattr(after, attr)
            if b != a:
                ch.append(f"**{label}:** {fmt_val(getattr(b, 'name', b))} ⟵ {fmt_val(getattr(a, 'name', a))}")
        if ch:
            e = await self.actor(after.guild, A.scheduled_event_update, after.id)
            await self.log(after.guild, "server", make("📅 تعديل فعالية", ORANGE, f"**الفعالية:** {after.name}\n**المنفّذ:** {self.who(e)}\n\n" + "\n".join(ch)))

    @commands.Cog.listener()
    async def on_automod_rule_create(self, rule: discord.AutoModRule):
        if await self.enabled(rule.guild, "server"):
            await self.log(rule.guild, "server", make("🛡️ إنشاء قاعدة أوتو مود", GREEN, f"**الاسم:** {rule.name}\n**المنشئ:** {uref(rule.creator_id)}"))

    @commands.Cog.listener()
    async def on_automod_rule_update(self, rule: discord.AutoModRule):
        if await self.enabled(rule.guild, "server"):
            e = await self.actor(rule.guild, A.automod_rule_update)
            await self.log(rule.guild, "server", make("🛡️ تعديل قاعدة أوتو مود", ORANGE,
                                                      f"**الاسم:** {rule.name} ({'مفعلة' if rule.enabled else 'معطلة'})\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_automod_rule_delete(self, rule: discord.AutoModRule):
        if await self.enabled(rule.guild, "server"):
            e = await self.actor(rule.guild, A.automod_rule_delete)
            await self.log(rule.guild, "server", make("🛡️ حذف قاعدة أوتو مود", RED, f"**الاسم:** {rule.name}\n**المنفّذ:** {self.who(e)}"))

    @commands.Cog.listener()
    async def on_integration_create(self, integration: discord.Integration):
        if await self.enabled(integration.guild, "server"):
            await self.log(integration.guild, "server", make(
                "🧩 إضافة تكامل", GREEN, f"**الاسم:** {integration.name} ({integration.type})\n**بواسطة:** "
                                         f"{uref(integration.user.id) if integration.user else 'غير معروف'}"))

    @commands.Cog.listener()
    async def on_stage_instance_create(self, st: discord.StageInstance):
        if await self.enabled(st.guild, "server"):
            await self.log(st.guild, "server", make("🎤 بدء ستيج", GREEN, f"**الموضوع:** {st.topic}\n**الروم:** {st.channel.mention}"))

    @commands.Cog.listener()
    async def on_stage_instance_delete(self, st: discord.StageInstance):
        if await self.enabled(st.guild, "server"):
            await self.log(st.guild, "server", make("🎤 إنهاء ستيج", RED, f"**الموضوع:** {st.topic}\n**الروم:** {st.channel.mention}"))

    # ───────────────────────── أوامر الإدارة + لوحة التحكم والبوت ─────────────────────────
    def log_command(self, guild, user, channel, key: str, via: str, args: str, allowed: bool, why: Optional[str]):
        """تسجيل استخدام أمر إداري (يُستدعى من الفحص المركزي والاختصارات النصية). غير معطّل للتنفيذ."""
        async def _go():
            if not await self.enabled(guild, "commands"):
                return
            via_ar = "اختصار نصي ⌨️" if via == "text" else "أمر سلاش /"
            if allowed:
                title, color = f"🤖 استخدام أمر إداري: {key}", BLUE
            else:
                reason = {"disabled": "الأمر معطّل", "channel": "قناة غير مسموحة", "perm": "بدون صلاحية"}.get(why, why)
                title, color = f"⛔ محاولة مرفوضة: {key}", RED
                via_ar += f" — ({reason})"
            await self.log(guild, "commands", make(
                title, color, f"**المنفّذ:** {uref(user.id)}\n**الروم:** {channel.mention if hasattr(channel, 'mention') else channel}\n"
                              f"**الطريقة:** {via_ar}", [("المدخلات", args, False)]))
        try:
            asyncio.get_running_loop().create_task(_go())
        except RuntimeError:
            pass

    async def _on_setting(self, guild_id: int, column: str, old, new, actor_id):
        guild = self.bot.get_guild(guild_id)
        if not guild or not await self.enabled(guild, "dashboard"):
            return
        lines = diff_values(old, new)
        if column == "admin_config":
            lines = [l for l in lines if not l.startswith("**log.channels") and not l.startswith("**log.category_id")]
            if not lines:
                return
        label = SETTING_AR.get(column, column)
        await self.log(guild, "dashboard", make(
            f"🛠️ تعديل من لوحة التحكم: {label}", ORANGE,
            f"**المنفّذ:** {uref(actor_id) if actor_id else 'غير محدد'}",
            [("التغييرات", "\n".join(lines) if lines else "تم الحفظ (تفاصيل التغيير غير متاحة)", False)]))

    async def _on_note(self, guild_id: int, title: str, text: str, actor_id):
        guild = self.bot.get_guild(guild_id)
        if not guild or not await self.enabled(guild, "dashboard"):
            return
        await self.log(guild, "dashboard", make(
            title, BLUE, f"**المنفّذ:** {uref(actor_id) if actor_id else 'غير محدد'}\n{text}"))


async def setup(bot):
    await bot.add_cog(AuditLog(bot))
