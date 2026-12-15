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

"""Bounded in-process delivery for one personal account subscription."""

import asyncio
from uuid import uuid4


class _Listener:
    def __init__(self, app, session, callback, capacity):
        self.id = uuid4().hex
        self.queue = asyncio.Queue(maxsize=capacity)
        session.listeners[self.id] = self
        self.task = asyncio.create_task(self._deliver(app, session, callback))

    def resync(self):
        while not self.queue.empty():
            self.queue.get_nowait()
        self.queue.put_nowait({"kind": "resync_required"})

    def offer(self, record):
        if self.queue.full():
            self.resync()
        else:
            self.queue.put_nowait(record.copy())

    async def _deliver(self, app, session, callback):
        # Keep the member context captured at subscription, never the producer's.
        try:
            while self.id in session.listeners:
                event = await self.queue.get()
                async with session.lock:
                    if not session.authorized or self.id not in session.listeners:
                        return
                    if not {"*", "get_events"}.intersection(session.policy["operations"]):
                        return
                    if "chat_id" in event and not app._allowed_chat(event["chat_id"], "read"):
                        continue
                try:
                    async with asyncio.timeout(30):
                        await callback(event)
                except Exception:
                    session.event_errors += 1
                    if event["kind"] == "resync_required":
                        return
                    self.resync()
        finally:
            session.listeners.pop(self.id, None)
