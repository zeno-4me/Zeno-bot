"""
نواة قسم «الإدارة»:
  • سجل الأوامر الإدارية + الصلاحية الافتراضية لكل أمر.
  • فحص الوصول المركزي (GuardedTree): تفعيل/تعطيل الأمر، الرتب الإدارية/العليا، رتب مخصصة، قنوات مسموحة.
  • الاختصارات النصية: يكتب الإداري الكلمة في الشات (مثل: باند @عضو سبب) وينفذ الأمر نفسه.

ملاحظة: شلنا @has_permissions من الأوامر الإدارية، والفحص صار هنا (الوضع الافتراضي يطابق الصلاحية الأصلية).
"""
import inspect
import traceback
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply, DEFAULT_ADMIN_CMD, deep_merge

# مفتاح الأمر -> (إيموجي، وصف، الصلاحيات الأصلية المطلوبة)
ADMIN_COMMANDS = {
    "ban":          ("🔨", "حظر عضو", ("ban_members",)),
    "unban":        ("🔓", "فك الحظر", ("ban_members",)),
    "kick":         ("👢", "طرد عضو", ("kick_members",)),
    "timeout":      ("⏳", "كتم عضو (تايم أوت)", ("moderate_members",)),
    "unmute":       ("🔊", "فك الكتم", ("moderate_members",)),
    "unwarn":       ("✂️", "حذف تحذير واحد", ("administrator",)),
    "giveaway":     ("🎉", "إنشاء قيفاواي", ("manage_guild",)),
    "giveaway-end": ("🏁", "إنهاء/إعادة سحب قيفاواي", ("manage_guild",)),
    "warn":         ("⚠️", "تحذير عضو", ("manage_messages",)),
    "warnings":     ("📋", "عرض تحذيرات عضو", ()),
    "clear-warns":  ("🧹", "مسح تحذيرات عضو", ("administrator",)),
    "clear":        ("🗑️", "مسح رسائل", ("manage_messages",)),
    "lock":         ("🔒", "قفل الروم", ("manage_channels",)),
    "unlock":       ("🔓", "فتح الروم", ("manage_channels",)),
    "slowmode":     ("🐢", "الوضع البطيء", ("manage_channels",)),
    "channel age":  ("🔞", "تقييد الروم عمرياً", ("manage_channels",)),
    "move":         ("🚚", "نقل عضو صوتياً", ("move_members",)),
    "vkick":        ("📤", "طرد من الروم الصوتي", ("move_members",)),
    "xp add":       ("➕", "إضافة خبرة", ("administrator",)),
    "xp remove":    ("➖", "سحب خبرة", ("administrator",)),
    "xp set":       ("🎯", "تحديد خبرة", ("administrator",)),
    "xp reset":     ("♻️", "تصفير خبرة عضو", ("administrator",)),
}

# أوامر الأعضاء (العامة): نفس النظام بالضبط، الافتراضي مفتوحة للجميع ما عدا اللي لها صلاحية أصلية
MEMBER_COMMANDS = {
    "credits":     ("💳", "الرصيد وتحويل الكريدت", ()),
    "daily":       ("🎁", "المكافأة اليومية", ()),
    "profile":     ("🪪", "بطاقة البروفايل", ()),
    "rep":         ("🌟", "إعطاء سمعة", ()),
    "rank":        ("📊", "بطاقة المستوى", ()),
    "top":         ("🏆", "قائمة المتصدرين", ()),
    "store":       ("🛍️", "متجر التزيين", ()),
    "inventory":   ("🎒", "مقتنياتي", ()),
    "packs":       ("📦", "بكجات الألقاب", ()),
    "shop":        ("🛒", "متجر السيرفر", ()),
    "role":        ("🎭", "لوحة الرتبة الخاصة/العائلة", ()),
    "invite":      ("📨", "دعوة عضو للعائلة/الكلان", ()),
    "leave":       ("🚪", "الخروج من عائلة/كلان", ()),
    "resign":      ("🙋", "التخلي عن النيابة", ()),
    "kick_member": ("👢", "طرد عضو من عائلتك", ()),
    "copyem":      ("📋", "نسخ إيموجي/ستيكر", ()),
    "addem":       ("➕", "إضافة إيموجي/ستيكر", ("manage_emojis_and_stickers",)),
    "user":        ("👤", "معلومات الحساب", ()),
    "server":      ("🏠", "معلومات السيرفر", ()),
    "avatar":      ("🖼️", "صورة البروفايل", ()),
    "banner":      ("🎴", "بانر الحساب", ()),
    "roles":       ("🏷️", "رتب السيرفر", ()),
    "ping":        ("🏓", "سرعة البوت", ()),
    "bot":         ("🤖", "معلومات البوت", ()),
    "help":        ("❓", "قائمة الأوامر", ()),
    "remind":      ("⏰", "تذكير", ()),
    "suggest":     ("💡", "اقتراح", ()),
    "poll":        ("🗳️", "استبيان سريع", ()),
}
assert not (set(ADMIN_COMMANDS) & set(MEMBER_COMMANDS)), "أمر موجود في القسمين"
ALL_COMMANDS = {**ADMIN_COMMANDS, **MEMBER_COMMANDS}
SECTION_KEYS = {"admin": ADMIN_COMMANDS, "member": MEMBER_COMMANDS}


