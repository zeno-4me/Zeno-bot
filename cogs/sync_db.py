"""ينسخ كل الداتا من القاعدة الأساسية (DATABASE_URL) إلى الاحتياطية (DATABASE_URL_BACKUP).

⚠️ يمسح محتوى القاعدة الاحتياطية ويستبدله بنسخة من الأساسية. لا تعكس الاتجاه!
تشغيله (من جهازك أو أي مكان فيه الرابطين):
    DATABASE_URL=... DATABASE_URL_BACKUP=... python sync_db.py --yes
شغّله قبل ما يوصل Neon لحده الشهري، لأن Neon يمنع الاتصال لين يتجدد الحد.
"""
import asyncio
import os
import sys
from urllib.parse import urlparse

import asyncpg

from database import Database


def _host(url: str) -> str:
    return urlparse(url).hostname or "?"


async def main():
    src, dst = os.getenv("DATABASE_URL"), os.getenv("DATABASE_URL_BACKUP")
    if not src or not dst:
        sys.exit("لازم تحدد DATABASE_URL و DATABASE_URL_BACKUP")
    if src == dst:
        sys.exit("الرابطين نفس الشي!")
    print(f"من (أساسية):   {_host(src)}\nإلى (احتياطية): {_host(dst)}  ← بيتم مسحها واستبدالها")
    if "--yes" not in sys.argv:
        sys.exit("أضف --yes للتأكيد")

    sp = await asyncpg.create_pool(src, min_size=1, max_size=2)
    dp = await asyncpg.create_pool(dst, min_size=1, max_size=2)
    await Database(dst)._create_tables(dp)   # يتأكد إن الجداول موجودة بالاحتياطية

    async with sp.acquire() as s, dp.acquire() as d:
        tables = [r["tablename"] for r in await s.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")]
        async with d.transaction():
            for t in tables:
                cols = [r["column_name"] for r in await s.fetch(
                    "SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name=$1 "
                    "ORDER BY ordinal_position", t)]
                rows = await s.fetch(f'SELECT * FROM "{t}"')
                await d.execute(f'TRUNCATE TABLE "{t}"')
                if rows:
                    await d.copy_records_to_table(t, records=[tuple(r[c] for c in cols) for r in rows], columns=cols)
                print(f"  {t}: {len(rows)} صف")
            # رجّع عدّادات الـ SERIAL عشان الإضافات الجديدة ما تتعارض
            for r in await d.fetch("SELECT table_name, column_name FROM information_schema.columns "
                                   "WHERE table_schema='public' AND column_default LIKE 'nextval%'"):
                t, c = r["table_name"], r["column_name"]
                await d.execute(f"SELECT setval(pg_get_serial_sequence('\"{t}\"', '{c}'), "
                                f"COALESCE((SELECT MAX(\"{c}\") FROM \"{t}\"), 1), "
                                f"(SELECT MAX(\"{c}\") FROM \"{t}\") IS NOT NULL)")
    print("✅ تمت المزامنة")
    await sp.close()
    await dp.close()


if __name__ == "__main__":
    asyncio.run(main())
