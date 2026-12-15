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

"""The state of one Telegram session: storage, client, policy and login progress."""

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .account_events import _Listener


class _AccountSession:
    """One personal Telegram session.

    The single-account mode has one session with identity None. The multi-account
    mode has one session for each authenticated member identity.
    """

    def __init__(self, identity: str | None, path: Path, key: str):
        self.identity = identity
        self.path = path
        self.key = key
        self.lock = asyncio.Lock()
        self.client = None
        self.store = None
        self.journal = None
        self.saved_state = None
        self.policy = {"operations": [], "chats": {}}
        self.ceiling = None
        self.account = None
        self.authorized = False
        self.phone = None
        self.phone_code_hash = None
        self.password_pending = False
        self.login_started = None
        self.login_requests = []
        self.listeners: dict[str, _Listener] = {}
        self.event_errors = 0
        self.unscoped_deletions = 0

    @property
    def journal_path(self) -> Path:
        return self.path.with_name(self.path.name + ".journal.enc")

    def stop_listeners(self):
        for listener in self.listeners.values():
            if listener.task is not asyncio.current_task():
                listener.task.cancel()
        self.listeners.clear()

    def clear_login(self):
        self.phone = self.phone_code_hash = None
        self.password_pending = False
        self.login_started = None
