import asyncio
import random
import html
import time
from pyrogram import filters, enums
from pyrogram.enums import ChatType
from pyrogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)
import yt_dlp

import config
from SHUKLAMUSIC import app
from SHUKLAMUSIC.misc import _boot_
from SHUKLAMUSIC.plugins.sudo.sudoers import sudoers_list
from SHUKLAMUSIC.utils import bot_sys_stats
from SHUKLAMUSIC.utils.database import (
    add_served_chat,
    add_served_user,
    blacklisted_chats,
    get_lang,
    get_served_chats,
    get_served_users,
    is_banned_user,
    is_on_off,
)

# --- DATABASE FIX (Ping Jaisa) ---
try:
    from SHUKLAMUSIC.core.mongo import mongodb as db
except ImportError:
    try:
        from SHUKLAMUSIC.utils.database import mongodb as db
    except ImportError:
        from SHUKLAMUSIC.core.mongo import mongodb
        db = mongodb

from SHUKLAMUSIC.utils.decorators.language import LanguageStart
from SHUKLAMUSIC.utils.formatters import get_readable_time
from SHUKLAMUSIC.utils.inline import help_pannel, private_panel, start_panel
from config import BANNED_USERS
from strings import get_string

# ================================
#        DATABASE SETUP
# ================================
welcome_db = db.welcome_config

YUMI_PICS = [
    "https://n.uguu.se/DlpFAoxS.jpg",
    "https://d.uguu.se/jtBiNkmc.jpg",
    "https://d.uguu.se/KwggKBlJ.jpg",
]

CAROUSEL_SLIDES = [
    {
        "photo": YUMI_PICS[0],
        "text_suffix": "\n\n⚡ <b>ɪɴsᴛᴀɴᴛ sᴛʀᴇᴀᴍɪɴɢ</b>\n⚡ <b>sᴍᴏᴏᴛʜ ᴘʟᴀʏʙᴀᴄᴋ</b>\n⚡ <b>ᴄʀʏsᴛᴀʟ sᴏᴜɴᴅ | ɴᴏ ʟᴀɢ</b>",
    },
    {
        "photo": YUMI_PICS[1],
        "text_suffix": "\n\n🎧 <b>ʜɪɢʜ-ǫᴜᴀʟɪᴛʏ ᴍᴜsɪᴄ ᴘʟᴀʏᴇʀ ʙᴏᴛ</b>\n<i>ꜰᴏʀ ᴛᴇʟᴇɢʀᴀᴍ ɢʀᴏᴜᴘs & ᴄʜᴀɴɴᴇʟs</i>",
    },
    {
        "photo": YUMI_PICS[2],
        "text_suffix": "\n\n💡 <i>ᴛᴀᴘ ʜᴇʟᴘ ꜰᴏʀ ᴄᴏᴍᴍᴀɴᴅs</i>\n👑 <b>ᴘᴏᴡᴇʀᴇᴅ ʙʏ :</b> <i>sᴀsᴜᴋᴇ</i>",
    },
]

GREET = [
    "💞", "🥂", "🔍", "🧪", "🥂", "⚡️", "🔥",
]


def build_carousel_keyboard(base_panel: InlineKeyboardMarkup, index: int, user_id: int) -> InlineKeyboardMarkup:
    total = len(CAROUSEL_SLIDES)
    prev_idx = (index - 1) % total
    next_idx = (index + 1) % total

    nav_row = [
        InlineKeyboardButton(text="◀️ Prev", callback_data=f"wcar:{user_id}:{prev_idx}"),
        InlineKeyboardButton(text=f"{index + 1}/{total}", callback_data=f"wcar_noop:{user_id}"),
        InlineKeyboardButton(text="Next ▶️", callback_data=f"wcar:{user_id}:{next_idx}"),
    ]

    existing_rows = list(base_panel.inline_keyboard) if base_panel and base_panel.inline_keyboard else []
    return InlineKeyboardMarkup([nav_row] + existing_rows)


async def delete_sticker_after_delay(message, delay):
    await asyncio.sleep(delay)
    await message.delete()


