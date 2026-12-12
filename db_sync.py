"""نسخ البيانات بين القاعدة الأساسية والاحتياطية.

- to_backup: نسخة كاملة من الأساسية للاحتياطية، مع لقطة مرجعية (schema zeno_base).
- restore:   بعد رجوع الأساسية، ينقل لها بس اللي تغير بالاحتياطية وقت التوقف.
"""
BASE = "zeno_base"
STATE = "zeno_sync_state"


async def ensure_state(conn):
    await conn.execute(f"CREATE TABLE IF NOT EXISTS {STATE} "
                       "(id INT PRIMARY KEY, synced BOOLEAN DEFAULT FALSE, used BOOLEAN DEFAULT FALSE)")
    await conn.execute(f"INSERT INTO {STATE} (id) VALUES (1) ON CONFLICT DO NOTHING")


async def read_state(conn):
    await ensure_state(conn)
    return await conn.fetchrow(f"SELECT synced, used FROM {STATE} WHERE id = 1")


async def _tables(conn, schema="public"):
    rows = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = $1", schema)
    return [r["tablename"] for r in rows if r["tablename"] != STATE]


async def _columns(conn, table, schema="public"):
    rows = await conn.fetch("SELECT column_name FROM information_schema.columns "
                            "WHERE table_schema = $1 AND table_name = $2 ORDER BY ordinal_position", schema, table)
    return [r["column_name"] for r in rows]


def _q(cols):
    return ", ".join(f'"{c}"' for c in cols)


async def _fix_sequences(conn, offset=0):
    rows = await conn.fetch("SELECT table_name, column_name FROM information_schema.columns "
                            "WHERE table_schema = 'public' AND column_default LIKE 'nextval%'")
    for r in rows:
        t, c = r["table_name"], r["column_name"]
        await conn.execute(f"SELECT setval(pg_get_serial_sequence('public.\"{t}\"', '{c}'), "
                           f'COALESCE((SELECT MAX("{c}") FROM public."{t}"), 0) + {int(offset) + 1}, false)')


async def to_backup(primary_pool, backup_pool):
    async with primary_pool.acquire() as s, backup_pool.acquire() as d:
        await ensure_state(d)
        async with s.transaction(isolation="repeatable_read", readonly=True), d.transaction():
            # لا تمسح تعديلات موجودة بالاحتياطية وما انرجعت للأساسية
            if await d.fetchval(f"SELECT used FROM {STATE} WHERE id = 1 FOR UPDATE"):
                return False
            await d.execute(f"DROP SCHEMA IF EXISTS {BASE} CASCADE")
            await d.execute(f"CREATE SCHEMA {BASE}")
            dst_tables = set(await _tables(d))
            for t in await _tables(s):
                if t not in dst_tables:
                    print(f"⚠️ مزامنة: الجدول {t} غير موجود بالاحتياطية، تم تخطيه")
                    continue
                have = set(await _columns(d, t))
                cols = [c for c in await _columns(s, t) if c in have]
                rows = await s.fetch(f'SELECT {_q(cols)} FROM public."{t}"')
                await d.execute(f'TRUNCATE public."{t}"')
                if rows:
                    await d.copy_records_to_table(t, schema_name="public", columns=cols,
                                                  records=[tuple(r) for r in rows])
                await d.execute(f'CREATE TABLE {BASE}."{t}" AS TABLE public."{t}"')
            # أرقام الاحتياطية تبدأ بعيد عشان ما تتعارض مع أرقام الأساسية وقت الإرجاع
            await _fix_sequences(d, offset=1_000_000)
            await d.execute(f"UPDATE {STATE} SET synced = TRUE WHERE id = 1")
    return True


async def restore(backup_pool, primary_pool):
    async with backup_pool.acquire() as s, primary_pool.acquire() as d:
        async with d.transaction():
            primary_tables = set(await _tables(d))
            for t in await _tables(s, BASE):
                if t not in primary_tables:
                    continue
                have = set(await _columns(d, t))
                cols = [c for c in await _columns(s, t, BASE) if c in have]
                pk = [r["attname"] for r in await d.fetch(
                    "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
                    "ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indrelid = $1::text::regclass AND i.indisprimary", f'public."{t}"')]
                changed = await s.fetch(f'SELECT {_q(cols)} FROM public."{t}" '
                                        f'EXCEPT SELECT {_q(cols)} FROM {BASE}."{t}"')
                if pk:
                    gone = await s.fetch(f'SELECT {_q(pk)} FROM {BASE}."{t}" '
                                         f'EXCEPT SELECT {_q(pk)} FROM public."{t}"')
                    where = " AND ".join(f'"{c}" = ${n}' for n, c in enumerate(pk, 1))
                    for r in gone:
                        await d.execute(f'DELETE FROM public."{t}" WHERE {where}', *tuple(r))
                sql = (f'INSERT INTO public."{t}" ({_q(cols)}) VALUES '
                       f'({", ".join(f"${n}" for n in range(1, len(cols) + 1))})')
                if pk:
                    rest = [c for c in cols if c not in pk]
                    sets = ", ".join(f'"{c}" = EXCLUDED."{c}"' for c in rest)
                    sql += f" ON CONFLICT ({_q(pk)}) " + (f"DO UPDATE SET {sets}" if rest else "DO NOTHING")
                for r in changed:
                    try:
                        async with d.transaction():
                            await d.execute(sql, *tuple(r))
                    except Exception as e:
                        print(f"⚠️ إرجاع: تعذر صف في {t}: {e}")
            await _fix_sequences(d)
        await s.execute(f"UPDATE {STATE} SET used = FALSE WHERE id = 1")