def section_of(key: str) -> str:
    return "member" if key in MEMBER_COMMANDS else "admin"


PERM_AR = {
    "manage_emojis_and_stickers": "إدارة الإيموجي والستيكرز",
    "administrator": "مدير", "ban_members": "حظر الأعضاء", "kick_members": "طرد الأعضاء",
    "moderate_members": "كتم الأعضاء", "manage_messages": "إدارة الرسائل", "manage_channels": "إدارة القنوات",
    "move_members": "نقل الأعضاء", "manage_guild": "إدارة السيرفر",
}

MODE_AR = {
    "default": "🔑 الافتراضي (صلاحية ديسكورد الأصلية)",
    "staff": "🛡️ الرتب الإدارية",
    "senior": "👑 الإدارة العليا",
    "custom": "🎯 رتب مخصصة فقط",
}
# أوامر الأعضاء: الافتراضي = الجميع
MEMBER_MODE_AR = {**MODE_AR, "default": "🌐 الجميع (الافتراضي)"}


def mode_labels(key: str) -> dict:
    return MEMBER_MODE_AR if key in MEMBER_COMMANDS else MODE_AR


def section_cfg(acfg: dict, section: str) -> dict:
    """إعدادات القسم (الاختصارات النصية + الأوامر المعدّلة): للإدارة هي الجذر، ولأوامر الأعضاء acfg['member']."""
    return acfg if section == "admin" else (acfg.get("member") or {})


def cmd_cfg(acfg: dict, key: str) -> dict:
    """إعدادات أمر واحد مدموجة مع الافتراضي."""
    sec = section_cfg(acfg, section_of(key))
    return deep_merge(DEFAULT_ADMIN_CMD, (sec.get("commands") or {}).get(key) or {})


def required_perms(key: str):
    return ALL_COMMANDS[key][2]


def perms_text(key: str) -> str:
    req = required_perms(key)
    return "، ".join(PERM_AR.get(p, p) for p in req) if req else "بدون (مفتوح للجميع)"


def evaluate(member: discord.Member, channel, key: str, acfg: dict, perms: discord.Permissions):
    """يرجع (مسموح؟، سبب الرفض أو None). الأدمن والمالك يتجاوزون الرتب والقنوات (لكن ما يتجاوزون التعطيل)."""
    c = cmd_cfg(acfg, key)
    if not c["enabled"]:
        return False, "disabled"
    guild = member.guild
    if member.id == guild.owner_id or member.guild_permissions.administrator:
        return True, None

    if c["channels"]:
        ids = {channel.id, getattr(channel, "category_id", None), getattr(channel, "parent_id", None)}
        parent = getattr(channel, "parent", None)
        if parent is not None:
            ids.add(getattr(parent, "category_id", None))
        if not (ids & set(c["channels"])):
            return False, "channel"

    role_ids = {r.id for r in member.roles}
    mode = c["mode"]
    if mode == "staff":
        base = bool(role_ids & (set(acfg["staff_roles"]) | set(acfg["senior_roles"])))
    elif mode == "senior":
        base = bool(role_ids & set(acfg["senior_roles"]))
    elif mode == "custom":
        base = False
    else:  # default: نفس الصلاحية الأصلية
        base = all(getattr(perms, p, False) for p in required_perms(key))
    if base or (role_ids & set(c["roles"])):
        return True, None
    return False, "perm"


def deny_text(why: str, acfg: dict, key: str) -> str:
    if why == "disabled":
        return "⛔ هذا الأمر معطّل من لوحة الإدارة."
    if why == "channel":
        chans = " ".join(f"<#{i}>" for i in cmd_cfg(acfg, key)["channels"][:10])
        return f"❌ هذا الأمر مسموح فقط في: {chans}"
    return "❌ ما عندك صلاحية لاستخدام هذا الأمر."


