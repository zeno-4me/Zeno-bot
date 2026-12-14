"""
التزيين: بطاقة /profile + المتجر /store + الحقيبة /inventory.
- الإطارات (30 شكل × 5 ألوان) تغيّر: إطار الصورة + شكل شريط اللفل + شكل رقم اللفل.
- الخلفيات والأطقم (إطار + خلفية بطابع لعبة/أنمي) + ألقاب يضيفها الإداريون من الداشبورد.
- المعاينة تظهر قبل الشراء، وأي شي تملكه تجهّزه مجاناً من /inventory.
"""
import asyncio
import io
import traceback
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from database import db, reply, level_progress, create_progress_bar, parse_hex

try:
    from cogs import profile_art as pa
except ImportError:                       # تشغيل من داخل المجلد
    import profile_art as pa

try:
    from cogs import pack_titles as pt
except ImportError:
    import pack_titles as pt

_RENDER_SEM = asyncio.Semaphore(3)
PAGE = 25


# ═══════════════════════════ أدوات ═══════════════════════════
def split_frame(val: str):
    """'f07:red' → ('f07','red') • 'f14:set:among_us' → ('f14','set:among_us') • '' → (None,'base')"""
    if not val:
        return None, "base"
    fid, _, color = val.partition(":")
    if fid not in pa.FRAME_BY_ID:
        return None, "base"
    return fid, color or "base"


def color_label(color: str) -> str:
    if color in pa.COLORS:
        return pa.COLORS[color]["name"]
    if color.startswith("set:") and color[4:] in pa.SET_BY_KEY:
        return f"طقم {pa.SET_BY_KEY[color[4:]]['name']}"
    return color


def frame_label(val: str) -> str:
    fid, color = split_frame(val)
    if not fid:
        return "الافتراضي"
    return f"{pa.FRAME_BY_ID[fid]['name']} — {color_label(color)}"


def bg_label(key: str) -> str:
    kind, _, name = (key or "").partition(":")
    if kind == "bg" and name in pa.BG_NAME:
        return pa.BG_NAME[name]
    if kind == "set" and name in pa.SET_BY_KEY:
        return f"خلفية {pa.SET_BY_KEY[name]['name']}"
    return "الافتراضية"


def owns_shape(items: set, fid: str) -> bool:
    pre = f"frame:{fid}:"
    return any(k.startswith(pre) for k in items)


def frame_price(items: set, fid: str, color: str) -> int:
    """0 = تملكه • 500 لون إضافي لإطار تملكه • 1500 أصلي • 2000 مع لون"""
    if f"frame:{fid}:{color}" in items:
        return 0
    if owns_shape(items, fid):
        return pa.PRICE_RECOLOR
    return pa.PRICE_FRAME if color == "base" else pa.PRICE_FRAME_COLOR


def _rgb(v: int):
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255)


async def _read_asset(asset) -> Optional[bytes]:
    try:
        return await asset.read()
    except Exception:
        return None


async def build_info(client, guild: discord.Guild, member: discord.Member, want_banner: bool = True) -> dict:
    gid = guild.id
    cfg = await db.get_level_cfg(gid)
    eco = await db.get_economy_data(gid, member.id)
    lvl_data = await db.get_user_data(gid, member.id)
    rank, rank_total = await db.get_user_rank(gid, member.id)
    stats = await db.get_timeframe_stats(gid, member.id, "all")
    total = lvl_data["text_xp"] + lvl_data["voice_xp"]
    lvl, into, need = level_progress(total, cfg["base_xp"])

    eq_frame = (eco.get("eq_frame") if eco else "") or ""
    eq_bg = (eco.get("eq_bg") if eco else "") or ""
    eq_title = int((eco.get("eq_title") if eco else 0) or 0)
    legacy = ""     # اللقب النصي الحر انلغى: يظهر بس اللقب المشترى من /store

    banner = None
    if want_banner:
        try:
            user = await client.fetch_user(member.id)
            if user.banner:
                banner = await _read_asset(user.banner.replace(size=1024, format="png"))
        except Exception:
            banner = None

    role = None
    if getattr(member, "top_role", None) and not member.top_role.is_default():
        role = member.top_role.name

    return dict(
        member_id=member.id, name=member.display_name, guild=guild.name, accent=_rgb(parse_hex(cfg["rank_color"]) or 0xF1C40F),
        avatar=await _read_asset(member.display_avatar.replace(size=256, format="png")), banner=banner,
        level=lvl, into=into, need=need, rank=rank, rank_total=rank_total, total_xp=total,
        credits=eco["credits"] if eco else 0, rep=eco["rep"] if eco else 0,
        messages=stats.get("message_count", 0), voice_hours=lvl_data["voice_time_seconds"] // 3600,
        text_xp=lvl_data["text_xp"], voice_xp=lvl_data["voice_xp"], role=role, role_mention=member.top_role.mention if role else None,
        joined_ts=int(member.joined_at.timestamp()) if getattr(member, "joined_at", None) else 0,
        created_ts=int(member.created_at.timestamp()), bar_style=cfg["bar"], avatar_url=member.display_avatar.url,
        eq_frame=eq_frame, eq_bg=eq_bg, eq_title=eq_title, legacy_title=legacy,
    )


