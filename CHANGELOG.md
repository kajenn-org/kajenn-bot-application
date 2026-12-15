# Changelog

All notable changes to kajenn-bot-application are recorded here. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions
follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Personal Telegram accounts support optional dialog previews and unread counts,
  individual dialog and message lookups, and in-process subscriptions backed by
  event replay. Read updates are recorded as `read_changed` (#23).

## [0.3.0b1] — 2026-12-11

### Changed

- **Breaking:** the package requires kajenn 0.10.1 or newer (before: 0.4.1).
  Upgrade kajenn together with this package (#14).
- **Breaking:** the MCP endpoint of each application moves from
  `/<mount>/_mcp` to `/<mount>/_meta/mcp`. A tool name is now the route path
  with `.` as separator, for example `_account.send_text` or
  `_admin.send_message`. Register your MCP clients again (#14).
- **Breaking:** routes use the kajenn channel `api` in place of `rest`. The
  server gets authentication from its `_auth` application, not from the
  `channels` server argument. Update your host configuration as the examples
  show (#14).

### Added

- `TelegramAccountApplication` has a multi-account mode (`mode="multi"`). Each
  authenticated member of a site has their own encrypted Telegram session on
  one server. Members log in to their own session through REST routes under
  `_self`. The site policy is the ceiling of each member policy. An
  administrator sets member ceilings, revokes and deletes member sessions, and
  reads member audit records. The single-account mode does not change (#13).
- `TelegramAccountApplication` has 37 MCP tools. The new tools download and
  send media, transcribe voice messages locally, react, mark chats read,
  archive, mute, pin, block, edit the profile, list contacts, forward
  messages, schedule messages, and create and vote on polls.
- `TelegramAccountApplication` keeps an encrypted journal of received events
  (`get_events`) and of operations (`get_audit_log`). Clients can queue texts
  that an administrator approves before they are sent (`request_message`,
  `get_message_requests`, `decide_message`).
- The optional extra `transcription` installs the local speech engine
  (faster-whisper).