def command_key(data: dict) -> str:
    """اسم الأمر الكامل (مع الأمر الفرعي) من بيانات التفاعل قبل ما يحدده ديسكورد."""
    name = data.get("name", "")
    opts = data.get("options") or []
    while opts and opts[0].get("type") in (1, 2):   # subcommand / group
        name += " " + opts[0]["name"]
        opts = opts[0].get("options") or []
    return name


def option_text(data: dict) -> str:
    """نص مختصر لمدخلات الأمر للسجل."""
    opts = data.get("options") or []
    while opts and opts[0].get("type") in (1, 2):
        opts = opts[0].get("options") or []
    out = []
    for o in opts:
        v, t = o.get("value"), o.get("type")
        if t == 6:
            v = f"<@{v}>"
        elif t == 7:
            v = f"<#{v}>"
        elif t == 8:
            v = f"<@&{v}>"
        out.append(f"{o.get('name')}: {str(v)[:150]}")
    return "\n".join(out)


class GuardedTree(app_commands.CommandTree):
    """يفحص كل أمر إداري حسب إعدادات لوحة «الإدارة» قبل تنفيذه. يفشل بشكل آمن (يمنع) لو صار خطأ."""

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        key = None
        try:
            if interaction.type is not discord.InteractionType.application_command:
                return True
            key = command_key(interaction.data or {})
            if key not in ALL_COMMANDS:
                return True
            if not interaction.guild:
                if key in MEMBER_COMMANDS:
                    return True      # أوامر الأعضاء خارج السيرفر: نخلي الأمر نفسه يقرر (مثل قبل)
                await reply(interaction, "❌ هذا الأمر داخل السيرفر فقط.", ephemeral=True)
                return False
            acfg = await db.get_admin_cfg_ro(interaction.guild_id)
            ok, why = evaluate(interaction.user, interaction.channel, key, acfg, interaction.permissions)
            audit = interaction.client.get_cog("AuditLog")
            if audit and key in ADMIN_COMMANDS:      # سجل الأوامر للإدارية فقط (أوامر الأعضاء كثيرة وتزعج السجل)
                audit.log_command(interaction.guild, interaction.user, interaction.channel, key, "slash",
                                  option_text(interaction.data or {}), ok, why)
            if ok:
                return True
            await reply(interaction, deny_text(why, acfg, key), ephemeral=True)
            return False
        except Exception as e:
            print(f"⚠️ فحص الأمر الإداري ({key}) فشل: {e}")
            traceback.print_exc()
            if key in ALL_COMMANDS:
                try:
                    await reply(interaction, "❌ تعذر التحقق من صلاحيتك الحين، حاول مرة ثانية.", ephemeral=True)
                except Exception:
                    pass
                return False
            return True


# ═══════════════════════════ الاختصارات النصية ═══════════════════════════
class UsageError(Exception):
    pass


class _Resp:
    def __init__(self, ctx):
        self.ctx = ctx

    def is_done(self) -> bool:
        return self.ctx._done

    async def send_message(self, content=None, **kw):
        self.ctx._done = True
        return await self.ctx._send(content, **kw)

    async def defer(self, **kw):
        self.ctx._done = True


class _Follow:
    def __init__(self, ctx):
        self.ctx = ctx

    async def send(self, content=None, **kw):
        return await self.ctx._send(content, **kw)


class TextInteraction:
    """يشبه discord.Interaction بالقدر اللي تحتاجه أوامر الإدارة، عشان نشغّل نفس الكود من رسالة نصية."""

    def __init__(self, message: discord.Message, bot):
        self.message = message
        self.guild = message.guild
        self.guild_id = message.guild.id
        self.user = message.author
        self.channel = message.channel
        self.client = bot
        self.response = _Resp(self)
        self.followup = _Follow(self)
        self._done = False
        self._last = None          # آخر رسالة أرسلها البوت (لـ edit_original_response)

    @property
    def permissions(self) -> discord.Permissions:
        return self.channel.permissions_for(self.user)

    @property
    def app_permissions(self) -> discord.Permissions:
        return self.channel.permissions_for(self.guild.me)

    async def _send(self, content=None, **kw):
        eph = kw.pop("ephemeral", False)
        kw.pop("wait", None)
        clean = {k: v for k, v in kw.items() if v is not None}
        # الرد «الخاص» ما ينفع بالرسائل النصية: نحذفه بعد 15 ثانية، إلا لو فيه أزرار/قوائم (لوحات تفاعلية) نخليه
        if eph and "view" not in clean:
            clean.setdefault("delete_after", 15)
        try:
            msg = await self.message.reply(content, mention_author=False, **clean)
        except discord.HTTPException:   # مثلاً الرسالة انحذفت (أمر clear)
            msg = await self.channel.send(content, **clean)
        self._last = msg
        return msg

    async def original_response(self):
        if self._last is None:
            raise discord.NotFound(None, "no response")
        return self._last

    async def edit_original_response(self, **kw):
        msg = await self.original_response()
        kw = {k: v for k, v in kw.items() if k not in ("wait",)}
        return await msg.edit(**kw)

    async def delete_original_response(self):
        msg = await self.original_response()
        await msg.delete()


