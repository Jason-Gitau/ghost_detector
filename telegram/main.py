import os
import sys
import asyncio
import logging

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import (
    FloodWaitError,
    RPCError,
    ChatWriteForbiddenError,
    ChannelPrivateError,
    UserBannedInChannelError,
    ChatAdminRequiredError,
    UserDeactivatedBanError,
    UserDeactivatedError,
)

# Errors that mean "this will never succeed by retrying" — fail fast instead
# of hammering Telegram with the same forbidden request, which is the kind
# of pattern that gets accounts flagged.
NON_RETRYABLE_ERRORS = (
    ChatWriteForbiddenError,
    ChannelPrivateError,
    UserBannedInChannelError,
    ChatAdminRequiredError,
    UserDeactivatedBanError,
    UserDeactivatedError,
)


class PermanentUploadError(Exception):
    """Raised when the error affects the whole chat/account, not just one file — abort the batch."""

# --- CONFIGURATION (loaded from .env) ---
load_dotenv()

API_ID = os.getenv('API_ID')
API_HASH = os.getenv('API_HASH')
CHANNEL_TARGET = os.getenv('CHANNEL_TARGET')
VIDEO_DIRECTORY = os.getenv('VIDEO_DIRECTORY')
SESSION_NAME = os.getenv('SESSION_NAME', 'my_user_session')
UPLOADED_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'uploaded_videos.txt')
MAX_RETRIES = 3
VALID_EXTENSIONS = ('.mp4', '.mkv', '.avi', '.mov')
# ---------------------

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%H:%M:%S',
)
log = logging.getLogger(__name__)


def load_config():
    missing = [
        name for name, val in (
            ('API_ID', API_ID),
            ('API_HASH', API_HASH),
            ('CHANNEL_TARGET', CHANNEL_TARGET),
            ('VIDEO_DIRECTORY', VIDEO_DIRECTORY),
        ) if not val
    ]
    if missing:
        log.error(f"Missing required setting(s) in .env: {', '.join(missing)}")
        sys.exit(1)
    try:
        api_id = int(API_ID)
    except ValueError:
        log.error("API_ID in .env must be an integer.")
        sys.exit(1)
    # A numeric CHANNEL_TARGET must be passed to Telethon as an int, not a
    # digit-string, or entity resolution behaves differently (and can fail).
    channel_target = CHANNEL_TARGET
    if channel_target.lstrip('-').isdigit():
        channel_target = int(channel_target)
    return api_id, API_HASH, channel_target, VIDEO_DIRECTORY


def load_uploaded_set():
    if not os.path.exists(UPLOADED_LOG):
        return set()
    with open(UPLOADED_LOG, 'r') as f:
        return set(line.strip() for line in f if line.strip())


def mark_uploaded(video_name):
    with open(UPLOADED_LOG, 'a') as f:
        f.write(video_name + '\n')


def progress_callback(current, total):
    pct = current / total * 100
    sys.stdout.write(f"\r    Progress: {pct:6.2f}% ({current}/{total} bytes)")
    sys.stdout.flush()


async def upload_one(client, entity, video_path, video_name):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            await client.send_file(
                entity=entity,
                file=video_path,
                caption=video_name,
                supports_streaming=True,
                progress_callback=progress_callback,
            )
            print()  # newline after progress bar
            return True
        except FloodWaitError as e:
            wait = e.seconds + 1
            log.warning(f"Rate limited by Telegram. Waiting {wait}s before retrying...")
            await asyncio.sleep(wait)
        except UserDeactivatedBanError:
            raise PermanentUploadError("This account has been BANNED by Telegram.")
        except NON_RETRYABLE_ERRORS as e:
            raise PermanentUploadError(
                f"This account cannot post to the target chat ({e}). Check CHANNEL_TARGET "
                "in .env and that this account is an admin with 'Post Messages' rights."
            )
        except RPCError as e:
            log.error(f"Telegram error on attempt {attempt}/{MAX_RETRIES} for {video_name}: {e}")
            await asyncio.sleep(2 * attempt)
        except OSError as e:
            log.error(f"File/network error on attempt {attempt}/{MAX_RETRIES} for {video_name}: {e}")
            await asyncio.sleep(2 * attempt)
        except Exception as e:
            log.error(f"Unexpected error on attempt {attempt}/{MAX_RETRIES} for {video_name}: {e}")
            await asyncio.sleep(2 * attempt)
    return False


async def upload_videos():
    api_id, api_hash, channel_target, video_directory = load_config()

    if not os.path.isdir(video_directory):
        log.error(f"Directory '{video_directory}' does not exist.")
        return

    videos = sorted(
        f for f in os.listdir(video_directory)
        if f.lower().endswith(VALID_EXTENSIONS)
        and os.path.isfile(os.path.join(video_directory, f))
    )
    if not videos:
        log.info("No matching video files found in the directory.")
        return

    already_uploaded = load_uploaded_set()
    pending = [v for v in videos if v not in already_uploaded]
    skipped = len(videos) - len(pending)
    if skipped:
        log.info(f"Skipping {skipped} already-uploaded file(s).")
    if not pending:
        log.info("Nothing new to upload.")
        return

    log.info(f"Found {len(pending)} video(s) to upload.")

    async with TelegramClient(SESSION_NAME, api_id, api_hash) as client:
        log.info("Successfully authenticated with Telegram.")

        try:
            entity = await client.get_entity(channel_target)
        except (ValueError, RPCError) as e:
            log.error(f"Could not resolve channel '{channel_target}': {e}")
            log.error("Check CHANNEL_TARGET in .env (username, @handle, or numeric ID) "
                       "and make sure this account is a member of it.")
            return

        title = getattr(entity, 'title', None) or getattr(entity, 'username', None) or entity.id
        log.info(f"Resolved CHANNEL_TARGET '{channel_target}' -> chat '{title}' (id={entity.id})")

        try:
            perms = await client.get_permissions(entity, 'me')
            if not perms.is_admin and not getattr(perms, 'post_messages', True):
                log.error(f"This account does not have permission to post in '{title}'. "
                          "Make it an admin with 'Post Messages' rights, or fix CHANNEL_TARGET "
                          "if this is the wrong chat. Aborting before uploading anything.")
                return
        except (RPCError, ValueError) as e:
            log.warning(f"Could not verify posting permissions in advance: {e}")

        succeeded, failed = 0, []
        for video_name in pending:
            video_path = os.path.join(video_directory, video_name)
            size_mb = os.path.getsize(video_path) / (1024 * 1024)
            log.info(f"Uploading: {video_name} ({size_mb:.1f} MB)...")

            try:
                ok = await upload_one(client, entity, video_path, video_name)
            except PermanentUploadError as e:
                log.error(f"{e} Stopping batch — this would fail for every remaining file too.")
                failed.append(video_name)
                break

            if ok:
                log.info(f"Uploaded: {video_name}")
                mark_uploaded(video_name)
                succeeded += 1
            else:
                log.error(f"Giving up on {video_name} after {MAX_RETRIES} attempts.")
                failed.append(video_name)

        log.info(f"Done. {succeeded} uploaded, {len(failed)} failed.")
        if failed:
            log.info("Failed files: " + ", ".join(failed))


if __name__ == '__main__':
    try:
        asyncio.run(upload_videos())
    except KeyboardInterrupt:
        log.info("Interrupted by user.")