# ================================
#      SET WELCOME COMMANDS
# ================================
@app.on_message(filters.command(["setwelcome_dm", "setwelcome_grp"]) & filters.user(7553434931))
async def set_welcome_msg(client, message):
    cmd = message.command[0].lower()
    msg_type = "welcome_dm" if "dm" in cmd else "welcome_group"

    if len(message.command) < 2 and not message.reply_to_message:
        await message.reply_text(
            f"❌ <b>Usage:</b>\n<code>/{cmd} [Your HTML Message]</code>\n\n"
            "<b>Variables:</b>\n"
            "<code>{name}</code> - First Name\n"
            "<code>{mention}</code> - User Link\n"
            "<code>{username}</code> - @Username\n"
            "<code>{bot_name}</code> - Bot Name\n"
            "<code>{chat_name}</code> - Chat Name (Group only)"
        )
        return

    try:
        if message.reply_to_message:
            new_msg = message.reply_to_message.text.html or message.reply_to_message.caption.html
        else:
            new_msg = message.text.html.split(None, 1)[1]
    except (IndexError, AttributeError):
        return await message.reply_text("❌ Text extract nahi kar paya. Dobara try karein.")

    await welcome_db.update_one(
        {"_id": msg_type},
        {"$set": {"message": new_msg}},
        upsert=True
    )

    await message.reply_text(f"✅ <b>{msg_type.replace('_', ' ').upper()} message has been set!</b>")


@app.on_message(filters.command(["resetwelcome"]) & filters.user(7553434931))
async def reset_welcome_msg(client, message):
    cmd_args = message.command
    msg_type = "welcome_dm"
    if len(cmd_args) > 1 and cmd_args[1].lower() in ("grp", "group"):
        msg_type = "welcome_group"
    result = await welcome_db.delete_one({"_id": msg_type})
    if result.deleted_count:
        await message.reply_text(
            f"✅ <b>{msg_type.replace('_', ' ').upper()} reset!</b>\n"
            "<i>Bot will now use the default start message from en.yml (with new Crypto & UPI features).</i>"
        )
    else:
        await message.reply_text(
            f"ℹ️ <b>No custom {msg_type.replace('_', ' ')} was saved.</b>\n"
            "<i>Already using the default message.</i>"
        )


# Helper to get welcome text
async def get_welcome_caption(msg_type, default_text, user, bot, chat=None):
    data = await welcome_db.find_one({"_id": msg_type})

    if data and "message" in data:
        text = data["message"]
        text = text.replace("{name}", user.first_name)
        text = text.replace("{mention}", user.mention)
        text = text.replace("{username}", f"@{user.username}" if user.username else "No Username")
        text = text.replace("{bot_name}", bot.first_name)
        if chat:
            text = text.replace("{chat_name}", chat.title)
        return text

    return default_text