async def title_text(guild_id: int, title_id: int, legacy: str = "") -> str:
    ptl = pt.by_title_id(title_id)
    if ptl:
        return ptl["name"]
    st = pa.set_by_title_id(title_id)
    if st:
        return st["title"]
    if title_id:
        t = await db.get_cosmetic_title(guild_id, title_id)
        if t:
            return t["name"]
    return legacy or ""


async def render_png(info: dict, frame_val: str, bg: str, title: str) -> bytes:
    fid, color = split_frame(frame_val)
    loop = asyncio.get_running_loop()
    async with _RENDER_SEM:
        return await loop.run_in_executor(None, lambda: pa.render_card_sync(info, fid, color, bg or None, title or None))


def full_embed(info: dict, title: str) -> discord.Embed:
    """البروفايل النصي الكامل (زر 📖 التفاصيل، وبديل لو تعذر رسم الصورة)."""
    lvl, into, need = info["level"], info["into"], info["need"]
    pct = int(into / need * 100) if need else 100
    bar = create_progress_bar(into, need, 12, info["bar_style"])
    e = discord.Embed(color=discord.Color.from_rgb(*info["accent"]))
    e.set_author(name=f"{info['name']} • البروفايل", icon_url=info["avatar_url"])
    e.set_thumbnail(url=info["avatar_url"])
    e.description = (f"❝ **{title or 'بدون لقب'}** ❞\n\n⭐ **المستوى {lvl}** • 🏅 المركز **#{info['rank']}** / {info['rank_total']}\n"
                     f"{bar} **{pct}%**\n`{into:,} / {need:,}` XP")
    e.add_field(name="💳 الكريدت", value=f"**${info['credits']:,}**", inline=True)
    e.add_field(name="🌟 السمعة", value=f"**+{info['rep']}**", inline=True)
    e.add_field(name="✨ الخبرة", value=f"**{info['total_xp']:,}** XP", inline=True)
    e.add_field(name="💬 الكتابي", value=f"`{info['text_xp']:,}` XP • `{info['messages']:,}` رسالة", inline=True)
    e.add_field(name="🎤 الصوتي", value=f"`{info['voice_xp']:,}` XP • {info['voice_hours']} ساعة", inline=True)
    if info["joined_ts"]:
        e.add_field(name="📅 انضم للسيرفر", value=f"<t:{info['joined_ts']}:D>", inline=True)
    e.add_field(name="🕰️ عمر الحساب", value=f"<t:{info['created_ts']}:R>", inline=True)
    if info["role_mention"]:
        e.add_field(name="🎭 أعلى رتبة", value=info["role_mention"], inline=True)
    e.set_footer(text=info["guild"])
    return e


