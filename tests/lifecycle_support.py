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

"""Application startup for tests that drive an application without the server lifespan."""


async def start_application(app):
    """Run the startup of ``app``, then tell its server that ``app`` is ready.

    An ``AsgiServer`` answers 503 for an application until the application
    sends its ``ready``. The server lifespan sends it after ``on_startup``.
    """
    await app.on_startup()
    await app.server.application_ready(app)


async def announce_ready(server):
    """Send ``ready`` for every application of ``server`` that does not answer yet.

    A test that registers bots without ``on_startup`` uses this to open the
    HTTP surface, as the server lifespan does after the startup.
    """
    for app in list(server.applications.values()):
        if not server.is_enabled(app.code):
            await server.application_ready(app)
