# Now Playing message: thumbnail + text + message ke andar wale buttons
import html
import json
import os
import re

import aiohttp

import config
from SHUKLAMUSIC import app


def _text_to_html(text):
    text = re.sub(r"<emoji id=[\"']?(\d+)[\"']?>(.*?)</emoji>",
                  r'<tg-emoji emoji-id="\1">\2</tg-emoji>', text, flags=re.S)
    text = re.sub(r'<a href=([^\s>"\']+)>', r'<a href="\1">', text)
    return text.strip().replace("\n", "<br>")


def _style(button):
    data = str(button.callback_data or "")
    if button.url:
        return "danger"
    if "Pause" in data or "Resume" in data or "Stop" in data:
        return "success"
    if data.startswith("qcount"):
        return "primary"
    return None


def _buttons_to_html(markup):
    rows = ""
    for row in markup.inline_keyboard:
        rows += "<tg-button-row>"
        for button in row:
            if button.url:
                attrs = f'type="url" url="{html.escape(button.url)}"'
            else:
                attrs = f'type="callback_data" data="{html.escape(str(button.callback_data))}"'
            style = _style(button)
            if style:
                attrs += f' style="{style}"'
            rows += f"<tg-button {attrs}>{html.escape(button.text)}</tg-button>"
        rows += "</tg-button-row>"
    return rows


async def _call(method, data, file_path=None):
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        if not file_path:
            async with session.post(url, json=data) as response:
                return await response.json()
        form = aiohttp.FormData()
        for key, value in data.items():
            form.add_field(key, json.dumps(value) if isinstance(value, dict) else str(value))
        with open(file_path, "rb") as file:
            form.add_field("thumbfile", file, filename="thumb.jpg")
            async with session.post(url, data=form) as response:
                return await response.json()


def _find_photo_id(result):
    for block in result.get("rich_message", {}).get("blocks", []):
        if block.get("type") == "photo":
            return block["photo"][-1]["file_id"]
    return None


class PlayerMessage:
    def __init__(self, chat_id, photo, caption):
        self.chat_id = chat_id
        self.photo = photo
        self.caption = caption
        self.file_id = None
        self.id = None

    def _payload(self, markup):
        file_path = None
        rich = {}
        if self.file_id or os.path.isfile(str(self.photo)):
            source = "tg://photo?id=thumb"
            media = self.file_id
            if not media:
                media = "attach://thumbfile"
                file_path = self.photo
            rich["media"] = [{"id": "thumb", "media": {"type": "photo", "media": media}}]
        else:
            source = html.escape(str(self.photo))
        rich["html"] = (
            f'<figure><img src="{source}" tg-spoiler/></figure>'
            f"<p>{_text_to_html(self.caption)}</p>"
            f"{_buttons_to_html(markup)}"
        )
        return {"chat_id": self.chat_id, "rich_message": rich}, file_path

    async def send(self, markup):
        data, file_path = self._payload(markup)
        result = await _call("sendRichMessage", data, file_path)
        if not result.get("ok"):
            raise RuntimeError(result.get("description"))
        self.id = result["result"]["message_id"]
        self.file_id = _find_photo_id(result["result"])

    async def edit_reply_markup(self, reply_markup):
        # Message edit karne pe premium emoji normal ho jaati hai, isliye edit band
        return

    async def delete(self):
        await app.delete_messages(self.chat_id, self.id)


async def send_player(chat_id, photo, caption, reply_markup):
    message = PlayerMessage(chat_id, photo, caption)
    try:
        await message.send(reply_markup)
        return message
    except Exception as ex:
        print(f"Rich player failed: {ex}")
        try:
            return await app.send_photo(
                chat_id, photo=photo, caption=caption,
                reply_markup=reply_markup, has_spoiler=True,
            )
        except TypeError:
            # purane Pyrogram me has_spoiler nahi hota
            return await app.send_photo(
                chat_id, photo=photo, caption=caption, reply_markup=reply_markup
            )
