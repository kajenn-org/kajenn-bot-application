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

"""Mount one Telegram session for each member, with example token identities.

A production site uses its own identity provider, for example Keycloak, and
gives the member tag to its members. This example reads member tokens from the
environment so that it runs without one.
"""

import hmac

from genro_bag.resolvers import EnvResolver
from genro_routes import route

from kajenn import RoutedApplication
from kajenn.config.templates import CONFIGURATION_TEMPLATES
from kajenn.exceptions import HTTPUnauthorized
from kajenn.response import Response
from kajenn_bot_application import TelegramAccountApplication

MEMBER_TAG = "SITE_MEMBER"


class MemberIdentity(RoutedApplication):
    """Example tokens: each member token gives MEMBER_TAG; the admin token gives admin."""

    @route()
    def check(self, credential: str = "", channel: str = "") -> dict:
        admin = self.config("parameters.admin_token", default=None)
        if admin and hmac.compare_digest(credential, f"Bearer {admin}"):
            return {"identity": "admin", "tags": ["admin"], "data": {}}
        members = self.config("parameters.member_tokens", default=None) or ""
        for item in members.split(","):
            name, _, token = item.partition(":")
            if name and token and hmac.compare_digest(credential, f"Bearer {token}"):
                return {"identity": name, "tags": [MEMBER_TAG], "data": {}}
        raise HTTPUnauthorized("invalid account application credential")

    async def __call__(self, scope, receive, send):
        if scope.get("kajenn.kbus"):
            await super().__call__(scope, receive, send)
            return
        await Response("Not Found", status_code=404)(scope, receive, send)


class TelegramMembersConfiguration(CONFIGURATION_TEMPLATES["default"]):
    """Supply secrets from the environment; the site policy is the ceiling of each member."""

    def applications_section(self, cfg):
        apps = cfg.applications()
        app = apps.application(code="telegram", app_class=TelegramAccountApplication)
        app.telegram_account(
            api_id=EnvResolver("KAJENN_TELEGRAM_API_ID", dtype="L"),
            api_hash=EnvResolver("KAJENN_TELEGRAM_API_HASH"),
            encryption_key=EnvResolver("KAJENN_TELEGRAM_ACCOUNT_KEY"),
            mode="multi",
            sessions_path=EnvResolver("KAJENN_TELEGRAM_SESSIONS"),
            member_tag=MEMBER_TAG,
            max_accounts=50,
            policy={"operations": ["get_contacts", "request_message"], "chats": {"*": ["write"]}},
        )
        identity = apps.application(code="identity", app_class=MemberIdentity)
        identity.parameters(
            admin_token=EnvResolver("KAJENN_TELEGRAM_ADMIN_TOKEN"),
            member_tokens=EnvResolver("KAJENN_TELEGRAM_MEMBER_TOKENS"),
        )
        self.channels_section(cfg)

    def channels_section(self, cfg):
        channels = cfg.channels()
        channels.channel(name="rest", authentication_route="/identity/check")
        channels.channel(name="mcp", authentication_route="/identity/check")
