"""zc.backup — نسخ واسترجاع السيرفر (لمالك البوت فقط).
  zc.backup <اسم>              حفظ نسخة
  zc.backup list | قائمة
  zc.backup load <اسم>         استرجاع، مع قائمة تحدد منها وش ينمسح قبله
  zc.backup reset <اسم>        يمسح الرومات والرتب ثم يبني من النسخة (بعد تأكيد)
  zc.backup delete <اسم> | حذف
load ما يحذف إلا اللي تحدده. يعدّل الموجود وينشئ الناقص. reset يمسح أول. إعدادات البوت تنستبدل."""
import asyncio
import base64
import json
import re
import time

import discord
from discord.ext import commands

from database import db

# إعدادات السيرفر فقط (بدون بيانات الأعضاء: رصيد، لفل، تحذيرات...)
TABLES = ["guild_settings", "shortcuts", "level_rewards", "auto_responses", "custom_aliases",
          "button_roles", "panels", "cosmetic_titles", "zeno_kv"]
SERIAL = {"shortcuts", "panels", "cosmetic_titles"}
KV_KINDS = ("protect", "community", "tempvoice", "separator", "ach")


def overwrites_data(channel):
    out = []
    for target, ow in channel.overwrites.items():
        allow, deny = ow.pair()
        kind = "role" if isinstance(target, discord.Role) else "member"
        out.append({"id": target.id, "type": kind, "allow": allow.value, "deny": deny.value})
    return out


async def snapshot(guild: discord.Guild) -> dict:
    icon = None
    if guild.icon:
        try:
            icon = base64.b64encode(await guild.icon.read()).decode()
        except discord.HTTPException:
            pass
    roles = [{"id": r.id, "name": r.name, "color": r.color.value, "permissions": r.permissions.value,
              "hoist": r.hoist, "mentionable": r.mentionable, "emoji": r.unicode_emoji,
              "managed": r.managed, "bot_id": r.tags.bot_id if r.tags else None,
              "default": r.is_default()} for r in guild.roles]   # من الأسفل للأعلى
    channels = []
    for c in sorted(guild.channels, key=lambda c: (not isinstance(c, discord.CategoryChannel), c.position)):
        d = {"id": c.id, "type": c.type.name, "name": c.name, "position": c.position,
             "category": c.category_id, "overwrites": overwrites_data(c)}
        for attr in ("topic", "nsfw", "slowmode_delay", "bitrate", "user_limit"):
            if hasattr(c, attr):
                d[attr] = getattr(c, attr)
        if isinstance(c, discord.ForumChannel):
            d["tags"] = [{"name": t.name, "moderated": t.moderated} for t in c.available_tags]
        channels.append(d)
    tables = {}
    async with db.pool.acquire() as conn:
        for t in TABLES:
            rows = await conn.fetch(f"SELECT * FROM {t} WHERE guild_id = $1", guild.id)
            tables[t] = [dict(r) for r in rows if t != "zeno_kv" or r["kind"] in KV_KINDS]
    return {
        "guild": {"id": guild.id, "name": guild.name, "icon": icon,
                  "verification_level": guild.verification_level.value,
                  "default_notifications": guild.default_notifications.value,
                  "explicit_content_filter": guild.explicit_content_filter.value,
                  "afk_channel": guild.afk_channel.id if guild.afk_channel else None,
                  "afk_timeout": guild.afk_timeout,
                  "system_channel": guild.system_channel.id if guild.system_channel else None},
        "roles": roles, "channels": channels, "tables": tables,
    }


async def save(name: str, guild: discord.Guild):
    data = json.dumps(await snapshot(guild), ensure_ascii=False, default=str)
    async with db.pool.acquire() as conn:
        await conn.execute("INSERT INTO zeno_backups (name, source_guild, created, data) VALUES ($1, $2, $3, $4)",
                           name, guild.id, time.time(), data)


async def fetch_one(name: str):
    async with db.pool.acquire() as conn:
        return await conn.fetchrow("SELECT * FROM zeno_backups WHERE name = $1", name)


def remap(value, ids: dict):
    """يستبدل الآيديات القديمة بالجديدة في الأرقام والنصوص (JSON)."""
    if isinstance(value, int):
        return ids.get(value, value)
    if isinstance(value, str):
        return re.sub(r"\d{15,21}", lambda m: str(ids.get(int(m[0]), m[0])), value)
    return value