# ================================
#        START COMMAND (DM)
# ================================
@app.on_message(filters.command(["start"]) & filters.private & ~BANNED_USERS)
@LanguageStart
async def start_pm(client, message: Message, _):
    # --- REACTION START ---
    try:
        await message.react(emoji="😘")
    except Exception:
        pass
    # --- REACTION END ---

    # --- ANIMATION START ---
    emoji_splash = await message.reply_text(
        '<emoji id=6219943402952204798>💜</emoji>  <emoji id=5260567255145539253>🥂</emoji>'
    )
    await asyncio.sleep(0.5)
    await emoji_splash.delete()

    loading_1 = await message.reply_text(random.choice(GREET))
    await add_served_user(message.from_user.id)

    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>ᴅɪηɢ ᴅᴏηɢ.❤️‍🔥</b>")
    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>ᴅɪηɢ ᴅᴏηɢ..❤️‍🔥</b>")
    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>ᴅɪηɢ ᴅᴏηɢ...❤️‍🔥</b>")
    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>sʜɪᴋɪᴍᴏʀɪ</b>")
    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>sʜɪᴋɪᴍᴏʀɪ × </b>")
    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>sʜɪᴋɪᴍᴏʀɪ × ᴍᴜsɪᴄ ♪</b>")
    await asyncio.sleep(0.1)
    await loading_1.edit_text("<b>sᴛᴧʀᴛed!🥀</b>")
    await asyncio.sleep(0.1)
    await loading_1.delete()
    # --- ANIMATION END ---

    if len(message.text.split()) > 1:
        name = message.text.split(None, 1)[1]
        if name[0:4] == "help":
            keyboard = help_pannel(_)
            await message.reply_video(
                "https://n.uguu.se/DlpFAoxS.jpg",
                caption=_["help_1"].format(config.SUPPORT_CHAT),
                reply_markup=keyboard,
            )
        elif name[0:3] == "sud":
            await sudoers_list(client=client, message=message, _=_)
        elif name[0:3] == "inf":
            m = await message.reply_text("🔎")
            query = str(name).replace("info_", "", 1)
            query = f"https://www.youtube.com/watch?v={query}"
            video_url = query

            def _fetch_yt_info():
                opts = {
                    "quiet": True,
                    "no_warnings": True,
                    "skip_download": True,
                    "noplaylist": True,
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    return ydl.extract_info(video_url, download=False) or {}

            loop = asyncio.get_event_loop()
            info = await loop.run_in_executor(None, _fetch_yt_info)
            title = info.get("title") or "Unknown"
            dur_sec = int(info.get("duration") or 0)
            hh, rem = divmod(dur_sec, 3600)
            mm, ss = divmod(rem, 60)
            duration = f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm}:{ss:02d}"
            vc = int(info.get("view_count") or 0)
            if vc >= 1_000_000_000:
                views = f"{vc / 1_000_000_000:.1f}B views"
            elif vc >= 1_000_000:
                views = f"{vc / 1_000_000:.1f}M views"
            elif vc >= 1_000:
                views = f"{vc / 1_000:.1f}K views"
            else:
                views = f"{vc} views" if vc else "Unknown Views"
            thumbnail = info.get("thumbnail") or ""
            channellink = info.get("channel_url") or info.get("uploader_url") or ""
            channel = info.get("uploader") or info.get("channel") or "Unknown"
            link = video_url
            ud = info.get("upload_date") or ""
            if len(ud) == 8:
                months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
                published = f"{ud[6:]} {months[int(ud[4:6])-1]} {ud[:4]}"
            else:
                published = ud or "Unknown"
            searched_text = _["start_6"].format(
                title, duration, views, published, channellink, channel, app.mention
            )
            key = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(text=_["S_B_8"], url=link),
                        InlineKeyboardButton(text=_["S_B_9"], url=config.SUPPORT_CHAT),
                    ],
                ]
            )
            await m.delete()
            await app.send_video(
                chat_id=message.chat.id,
                video=thumbnail,
                caption=searched_text,
                reply_markup=key,
            )
    else:
        out = private_panel(_)
        served_chats = len(await get_served_chats())
        served_users = len(await get_served_users())
        UP, CPU, RAM, DISK = await bot_sys_stats()

        # --- GET CUSTOM OR DEFAULT CAPTION ---
        default_caption = _["start_2"].format(
            message.from_user.mention, app.mention, UP, DISK, CPU, RAM, served_users, served_chats
        )

        # Checking DB for Custom DM Message
        final_caption = await get_welcome_caption(
            "welcome_dm",
            default_caption,
            message.from_user,
            await client.get_me(),
        )

        base_markup = InlineKeyboardMarkup(out)
        slide_caption = f"{final_caption}{CAROUSEL_SLIDES[0]['text_suffix']}"

        await message.reply_photo(
            photo=CAROUSEL_SLIDES[0]["photo"],
            caption=slide_caption,
            reply_markup=build_carousel_keyboard(base_markup, 0, message.from_user.id),
        )

        if await is_on_off(2):
            await app.send_message(
                chat_id=config.LOGGER_ID,
                text=f"❖ {message.from_user.mention} ᴊᴜsᴛ sᴛᴀʀᴛᴇᴅ ᴛʜᴇ ʙᴏᴛ.\n\n<b>๏ ᴜsᴇʀ ɪᴅ :</b> <code>{message.from_user.id}</code>\n<b>๏ ᴜsᴇʀɴᴀᴍᴇ :</b> @{message.from_user.username}",
            )