# ═══════════════════════════ أزرار تحت البروفايل ═══════════════════════════
class ProfileView(discord.ui.View):
    def __init__(self, info: dict, title: str):
        super().__init__(timeout=840)
        self.info, self.title, self.message = info, title, None

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(view=None)
            except Exception:
                pass

    @discord.ui.button(label="المتجر", emoji="🛍️", style=discord.ButtonStyle.primary)
    async def store(self, interaction: discord.Interaction, button: discord.ui.Button):
        await open_panel(interaction, "store")

    @discord.ui.button(label="مقتنياتي", emoji="🎒", style=discord.ButtonStyle.secondary)
    async def inv(self, interaction: discord.Interaction, button: discord.ui.Button):
        await open_panel(interaction, "inv")

    @discord.ui.button(label="التفاصيل", emoji="📖", style=discord.ButtonStyle.secondary)
    async def details(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message(embed=full_embed(self.info, self.title), ephemeral=True)


# ═══════════════════════════ لوحة المتجر / الحقيبة ═══════════════════════════
TABS_STORE = (("frame", "الإطارات", "🖼️"), ("bg", "الخلفيات", "🌄"), ("set", "الأطقم", "🎁"), ("title", "الألقاب", "🏷️"))
TAB_SPECIAL = (("special", "الأطقم الخاصة", "❄️"),)      # يظهر في المتجر بس لو فيه حدث مفعّل
TABS_INV = (("frame", "الإطارات", "🖼️"), ("bg", "الخلفيات", "🌄"), ("title", "الألقاب", "🏷️"))


class ItemSelect(discord.ui.Select):
    def __init__(self, options, placeholder):
        super().__init__(placeholder=placeholder, min_values=1, max_values=1, options=options, row=1)

    async def callback(self, interaction: discord.Interaction):
        v = self.view
        v.sel[v.tab] = self.values[0]
        await interaction.response.defer()
        await v.refresh(interaction)


class ColorSelect(discord.ui.Select):
    def __init__(self, view):
        fid = view.sel.get("frame")
        opts = []
        for key, c in pa.COLORS.items():
            if fid:
                pr = frame_price(view.items, fid, key)
                desc = "✅ تملكه" if pr == 0 else (f"لون إضافي {pr:,}$" if owns_shape(view.items, fid) else f"{pr:,}$")
            else:
                desc = None
            opts.append(discord.SelectOption(label=f"اللون: {c['name']}", value=key, description=desc, default=(key == view.color)))
        super().__init__(placeholder="🎨 اختر اللون", min_values=1, max_values=1, options=opts, row=2)

    async def callback(self, interaction: discord.Interaction):
        v = self.view
        v.color = self.values[0]
        await interaction.response.defer()
        await v.refresh(interaction)


class DecorView(discord.ui.View):
    def __init__(self, user: discord.Member, info: dict, mode: str, items: set, titles: list, events_cfg: Optional[dict] = None):
        super().__init__(timeout=600)
        self.user, self.info, self.mode, self.items, self.titles = user, info, mode, items, titles
        self.store = mode == "store"
        self.tab, self.page, self.color = "frame", 0, "base"
        self.sel = {}
        self.eq = dict(frame=info["eq_frame"], bg=info["eq_bg"], title=info["eq_title"])
        self.pages = 1
        self.set_events(events_cfg or {})
        self.build()

    def set_events(self, cfg: dict):
        """أطقم الأحداث المفعّلة حالياً + أسعارها (تتحدث عند فتح اللوحة وعند أي شراء)."""
        active = set(cfg.get("active") or [])
        self.ecfg = cfg
        self.special = [st for ev, sets in pa.EVENT_SETS.items() if ev in active for st in sets]
        if self.tab == "special" and not self.special:
            self.tab, self.page = "frame", 0

    def special_price(self, st: dict) -> int:
        custom = (self.ecfg.get("prices") or {}).get(st.get("event") or "")
        try:
            custom = int(custom or 0)
        except (TypeError, ValueError):
            custom = 0
        return custom if custom > 0 else pa.set_price(st)

    # ───── أمان ─────
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user.id:
            await reply(interaction, "❌ هذي اللوحة مو لك. اكتب /store أو /inventory.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction, error, item):
        traceback.print_exception(type(error), error, error.__traceback__)
        try:
            await reply(interaction, f"❌ صار خطأ: `{str(error)[:120]}`", ephemeral=True)
        except Exception:
            pass

    # ───── خيارات القائمة حسب التبويب ─────
    def _all_options(self):
        t, it = self.tab, self.items
        out = []
        if self.store:
            if t == "frame":
                for i, f in enumerate([x for x in pa.FRAMES if not x.get("hidden")], 1):
                    own = owns_shape(it, f["id"])
                    out.append(discord.SelectOption(label=f"{i}. {f['name']}", value=f["id"],
                                                    description=f"✅ تملكه • ألوان إضافية {pa.PRICE_RECOLOR:,}$" if own else f"من {pa.PRICE_FRAME:,}$",
                                                    default=self.sel.get("frame") == f["id"]))
            elif t == "bg":
                for key, name in pa.BACKGROUNDS:
                    k = f"bg:{key}"
                    out.append(discord.SelectOption(label=name, value=k, description="✅ تملكها" if k in it else f"{pa.PRICE_BG:,}$",
                                                    default=self.sel.get("bg") == k))
            elif t == "set":
                for s in pa.SETS:
                    if not s.get("sale", True):      # أطقم الأحداث الحصرية ما تنباع
                        continue
                    own = f"set:{s['key']}" in it and f"frame:{s['frame']}:set:{s['key']}" in it
                    kind = {"game": "🎮", "event": "❄️"}.get(s["kind"], "🎌")
                    out.append(discord.SelectOption(label=s["name"], value=s["key"], emoji=kind,
                                                    description="✅ تملكه" if own else f"إطار + خلفية{' + لقب' if s['title'] else ''} • {pa.set_price(s):,}$",
                                                    default=self.sel.get("set") == s["key"]))
            elif t == "special":
                for s in self.special:
                    own = f"set:{s['key']}" in it and f"frame:{s['frame']}:set:{s['key']}" in it
                    ev = pa.EVENTS.get(s.get("event") or "", {})
                    out.append(discord.SelectOption(label=s["name"], value=s["key"], emoji=ev.get("emoji", "🎁"),
                                                    description="✅ تملكه" if own else f"إطار + خلفية{' + لقب' if s['title'] else ''} • {self.special_price(s):,}$",
                                                    default=self.sel.get("special") == s["key"]))
            elif t == "title":
                for ti in self.titles:
                    out.append(discord.SelectOption(label=ti["name"][:100], value=str(ti["id"]),
                                                    description="✅ تملكه" if f"title:{ti['id']}" in it else f"{ti['price']:,}$",
                                                    default=self.sel.get("title") == str(ti["id"])))
        else:
            if t == "frame":
                out.append(discord.SelectOption(label="الافتراضي (بلون السيرفر)", value="none", default=self.sel.get("frame") == "none"))
                owned = sorted(k.split(":", 1)[1] for k in it if k.startswith("frame:"))
                order = {f["id"]: i for i, f in enumerate(pa.FRAMES)}
                owned.sort(key=lambda v: (order.get(v.split(":")[0], 99), v))
                for v in owned:
                    if split_frame(v)[0]:
                        out.append(discord.SelectOption(label=frame_label(v)[:100], value=v, default=self.sel.get("frame") == v))
            elif t == "bg":
                out.append(discord.SelectOption(label="الافتراضية", value="none", default=self.sel.get("bg") == "none"))
                for k in sorted(x for x in it if x.startswith("bg:") or x.startswith("set:")):
                    out.append(discord.SelectOption(label=bg_label(k)[:100], value=k, default=self.sel.get("bg") == k))
            elif t == "title":
                out.append(discord.SelectOption(label="بدون لقب مشترى", value="0", default=self.sel.get("title") == "0"))
                for st in pa.SETS:      # ألقاب الأطقم اللي يملكها
                    if st["title"] and f"set:{st['key']}" in it:
                        v = str(pa.set_title_id(st["key"]))
                        out.append(discord.SelectOption(label=st["title"][:100], value=v, emoji="🎁", default=self.sel.get("title") == v))
                owned_pt = [pt.TITLE_BY_N[int(k.split(":", 1)[1])] for k in it
                            if k.startswith("ptitle:") and k.split(":", 1)[1].isdigit() and int(k.split(":", 1)[1]) in pt.TITLE_BY_N]
                owned_pt.sort(key=lambda t: (-pt.RARITY_ORDER.index(t["rarity"]), t["n"]))
                for t in owned_pt:
                    v = str(pt.title_id(t["n"]))
                    out.append(discord.SelectOption(label=t["name"][:100], value=v, emoji=pt.RARITY[t["rarity"]][1],
                                                    description=f"لقب بكج • {pt.RARITY[t['rarity']][0]}",
                                                    default=self.sel.get("title") == v))
                names = {str(x["id"]): x["name"] for x in self.titles}
                for k in sorted(x for x in it if x.startswith("title:")):
                    tid = k.split(":", 1)[1]
                    if tid in names:
                        out.append(discord.SelectOption(label=names[tid][:100], value=tid, default=self.sel.get("title") == tid))
        return out

    # ───── بناء المكونات ─────
    def build(self):
        self.clear_items()
        tabs = (TABS_STORE + TAB_SPECIAL if self.special else TABS_STORE) if self.store else TABS_INV
        for key, label, emoji in tabs:
            b = discord.ui.Button(label=label, emoji=emoji, row=0,
                                  style=discord.ButtonStyle.primary if key == self.tab else discord.ButtonStyle.secondary)
            b.callback = self._tab_cb(key)
            self.add_item(b)

        opts = self._all_options()
        self.pages = max(1, (len(opts) + PAGE - 1) // PAGE)
        self.page = min(self.page, self.pages - 1)
        chunk = opts[self.page * PAGE:(self.page + 1) * PAGE]
        if chunk:
            ph = {"frame": "🖼️ اختر الإطار", "bg": "🌄 اختر الخلفية", "set": "🎁 اختر الطقم", "special": "❄️ اختر الطقم الخاص", "title": "🏷️ اختر اللقب"}[self.tab]
            if self.pages > 1:
                ph += f" ({self.page + 1}/{self.pages})"
            self.add_item(ItemSelect(chunk, ph))
        if self.store and self.tab == "frame":
            self.add_item(ColorSelect(self))

        if self.pages > 1:
            prev = discord.ui.Button(emoji="◀️", row=3, disabled=self.page == 0)
            nxt = discord.ui.Button(emoji="▶️", row=3, disabled=self.page >= self.pages - 1)
            prev.callback, nxt.callback = self._page_cb(-1), self._page_cb(1)
            self.add_item(prev)
            self.add_item(nxt)

        plan = self.plan()
        if plan is None:
            act = discord.ui.Button(label="اختر عنصراً", row=3, disabled=True, style=discord.ButtonStyle.secondary)
        elif plan["owned"]:
            act = discord.ui.Button(label="تجهيز", emoji="✅", row=3, style=discord.ButtonStyle.success)
        else:
            act = discord.ui.Button(label=f"شراء {plan['price']:,}$" if plan["price"] else "أخذ مجاني", emoji="💳", row=3,
                                    style=discord.ButtonStyle.success)
        act.callback = self.on_action
        self.add_item(act)
        close = discord.ui.Button(label="إغلاق", emoji="✖️", row=3, style=discord.ButtonStyle.danger)
        close.callback = self.on_close
        self.add_item(close)

    def _tab_cb(self, key):
        async def cb(interaction: discord.Interaction):
            self.tab, self.page = key, 0
            await interaction.response.defer()
            await self.refresh(interaction)
        return cb

    def _page_cb(self, d):
        async def cb(interaction: discord.Interaction):
            self.page += d
            await interaction.response.defer()
            await self.refresh(interaction)
        return cb

    async def on_close(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            await interaction.delete_original_response()
        except Exception:
            pass
        self.stop()

    # ───── المعاينة والخطة ─────
    def plan(self):
        """ماذا يصير لو ضغط الزر الحين: {price, keys, owned, equip:{slot:value}, label} أو None"""
        t, s, it = self.tab, self.sel.get(self.tab), self.items
        if s is None:
            return None
        if not self.store:
            if t == "frame":
                if s == "none":
                    return dict(price=0, keys=[], owned=True, equip={"frame": ""}, label="الإطار الافتراضي")
                if f"frame:{s}" not in it or not split_frame(s)[0]:
                    return None
                return dict(price=0, keys=[], owned=True, equip={"frame": s}, label=frame_label(s))
            if t == "bg":
                if s == "none":
                    return dict(price=0, keys=[], owned=True, equip={"bg": ""}, label="الخلفية الافتراضية")
                return dict(price=0, keys=[], owned=True, equip={"bg": s}, label=bg_label(s)) if s in it else None
            if t == "title":
                if s == "0":
                    return dict(price=0, keys=[], owned=True, equip={"title": 0}, label="بدون لقب مشترى")
                ptl = pt.by_title_id(int(s)) if s.isdigit() else None
                if ptl:
                    return dict(price=0, keys=[], owned=True, equip={"title": int(s)}, label=pt.label(ptl)) if pt.item_key(ptl["n"]) in it else None
                st = pa.set_by_title_id(int(s))
                if st:
                    return dict(price=0, keys=[], owned=True, equip={"title": int(s)}, label=st["title"]) if f"set:{st['key']}" in it else None
                return dict(price=0, keys=[], owned=True, equip={"title": int(s)}, label=self._tname(s)) if f"title:{s}" in it else None
            return None
        if t == "frame":
            if s not in pa.FRAME_BY_ID or self.color not in pa.COLORS or pa.FRAME_BY_ID[s].get("hidden"):
                return None
            key = f"frame:{s}:{self.color}"
            pr = frame_price(it, s, self.color)
            return dict(price=pr, keys=[key], owned=pr == 0, equip={"frame": f"{s}:{self.color}"},
                        label=f"إطار {pa.FRAME_BY_ID[s]['name']} ({pa.COLORS[self.color]['name']})")
        if t == "bg":
            if not s.startswith("bg:") or s[3:] not in pa.BG_NAME:
                return None
            return dict(price=0 if s in it else pa.PRICE_BG, keys=[s], owned=s in it, equip={"bg": s}, label=bg_label(s))
        if t == "set":
            st = pa.SET_BY_KEY.get(s)
            if not st or not st.get("sale", True):
                return None
            fk, bk = f"frame:{st['frame']}:set:{s}", f"set:{s}"
            owned = fk in it and bk in it
            equip = {"frame": f"{st['frame']}:set:{s}", "bg": f"set:{s}"}
            if st["title"]:
                equip["title"] = pa.set_title_id(s)
            return dict(price=0 if owned else pa.set_price(st), keys=[fk, bk], owned=owned, equip=equip, label=f"طقم {st['name']}")
        if t == "special":
            st = next((x for x in self.special if x["key"] == s), None)
            if not st:
                return None
            fk, bk = f"frame:{st['frame']}:set:{s}", f"set:{s}"
            owned = fk in it and bk in it
            equip = {"frame": f"{st['frame']}:set:{s}", "bg": f"set:{s}"}
            if st["title"]:
                equip["title"] = pa.set_title_id(s)
            return dict(price=0 if owned else self.special_price(st), keys=[fk, bk], owned=owned, equip=equip, label=f"طقم {st['name']}")
        if t == "title":
            ti = next((x for x in self.titles if str(x["id"]) == s), None)
            if not ti:
                return None
            owned = f"title:{s}" in it
            return dict(price=0 if owned else ti["price"], keys=[f"title:{s}"], owned=owned, equip={"title": ti["id"]}, label=f"لقب {ti['name']}")
        return None

    def _tname(self, tid) -> str:
        ptl = pt.by_title_id(int(tid)) if str(tid).isdigit() else None
        if ptl:
            return ptl["name"]
        st = pa.set_by_title_id(int(tid)) if str(tid).lstrip("-").isdigit() else None
        if st:
            return st["title"]
        for x in self.titles:
            if str(x["id"]) == str(tid):
                return x["name"]
        return ""

    def candidate(self):
        """(frame, bg, title_text) اللي تنرسم بالمعاينة: المجهّز + العنصر المختار."""
        frame, bg, tid = self.eq["frame"], self.eq["bg"], self.eq["title"]
        p = self.plan()
        if p:
            frame = p["equip"].get("frame", frame)
            bg = p["equip"].get("bg", bg)
            tid = p["equip"].get("title", tid)
        name = self._tname(tid) if tid else self.info["legacy_title"]
        return frame, bg, name

    async def compose(self, note: Optional[str] = None):
        frame, bg, tname = self.candidate()
        png = await render_png(self.info, frame, bg, tname)
        file = discord.File(io.BytesIO(png), filename="card.png")
        p = self.plan()
        lines = []
        if note:
            lines.append(note)
        if p:
            if p["owned"]:
                lines.append(f"**{p['label']}** — ✅ " + ("تملكه" if self.store else "جاهز للتجهيز"))
            else:
                lines.append(f"**{p['label']}** — السعر: **${p['price']:,}**" +
                             (f" (لون إضافي لإطار تملكه)" if self.tab == "frame" and owns_shape(self.items, self.sel['frame']) else ""))
        else:
            if self.tab == "title" and self.store and not self.titles:
                lines.append("ما فيه ألقاب للبيع حالياً. الإدارة تضيفها من /dashboard ← 🎨 التزيين.\n🎁 ألقاب الألعاب النادرة تطلع من البكجات: اكتب **/store** ← البكجات")
            elif self.tab in ("frame", "bg", "title") and not self.store and len(self._all_options()) <= 1:
                lines.append("ما عندك عناصر هنا بعد. اشترها من /store 🛍️")
            else:
                lines.append("اختر من القائمة تحت لمعاينته على بطاقتك قبل الشراء." if self.store else "اختر عنصراً لمعاينته ثم تجهيزه.")
        if self.store:
            lines.append(f"💳 رصيدك: **${self.info['credits']:,}**")
        emb = discord.Embed(title="🛍️ المتجر" if self.store else "🎒 مقتنياتي", description="\n".join(lines), color=discord.Color.from_rgb(*self.info["accent"]))
        emb.set_image(url="attachment://card.png")
        return emb, file

    async def refresh(self, interaction: discord.Interaction, note: Optional[str] = None):
        self.build()
        emb, file = await self.compose(note)
        await interaction.edit_original_response(embed=emb, attachments=[file], view=self)

    # ───── شراء / تجهيز ─────
    async def on_action(self, interaction: discord.Interaction):
        await interaction.response.defer()
        gid, uid = interaction.guild_id, self.user.id
        self.items = await db.get_user_items(gid, uid)
        self.titles = await db.list_cosmetic_titles(gid)
        self.set_events(await db.get_events_cfg(gid))      # الحدث ممكن انوقف وهو فاتح اللوحة
        p = self.plan()
        if p is None:
            return await self.refresh(interaction, "⚠️ هذا الطقم الخاص ما عاد متاح (الحدث انتهى).")
        note = None
        if not p["owned"]:
            res = await db.buy_items(gid, uid, p["keys"], p["price"])
            if res == "funds":
                eco = await db.get_economy_data(gid, uid)
                self.info["credits"] = eco["credits"]
                return await self.refresh(interaction, f"❌ رصيدك ما يكفي لشراء **{p['label']}** (${p['price']:,}).")
            self.items = await db.get_user_items(gid, uid)
            if res == "ok":
                note = f"✅ تم شراء **{p['label']}** وتجهيزه!" if p["price"] else f"✅ أخذت **{p['label']}** وتجهز!"
            eco = await db.get_economy_data(gid, uid)
            self.info["credits"] = eco["credits"]
        else:
            note = f"✅ تم تجهيز **{p['label']}**."
        for slot, val in p["equip"].items():
            await db.set_equipped(gid, uid, slot, val)
            self.eq[slot] = val
            self.info["eq_" + slot] = val
        await self.refresh(interaction, note)


async def open_panel(interaction: discord.Interaction, mode: str):
    if not interaction.guild:
        return await reply(interaction, "❌ هذا الأمر داخل السيرفر فقط.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    member = interaction.guild.get_member(interaction.user.id) or interaction.user
    info = await build_info(interaction.client, interaction.guild, member)
    items = await db.get_user_items(interaction.guild_id, member.id)
    titles = await db.list_cosmetic_titles(interaction.guild_id)
    view = DecorView(member, info, mode, items, titles, await db.get_events_cfg(interaction.guild_id))
    emb, file = await view.compose()
    await interaction.followup.send(embed=emb, file=file, view=view, ephemeral=True)


class StoreHub(discord.ui.View):
    def __init__(self, bot):
        super().__init__(timeout=300)
        self.bot = bot

    @discord.ui.button(label="الرتب والعوائل", emoji="👑", style=discord.ButtonStyle.primary)
    async def roles(self, i: discord.Interaction, _):
        await self.bot.get_cog("Shop").open_shop(i)

    @discord.ui.button(label="التزيين", emoji="🎨", style=discord.ButtonStyle.primary)
    async def decor(self, i: discord.Interaction, _):
        await open_panel(i, "store")

    @discord.ui.button(label="البكجات", emoji="📦", style=discord.ButtonStyle.primary)
    async def packs(self, i: discord.Interaction, _):
        await self.bot.get_cog("Packs").open_packs(i)


class Decor(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="store", description="المتجر الموحد: الرتب والعوائل، التزيين، وبكجات الألقاب")
    @app_commands.guild_only()
    async def store(self, interaction: discord.Interaction):
        emb = discord.Embed(title="🛒 المتجر", color=discord.Color.gold(), description=(
            "👑 **الرتب والعوائل** — رتبة خاصة، عائلة، كلان\n"
            "🎨 **التزيين** — إطارات وخلفيات وألقاب للبروفايل\n"
            "📦 **البكجات** — ألقاب نادرة بنقاط اللعب"))
        await reply(interaction, embed=emb, view=StoreHub(self.bot), ephemeral=True)

    @app_commands.command(name="inventory", description="مقتنياتك: جهّز أي إطار أو خلفية أو لقب اشتريته مجاناً")
    @app_commands.guild_only()
    async def inventory(self, interaction: discord.Interaction):
        await open_panel(interaction, "inv")


async def setup(bot):
    await bot.add_cog(Decor(bot))