def _to_id(tok: str, kind: str) -> Optional[int]:
    t = tok.strip()
    pre = {"user": ("<@", "<@!"), "channel": ("<#",), "role": ("<@&",)}[kind]
    for p in sorted(pre, key=len, reverse=True):
        if t.startswith(p) and t.endswith(">"):
            t = t[len(p):-1]
            break
    return int(t) if t.isdigit() and 15 <= len(t) <= 20 else None


_BOOL_T = {"true", "1", "yes", "y", "نعم", "ايوه", "أيوه", "صح", "on"}
_BOOL_F = {"false", "0", "no", "n", "لا", "كلا", "خطأ", "off"}


async def parse_args(cmd: app_commands.Command, rest: str, message: discord.Message) -> dict:
    guild = message.guild
    toks = rest.split()
    params = list(cmd.parameters)
    kwargs, i = {}, 0
    ref_member = None
    ref = message.reference.resolved if message.reference else None
    if isinstance(ref, discord.Message) and isinstance(ref.author, discord.Member):
        ref_member = ref.author   # الرد على رسالة شخص = هو الهدف

    for idx, p in enumerate(params):
        last = idx == len(params) - 1
        t = p.type
        T = discord.AppCommandOptionType
        have = i < len(toks)
        if t is T.user:
            mid = _to_id(toks[i], "user") if have else None
            member = None
            if mid:
                member = guild.get_member(mid)
                if member is None:
                    try:
                        member = await guild.fetch_member(mid)
                    except discord.HTTPException:
                        member = None
                if member is not None:
                    i += 1
            if member is None and ref_member is not None and idx == 0:
                member = ref_member
            if member is None:
                if p.required:
                    raise UsageError("حدد العضو (منشن أو ID، أو ردّ على رسالته).")
                continue
            kwargs[p.name] = member
        elif t is T.channel:
            cid = _to_id(toks[i], "channel") if have else None
            ch = guild.get_channel(cid) if cid else None
            if ch is None:
                if p.required:
                    raise UsageError("حدد القناة (منشن).")
                continue
            i += 1
            kwargs[p.name] = ch
        elif t is T.role:
            rid = _to_id(toks[i], "role") if have else None
            role = guild.get_role(rid) if rid else None
            if role is None:
                if p.required:
                    raise UsageError("حدد الرتبة (منشن).")
                continue
            i += 1
            kwargs[p.name] = role
        elif t in (T.integer, T.number):
            if not have:
                if p.required:
                    raise UsageError(f"اكتب قيمة رقمية لـ `{p.display_name}`.")
                continue
            try:
                val = int(toks[i]) if t is T.integer else float(toks[i])
            except ValueError:
                if p.required:
                    raise UsageError(f"`{p.display_name}` لازم يكون رقم.")
                continue
            if (p.min_value is not None and val < p.min_value) or (p.max_value is not None and val > p.max_value):
                raise UsageError(f"`{p.display_name}` لازم يكون بين {p.min_value} و{p.max_value}.")
            i += 1
            kwargs[p.name] = val
        elif t is T.boolean:
            if have and toks[i].lower() in (_BOOL_T | _BOOL_F):
                kwargs[p.name] = toks[i].lower() in _BOOL_T
                i += 1
            elif p.required:
                raise UsageError(f"`{p.display_name}`: اكتب نعم أو لا.")
        elif t is T.string:
            if not have:
                if p.required:
                    raise UsageError(f"اكتب `{p.display_name}`.")
                continue
            val = " ".join(toks[i:]) if last else toks[i]
            i = len(toks) if last else i + 1
            if p.choices:
                allowed = {c.value: c.value for c in p.choices}
                allowed.update({c.name: c.value for c in p.choices})
                if val not in allowed:
                    raise UsageError("القيم المسموحة: " + "، ".join(f"`{c.name}`" for c in p.choices))
                val = allowed[val]
            kwargs[p.name] = val
        else:
            raise UsageError("هذا الأمر ما يدعم الاختصار النصي.")
    return kwargs