class Restore:
    def __init__(self, guild: discord.Guild, data: dict):
        self.guild, self.data = guild, data
        self.ids = {data["guild"]["id"]: guild.id}
        self.problems = []
        self.made = {}     # اللي أنشأناه للتو: كاش discord.py ما يتحدث فوراً
        self.gone = set()  # اللي حذفناه ولسا في الكاش

    def role(self, rid):
        return None if rid in self.gone else self.made.get(rid) or self.guild.get_role(rid)

    def channel(self, cid):
        return None if cid in self.gone else self.made.get(cid) or self.guild.get_channel(cid)

    async def wipe(self, kinds=("text", "voice", "category", "roles")):
        """يحذف الأنواع المحددة فقط. رتب البوتات و@everyone والرتب فوق البوت ما تنلمس."""
        g, items = self.guild, []
        for c in list(g.channels):
            kind = c.type.name
            kind = "category" if kind == "category" else "voice" if kind in ("voice", "stage_voice") else "text"
            if kind in kinds:
                items.append((f"روم {c.name}", c))
        if "roles" in kinds:
            top = g.me.top_role
            items += [(f"رتبة {r.name}", r) for r in g.roles if not (r.is_default() or r.managed or r >= top)]
        if "emojis" in kinds:
            items += [(f"إيموجي {x.name}", x) for x in g.emojis if not x.managed]
        if "stickers" in kinds:
            items += [(f"ملصق {x.name}", x) for x in g.stickers]
        for label, item in items:
            try:
                await item.delete(reason="zc.backup")
                self.gone.add(item.id)
            except discord.HTTPException as e:   # مثل رومات المجتمع الإلزامية
                self.problems.append(f"حذف {label}: {e.text or e}")

    async def attempt(self, label: str, coro):
        try:
            return await coro
        except (discord.HTTPException, ValueError, TypeError) as e:
            self.problems.append(f"{label}: {getattr(e, 'text', None) or e}")

    async def roles(self):
        guild, used = self.guild, set()
        top = guild.me.top_role
        # من الأعلى للأسفل: كل رتبة جديدة تنزل بالقاع، فيطلع الترتيب صح
        for r in reversed(self.data["roles"]):
            if r["default"]:
                self.ids[r["id"]] = guild.id
                await self.attempt("@everyone", guild.default_role.edit(permissions=discord.Permissions(r["permissions"])))
                continue
            if r["managed"]:   # رتبة بوت: نربطها برتبة نفس البوت لو موجود
                found = next((x for x in guild.roles if x.tags and r["bot_id"] and x.tags.bot_id == r["bot_id"]), None)
                if found:
                    self.ids[r["id"]] = found.id
                continue
            role = self.role(r["id"]) or next(
                (x for x in guild.roles if x.name == r["name"] and not x.managed and x.id not in self.gone
                 and not x.is_default() and x.id not in used), None)
            kw = dict(name=r["name"], color=discord.Color(r["color"]), permissions=discord.Permissions(r["permissions"]),
                      hoist=r["hoist"], mentionable=r["mentionable"])
            if role is None:
                role = await self.attempt(f"رتبة {r['name']}", guild.create_role(**kw))
                if role:
                    self.made[role.id] = role
            elif role < top:
                await self.attempt(f"رتبة {r['name']}", role.edit(**kw))
            if role:
                used.add(role.id)
                self.ids[r["id"]] = role.id
                if r["emoji"] and "ROLE_ICONS" in guild.features:
                    await self.attempt(f"أيقونة {r['name']}", role.edit(display_icon=r["emoji"]))
        await self.order_roles()

    async def order_roles(self):
        """ترتيب واحد دفعة وحدة، بمواقع محدثة من Discord مو من الكاش."""
        fresh = await self.attempt("جلب الرتب", self.guild.fetch_roles())
        if not fresh:
            return
        by_id = {r.id: r for r in fresh}
        mine = [by_id[r.id] for r in self.guild.me.roles if r.id in by_id and r.id != self.guild.id]
        if not mine:
            return
        top = max(mine)
        order = [by_id.get(self.ids.get(r["id"], 0)) for r in self.data["roles"] if not r["default"]]
        order = [r for r in order if r and r < top]
        if order:
            positions = {role: i for i, role in enumerate(order, 1)}
            await self.attempt("ترتيب الرتب", self.guild.edit_role_positions(positions=positions))

    def overwrites(self, items):
        out = {}
        for o in items:
            if o["type"] == "role":
                target = self.role(self.ids.get(o["id"], 0))
            else:
                target = self.guild.get_member(o["id"])
            if target:
                out[target] = discord.PermissionOverwrite.from_pair(discord.Permissions(o["allow"]),
                                                                    discord.Permissions(o["deny"]))
        return out

    async def channels(self):
        guild, used = self.guild, set()
        # التصنيفات أول، ثم حسب الترتيب المحفوظ
        ordered = sorted(self.data["channels"], key=lambda c: (c["type"] != "category", c["position"], c["id"]))
        for c in ordered:
            cat = self.channel(self.ids.get(c["category"], 0)) if c["category"] else None
            old = self.channel(c["id"]) or next(
                (x for x in guild.channels if x.name == c["name"] and x.type.name == c["type"]
                 and x.category_id == (cat.id if cat else None)
                 and x.id not in used and x.id not in self.gone), None)
            kw = dict(name=c["name"], overwrites=self.overwrites(c["overwrites"]))
            kind = c["type"]
            if kind in ("text", "news", "forum"):
                kw.update(topic=c.get("topic") or "", nsfw=c.get("nsfw", False), slowmode_delay=c.get("slowmode_delay", 0))
            if kind in ("voice", "stage_voice"):
                kw.update(user_limit=c.get("user_limit", 0),
                          bitrate=min(c.get("bitrate", 64000), int(guild.bitrate_limit)))
            if kind != "category":
                kw["category"] = cat
            label = f"روم {c['name']}"
            if old:
                await self.attempt(label, old.edit(**kw))
                channel = old
            else:
                channel = await self.create(kind, kw, label)
                if channel:
                    self.made[channel.id] = channel
            if channel:
                used.add(channel.id)
                self.ids[c["id"]] = channel.id
                if isinstance(channel, discord.ForumChannel) and c.get("tags"):
                    have = {t.name for t in channel.available_tags}
                    for t in c["tags"]:
                        if t["name"] not in have:
                            await self.attempt(label, channel.create_tag(name=t["name"], moderated=t["moderated"]))
        # ترتيب كل الرومات بطلب واحد (تعديلها واحد واحد يزحزح الباقي)
        payload = [{"id": self.ids[c["id"]], "position": i}
                   for i, c in enumerate(ordered) if c["id"] in self.ids]
        if payload:
            await self.attempt("ترتيب الرومات", guild._state.http.bulk_channel_update(guild.id, payload))

    async def create(self, kind, kw, label):
        guild = self.guild
        if kind == "category":
            return await self.attempt(label, guild.create_category(**kw))
        if kind == "voice":
            return await self.attempt(label, guild.create_voice_channel(**kw))
        if kind == "stage_voice":
            made = await self.attempt(label, guild.create_stage_channel(**kw))
            if made:
                return made
            return await self.attempt(label, guild.create_voice_channel(**kw))   # السيرفر مو مجتمع
        if kind == "forum":
            return await self.attempt(label, guild.create_forum(**kw))
        if kind == "news" and "COMMUNITY" in guild.features:
            kw["news"] = True
        return await self.attempt(label, guild.create_text_channel(**kw))

    async def settings(self):
        g = self.data["guild"]
        kw = dict(name=g["name"],
                  verification_level=discord.VerificationLevel(g["verification_level"]),
                  default_notifications=discord.NotificationLevel(g["default_notifications"]),
                  explicit_content_filter=discord.ContentFilter(g["explicit_content_filter"]),
                  afk_timeout=g["afk_timeout"],
                  afk_channel=self.channel(self.ids.get(g["afk_channel"], 0)),
                  system_channel=self.channel(self.ids.get(g["system_channel"], 0)))
        if g["icon"]:
            kw["icon"] = base64.b64decode(g["icon"])
        await self.attempt("إعدادات السيرفر", self.guild.edit(**kw))

    async def bot_config(self):
        """يستبدل إعدادات البوت لهذا السيرفر داخل معاملة وحدة (يا كلها تنجح يا ولا شي)."""
        source, gid = self.data["guild"]["id"], self.guild.id
        async with db.pool.acquire() as conn:
            async with conn.transaction():
                for t in TABLES:
                    cols = {r["column_name"] for r in await conn.fetch(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = $1", t)}
                    if t == "zeno_kv":
                        await conn.execute("DELETE FROM zeno_kv WHERE guild_id = $1 AND kind = ANY($2::text[])",
                                           gid, list(KV_KINDS))
                    else:
                        await conn.execute(f"DELETE FROM {t} WHERE guild_id = $1", gid)
                    for row in self.data["tables"].get(t, []):
                        row = {k: remap(v, self.ids) for k, v in row.items() if k in cols}
                        if t in SERIAL and source != gid:
                            row.pop("id", None)   # سيرفر ثاني: رقم جديد عشان ما يتعارض
                        names = list(row)
                        marks = ", ".join(f"${n}" for n in range(1, len(names) + 1))
                        await conn.execute(f"INSERT INTO {t} ({', '.join(names)}) VALUES ({marks})",
                                           *[row[n] for n in names])
        for attr, value in vars(db).items():   # نفرغ الكاش عشان تنقرا الإعدادات الجديدة
            if attr.endswith("_cache") and isinstance(value, dict):
                value.clear()
        db._kv = None

    async def panels(self):
        """يعيد نشر رسائل /panels (أو يتركها لو لسا موجودة)."""
        from cogs.panels import load_panel, build_embed, build_public_view
        async with db.pool.acquire() as conn:
            rows = await conn.fetch("SELECT id, channel_id, message_id FROM panels WHERE guild_id = $1 AND message_id <> 0",
                                    self.guild.id)
        for r in rows:
            channel = self.guild.get_channel(r["channel_id"])
            panel = await load_panel(r["id"], self.guild.id)
            if not channel or not panel:
                continue
            try:
                await channel.fetch_message(r["message_id"])
                continue
            except discord.NotFound:
                pass
            except discord.HTTPException:
                continue
            msg = await self.attempt("نشر لوحة", channel.send(content=panel["config"].get("content") or None,
                                                              embed=build_embed(panel), view=build_public_view(panel)))
            if msg:
                await db.update_panel(r["id"], channel_id=channel.id, message_id=msg.id)

    async def run(self):
        await self.roles()
        await self.channels()
        await self.settings()
        await self.bot_config()
        await self.panels()


class ConfirmView(discord.ui.View):
    def __init__(self, cog, owner_id: int, name: str, reset: bool = False):
        super().__init__(timeout=60)
        self.cog, self.owner_id, self.name, self.reset = cog, owner_id, name, reset

    async def interaction_check(self, interaction):
        return interaction.user.id == self.owner_id

    @discord.ui.button(label="تأكيد الاسترجاع", style=discord.ButtonStyle.danger)
    async def yes(self, interaction: discord.Interaction, _):
        self.stop()
        if not interaction.response.is_done():
            await interaction.response.defer()
        await interaction.edit_original_response(content="⏳ جاري الاسترجاع، ممكن ياخذ دقايق...", view=None)
        await self.cog.load(interaction.guild, interaction.user, self.name, self.reset)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, _):
        self.stop()
        if not interaction.response.is_done():
            await interaction.response.defer()
        await interaction.edit_original_response(content="تم الإلغاء.", view=None)


WIPE_OPTIONS = [("text", "الرومات الكتابية والمنتديات", "💬"), ("voice", "الرومات الصوتية", "🔊"),
                ("category", "التصنيفات", "📁"), ("roles", "الرتب", "🎭"),
                ("emojis", "الإيموجيات", "😀"), ("stickers", "الملصقات", "🏷️")]


class WipeView(discord.ui.View):
    def __init__(self, cog, owner_id: int, name: str):
        super().__init__(timeout=120)
        self.cog, self.owner_id, self.name, self.kinds = cog, owner_id, name, []

    async def interaction_check(self, interaction):
        return interaction.user.id == self.owner_id

    @discord.ui.select(placeholder="حدد اللي تبي تمسحه قبل الاسترجاع (اختياري)", min_values=0, max_values=len(WIPE_OPTIONS),
                       options=[discord.SelectOption(value=v, label=l, emoji=e) for v, l, e in WIPE_OPTIONS], row=0)
    async def pick(self, interaction: discord.Interaction, select):
        self.kinds = list(select.values)
        await interaction.response.defer()

    @discord.ui.button(label="ابدأ", style=discord.ButtonStyle.danger, row=1)
    async def yes(self, interaction: discord.Interaction, _):
        self.stop()
        await interaction.response.defer()
        names = "، ".join(l for v, l, _e in WIPE_OPTIONS if v in self.kinds)
        await interaction.edit_original_response(content=f"⏳ بمسح: {names or 'ولا شي'}، ثم أسترجع `{self.name}`...", view=None)
        await self.cog.load(interaction.guild, interaction.user, self.name, kinds=self.kinds)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary, row=1)
    async def no(self, interaction: discord.Interaction, _):
        self.stop()
        await interaction.response.edit_message(content="تم الإلغاء.", view=None)