# ================================
#   CAROUSEL CALLBACK HANDLERS
# ================================
@app.on_callback_query(filters.regex(r"^wcar:(\d+):(\d+)$"))
async def welcome_carousel_cb(client, callback: CallbackQuery):
    owner_id = int(callback.matches[0].group(1))
    idx = int(callback.matches[0].group(2))

    if callback.from_user.id != owner_id:
        return await callback.answer("Yeh buttons sirf aapke apni start menu ke liye hain!", show_alert=True)

    language = await get_lang(callback.message.chat.id)
    _ = get_string(language)
    out = private_panel(_)
    served_chats = len(await get_served_chats())
    served_users = len(await get_served_users())
    UP, CPU, RAM, DISK = await bot_sys_stats()

    default_caption = _["start_2"].format(
        callback.from_user.mention, app.mention, UP, DISK, CPU, RAM, served_users, served_chats
    )
    final_caption = await get_welcome_caption(
        "welcome_dm",
        default_caption,
        callback.from_user,
        await client.get_me(),
    )

    slide = CAROUSEL_SLIDES[idx % len(CAROUSEL_SLIDES)]
    new_caption = f"{final_caption}{slide['text_suffix']}"

    try:
        await callback.message.edit_media(
            media=InputMediaPhoto(media=slide["photo"], caption=new_caption),
            reply_markup=build_carousel_keyboard(InlineKeyboardMarkup(out), idx, owner_id),
        )
    except Exception:
        pass

    await callback.answer()


@app.on_callback_query(filters.regex(r"^wcar_noop:(\d+)$"))
async def welcome_carousel_noop(client, callback: CallbackQuery):
    await callback.answer()


# ================================
#        START COMMAND (GROUP)
# ================================
@app.on_message(filters.command(["start"]) & filters.group & ~BANNED_USERS)
@LanguageStart
async def start_gp(client, message: Message, _):
    # --- REACTION START ---
    try:
        await message.react(emoji="😘")
    except Exception:
        pass
    # --- REACTION END ---

    out = start_panel(_)
    uptime = int(time.time() - _boot_)

    # --- GET CUSTOM OR DEFAULT CAPTION ---
    default_caption = _["start_1"].format(app.mention, get_readable_time(uptime))

    final_caption = await get_welcome_caption(
        "welcome_group",
        default_caption,
        message.from_user,
        await client.get_me(),
        message.chat,
    )

    await message.reply_video(
        "https://files.catbox.moe/zrh3z9.mp4",
        caption=final_caption,
        reply_markup=InlineKeyboardMarkup(out),
    )
    return await add_served_chat(message.chat.id)


# ================================
#        NEW MEMBER WELCOME
# ================================
@app.on_message(filters.new_chat_members, group=-1)
async def welcome(client, message: Message):
    for member in message.new_chat_members:
        try:
            language = await get_lang(message.chat.id)
            _ = get_string(language)
            if await is_banned_user(member.id):
                try:
                    await message.chat.ban_member(member.id)
                except:
                    pass
            if member.id == app.id:
                if message.chat.type != ChatType.SUPERGROUP:
                    await message.reply_text(_["start_4"])
                    return await app.leave_chat(message.chat.id)
                if message.chat.id in await blacklisted_chats():
                    await message.reply_text(
                        _["start_5"].format(
                            app.mention,
                            f"https://t.me/{app.username}?start=sudolist",
                            config.SUPPORT_CHAT,
                        ),
                        disable_web_page_preview=True,
                    )
                    return await app.leave_chat(message.chat.id)

                out = start_panel(_)

                # --- GET CUSTOM OR DEFAULT CAPTION ---
                default_caption = _["start_3"].format(
                    message.from_user.mention,
                    app.mention,
                    message.chat.title,
                    app.mention,
                )

                final_caption = await get_welcome_caption(
                    "welcome_group",
                    default_caption,
                    member,
                    await client.get_me(),
                    message.chat,
                )

                await message.reply_video(
                    "https://files.catbox.moe/zrh3z9.mp4",
                    caption=final_caption,
                    reply_markup=InlineKeyboardMarkup(out),
                )
                await add_served_chat(message.chat.id)
                await message.stop_propagation()
        except Exception as ex:
            print(ex)