def usage_text(cmd: app_commands.Command, shown: str) -> str:
    parts = [shown]
    for p in cmd.parameters:
        parts.append(f"<{p.display_name}>" if p.required else f"[{p.display_name}]")
    return " ".join(parts)


class AdminShortcuts(commands.Cog):
    """ينفذ الأوامر من رسالة نصية حسب الاختصارات المحددة في لوحة التحكم:
    قسم «الإدارة» (الأوامر الإدارية) وقسم «أوامر الأعضاء» (بروفايل، رصيد، ...). لكل قسم تشغيل وبادئة مستقلة."""

    def __init__(self, bot):
        self.bot = bot
        self._maps = {}   # (guild_id, section) -> (cfg_obj, {alias: key})

    def _alias_map(self, gid: int, acfg: dict, section: str) -> dict:
        hit = self._maps.get((gid, section))
        if hit and hit[0] is acfg:
            return hit[1]
        amap = {}
        for key in SECTION_KEYS[section]:
            for a in cmd_cfg(acfg, key)["aliases"]:
                amap.setdefault(a.lower(), key)
        self._maps[(gid, section)] = (acfg, amap)
        return amap

    def _find(self, key: str):
        parts = key.split()
        node = self.bot.tree.get_command(parts[0])
        for p in parts[1:]:
            node = node.get_command(p) if node else None
        return node

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not message.content or not isinstance(message.author, discord.Member):
            return
        acfg = await db.get_admin_cfg_ro(message.guild.id)
        for section in ("admin", "member"):
            sc = section_cfg(acfg, section)
            if not sc.get("text_enabled", True):
                continue
            content = message.content.strip()
            prefix = sc.get("text_prefix") or ""
            if prefix:
                if not content.startswith(prefix):
                    continue
                content = content[len(prefix):].lstrip()
            pieces = content.split(None, 1)
            if not pieces:
                continue
            key = self._alias_map(message.guild.id, acfg, section).get(pieces[0].lower())
            if not key:
                continue
            await self._run(message, acfg, key, prefix, pieces)
            return

    async def _run(self, message: discord.Message, acfg: dict, key: str, prefix: str, pieces: list):
        rest = pieces[1] if len(pieces) > 1 else ""
        member = message.author
        ok, why = evaluate(member, message.channel, key, acfg, message.channel.permissions_for(member))
        if not ok:
            return   # ما نرد على غير المصرّح لهم (عشان ما نزعج الدردشة العادية)

        cmd = self._find(key)
        if cmd is None:
            return
        binding = cmd.binding
        if binding is None:   # أوامر داخل Group: ندور على الكوج صاحب الدالة
            owner = cmd.callback.__qualname__.split(".")[0]
            binding = next((c for c in self.bot.cogs.values() if type(c).__name__ == owner), None)
            if binding is None:
                return
        shown = f"{prefix}{pieces[0]}"
        try:
            kwargs = await parse_args(cmd, rest, message)
        except UsageError as e:
            try:
                await message.reply(f"❌ {e}\nالاستخدام: `{usage_text(cmd, shown)}`", mention_author=False,
                                    delete_after=20)
            except discord.HTTPException:
                pass
            return

        ctx = TextInteraction(message, self.bot)
        # فحوصات الأمر الأصلية (مثل has_permissions) ما تشتغل لما نستدعي الدالة مباشرة، فنشغّلها بنفسنا
        for chk in getattr(cmd, "checks", []):
            try:
                res = chk(ctx)
                if inspect.isawaitable(res):
                    res = await res
            except Exception:
                return
            if res is False:
                return

        audit = self.bot.get_cog("AuditLog")
        if audit and key in ADMIN_COMMANDS:
            audit.log_command(message.guild, member, message.channel, key, "text", rest[:300], True, None)
        try:
            await cmd.callback(binding, ctx, **kwargs)
        except Exception as e:
            traceback.print_exc()
            try:
                await ctx._send(f"❌ حدث خطأ أثناء التنفيذ: `{str(e)[:150]}`", ephemeral=True)
            except Exception:
                pass


async def setup(bot):
    await bot.add_cog(AdminShortcuts(bot))
