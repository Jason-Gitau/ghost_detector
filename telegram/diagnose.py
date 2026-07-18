import asyncio
import os

from dotenv import load_dotenv
from telethon import TelegramClient

load_dotenv()
API_ID = int(os.getenv('API_ID'))
API_HASH = os.getenv('API_HASH')
CHANNEL_TARGET = os.getenv('CHANNEL_TARGET')
if CHANNEL_TARGET.lstrip('-').isdigit():
    CHANNEL_TARGET = int(CHANNEL_TARGET)
SESSION_NAME = os.getenv('SESSION_NAME', 'my_user_session')


async def main():
    async with TelegramClient(SESSION_NAME, API_ID, API_HASH) as client:
        print(f"CHANNEL_TARGET in .env is: {CHANNEL_TARGET!r}\n")

        print("=== All dialogs whose title/username contains 'test' (case-insensitive) ===")
        async for dialog in client.iter_dialogs():
            name = dialog.name or ''
            username = getattr(dialog.entity, 'username', None) or ''
            if 'test' in name.lower() or 'test' in username.lower():
                e = dialog.entity
                print(f"  name={name!r} username={username!r} id={e.id} "
                      f"type={type(e).__name__}")

        print("\n=== What CHANNEL_TARGET actually resolves to ===")
        try:
            entity = await client.get_entity(CHANNEL_TARGET)
            print(f"  resolved: title={getattr(entity, 'title', None)!r} "
                  f"username={getattr(entity, 'username', None)!r} "
                  f"id={entity.id} type={type(entity).__name__}")

            perms = await client.get_permissions(entity, 'me')
            print(f"\n=== Your permissions in that chat ===")
            print(f"  is_admin={perms.is_admin} is_creator={perms.is_creator} "
                  f"post_messages={getattr(perms, 'post_messages', 'n/a')}")
        except Exception as e:
            print(f"  FAILED to resolve/check: {type(e).__name__}: {e}")

if __name__ == '__main__':
    asyncio.run(main())