class Backup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.running = set()

    async def load(self, guild, user, name, reset=False, kinds=()):
        """النتيجة توصل بالخاص، لأن روم الأمر ممكن يتغير."""
        if guild.id in self.running:
            return
        self.running.add(guild.id)
        try:
            row = await fetch_one(name)
            safety = f"قبل-الاسترجاع-{int(time.time())}"
            await save(safety, guild)
            job = Restore(guild, json.loads(row["data"]))
            if reset:   # ما نوصل هنا إلا بعد ما انحفظت نسخة الأمان وانقرت النسخة المطلوبة
                await job.wipe()
            elif kinds:
                await job.wipe(kinds)
            await job.run()
            text = f"✅ تم استرجاع `{name}` في **{guild.name}**.\nحفظت وضعه قبل الاسترجاع باسم `{safety}`."
            if job.problems:
                text += f"\n⚠️ {len(job.problems)} أشياء ما تمت:\n" + "\n".join(job.problems[:10])
        except Exception as e:
            print(f"⚠️ فشل الاسترجاع: {e!r}")
            text = f"❌ فشل الاسترجاع: `{type(e).__name__}: {str(e)[:300]}`"
        finally:
            self.running.discard(guild.id)
        try:
            await user.send(text[:2000])
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        parts = message.content.strip().split(maxsplit=2)
        if not parts or parts[0].lower() != "zc.backup" or not await self.bot.is_owner(message.author):
            return
        say = lambda text, **kw: message.channel.send(text, allowed_mentions=discord.AllowedMentions.none(), **kw)
        if len(parts) == 1:
            return await say("`zc.backup <اسم>` • `zc.backup list` • `zc.backup load <اسم>` • `zc.backup reset <اسم>` • `zc.backup delete <اسم>`")
        action = parts[1].lower()
        arg = parts[2].strip() if len(parts) > 2 else ""
        try:
            if action in ("list", "قائمة"):
                async with db.pool.acquire() as conn:
                    rows = await conn.fetch("SELECT name, source_guild, created FROM zeno_backups ORDER BY created DESC LIMIT 25")
                lines = [f"• `{r['name']}` — {getattr(self.bot.get_guild(r['source_guild']), 'name', r['source_guild'])}"
                         f" — <t:{int(r['created'])}:R>" for r in rows]
                return await say("\n".join(lines)[:2000] or "ما فيه نسخ محفوظة.")
            if action in ("load", "استرجاع"):
                if not await fetch_one(arg):
                    return await say("❌ ما لقيت نسخة بهذا الاسم.")
                if not message.guild.me.guild_permissions.administrator:
                    return await say("❌ أعطني صلاحية **Administrator** وارفع رتبتي فوق باقي الرتب.")
                return await say(f"⚠️ بسترجع `{arg}` في **{message.guild.name}** (الرتب والرومات واسم السيرفر وإعدادات البوت).\n"
                                 "حدد من القائمة اللي تبي **ينمسح أول** (نهائي)، أو اضغط **ابدأ** بدون تحديد.",
                                 view=WipeView(self, message.author.id, arg))
            if action == "reset":
                if not await fetch_one(arg):
                    return await say("❌ ما لقيت نسخة بهذا الاسم.")
                if not message.guild.me.guild_permissions.administrator:
                    return await say("❌ أعطني صلاحية **Administrator** وارفع رتبتي فوق باقي الرتب.")
                return await say(f"🚨 **reset** في **{message.guild.name}**: بحذف **كل الرومات ورسائلها** وكل الرتب "
                                 f"اللي تحت رتبتي، ثم أبني من `{arg}`.\nالرسائل ما ترجع أبداً، والأعضاء يفقدون رتبهم.",
                                 view=ConfirmView(self, message.author.id, arg, reset=True))
            if action in ("delete", "حذف"):
                async with db.pool.acquire() as conn:
                    res = await conn.execute("DELETE FROM zeno_backups WHERE name = $1", arg)
                return await say("✅ انحذفت." if res.endswith("1") else "❌ ما لقيتها.")
            name = message.content.strip().split(maxsplit=1)[1].strip()[:60]
            if await fetch_one(name):
                return await say("❌ الاسم مستخدم، اختر اسم ثاني أو احذف القديمة.")
            await save(name, message.guild)
            await say(f"✅ انحفظت النسخة `{name}`.")
        except Exception as e:
            print(f"⚠️ zc.backup: {e!r}")
            await say(f"❌ صار خطأ: `{type(e).__name__}: {str(e)[:300]}`")


async def setup(bot):
    await bot.add_cog(Backup(bot))
