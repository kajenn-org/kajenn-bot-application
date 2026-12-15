# Copyright 2025 Softwell S.r.l.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""One page of personal Telegram dialogs with live refresh."""

import asyncio


async def watch(app, page, chat_id):
    ready = asyncio.Event()
    restart = asyncio.Event()

    async def refresh(event):
        await ready.wait()
        if event["kind"] == "resync_required":
            restart.set()
            return
        if restart.is_set() or event["id"] <= page.cursor:
            return
        chat, mid = event["chat_id"], event["message_id"]
        dialog = (await app.get_dialog(chat))["item"]
        if dialog is None:
            page.dialogs.pop(chat, None)
        else:
            page.dialogs[chat] = dialog
        if chat == chat_id and event["kind"] != "read_changed":
            item = None
            if event["kind"] != "message_deleted":
                item = (await app.get_message(chat, mid))["item"]
            if item is None:
                page.rows.pop((chat, mid), None)
            else:
                page.rows[chat, mid] = item
        page.cursor = event["id"]

    sub = await app.subscribe_events(refresh)
    try:
        dialogs = await app.get_chats(summary=True)
        history = await app.get_messages(chat_id)
        page.dialogs = {d["id"]: d for d in dialogs["items"]}
        page.rows = {(chat_id, m["id"]): m for m in history["items"]}
        page.cursor = sub["after_id"]
        ready.set()
        await restart.wait()
    finally:
        await app.unsubscribe_events(sub["id"])
