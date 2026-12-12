"""تحديث القاعدة الاحتياطية يدوياً (البوت يسويها لحاله بعد كل رفع للكاش (كل 15 دقيقة)).
    DATABASE_URL=... DATABASE_URL_BACKUP=... python sync_db.py
"""
import asyncio
from database import db


async def main():
    await db.connect()
    print("✅ تمت المزامنة" if await db.pool.sync_backup() else "ما تمت (تأكد من DATABASE_URL_BACKUP)")
    await db.pool.close()


asyncio.run(main())
