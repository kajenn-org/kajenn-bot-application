# Telegram accounts for site members

**Document version:** 0.1 · **Last updated:** 2026-12-10 · **Status:** 🔴 UNDER REVIEW

The multi-account mode of `TelegramAccountApplication` gives each authenticated
member of a site their own personal Telegram session on one shared server. A
member asks an MCP client to send a message, and the message leaves from the
account of that member. The single-account mode in the
[personal account guide](telegram-account.md) does not change.

## Contract

- Each member has one encrypted session. Each REST and MCP call uses the session
  of the caller. No operational route takes an identity, so no route selects the
  session of another member.
- A member logs in to their own session through REST routes. The login routes
  are not MCP tools, so the code and the 2FA password never pass through an MCP
  client.
- The site policy is the ceiling of each member policy. A member can only reduce
  their own grants. An administrator can set a different ceiling for one member.
- A member revokes their own session. An administrator revokes the session of
  any member, but has no route to the messages of a member.
- An administrator deletes the session of a member. The deletion logs out the
  Telegram device, removes the files of the member and frees their slot.
- One `api_id` and one `api_hash` serve all sessions.
- Each member reads their own audit records. An administrator reads the audit
  records of any member.

## Configure

```python
from kajenn_bot_application import TelegramAccountApplication

applications = [(TelegramAccountApplication, {
    "code": "telegram",
    "api_id": 123456,
    "api_hash": api_hash_from_secret_store,
    "encryption_key": key_from_secret_store,
    "mode": "multi",
    "sessions_path": "/private/telegram-sessions",
    "member_tag": "SOFTWELL_MEMBER",
    "max_accounts": 50,
    "policy": {"operations": ["get_contacts", "request_message"], "chats": {"*": ["write"]}},
})]
```

The `telegram_account(...)` grammar element takes the same arguments. The
example in `examples/telegram_account_multi/config.py` uses it.

| Setting | Meaning |
|---|---|
| `mode` | `single` (default) or `multi` |
| `encryption_key` | Fernet key material. The application derives one key for each member from it. |
| `sessions_path` | Directory of the member sessions. `session_path` is not used. |
| `member_tag` | The tag that a member must hold. It replaces `telegram_account` on every member route. Default `telegram_account`. |
| `max_accounts` | The maximum number of member sessions. Default 50. |
| `policy` | The site ceiling and the initial policy of a new member. |

Give the member tag to the members through the identity provider of the site.
For a Kajenn site with Keycloak, the site administrator gives the tag to each
member in the authentication store.

## Routes

| Surface | URL | Required tag |
|---|---|---|
| Operational MCP | `/telegram/_meta/mcp` | member tag |
| Operational REST | `/telegram/_account/<operation>` | member tag |
| Own login | `/telegram/_self/start_login`, `/telegram/_self/complete_login` | member tag |
| Own policy | `/telegram/_self/get_policy`, `/telegram/_self/set_policy` | member tag |
| Own revocation | `/telegram/_self/revoke_session` | member tag |
| Member list | `/telegram/_admin/get_sessions` | `admin` |
| Member policy | `/telegram/_admin/get_policy`, `/telegram/_admin/set_policy` (with `identity`) | `admin` |
| Member revocation | `/telegram/_admin/revoke_session` (with `identity`) | `admin` |
| Member audit | `/telegram/_admin/get_audit_log` (with `identity`) | `admin` |
| Member deletion | `/telegram/_admin/delete_session` (with `identity`) | `admin` |
| OpenAPI/Swagger | `/telegram/_meta/api/schema_json`, `/telegram/_meta/api/docs` | `admin` or member tag |

All `_account`, `_self` and `_admin` routes accept POST only. The identity of a
member is the identity of the authenticated caller. An administrator without
the member tag cannot call operational routes.

## Log in

The first `start_login` with a valid phone number creates the session of the
member. Then:

1. Send `POST /telegram/_self/start_login` with `{"phone": "+39123456789"}`.
2. Read the login code in the Telegram application.
3. Send `POST /telegram/_self/complete_login` with `{"code": "12345"}`.
4. If the answer is `{"state": "password_required"}`, send
   `POST /telegram/_self/complete_login` with `{"password": "..."}`.

The answer `{"state": "authorized", "account": {...}}` ends the login. These
conditions apply:

- The phone number uses the international format, with `+` and 6 to 15 digits.
- A member can start at most 5 logins in one hour. The sixth answers 429 with
  `retry-after`.
- A login code expires 10 minutes after `start_login`. Then start again.
- A member with an authorized session must revoke it before a new login.
- When the site has `max_accounts` sessions, a new member gets 409.

## Policy

A new member receives the site policy. The member reads their policy and
ceiling with `_self/get_policy`. A member sends a smaller policy with
`_self/set_policy`. A policy that grants more than the ceiling answers 403. The
chat rules are those of the single-account mode: an exact chat entry replaces
the `*` entry.

An administrator sends `_admin/set_policy` with `identity` and `policy`. That
policy becomes both the ceiling and the policy of the member, and it can exceed
the site policy.

If the site lowers its policy, a member policy that exceeds the new ceiling is
replaced at startup by an empty policy. The member then sets new grants.

## Storage

Each member has two files in `sessions_path`: the session state and its
journal. The file name is an HMAC of the identity, so it does not show the
identity. Each member has a different Fernet key, derived from
`encryption_key` and the identity. The file `index.enc` holds the encrypted
list of member identities. One process holds a lock on each file, as in the
single-account mode.

At startup the application opens every session in the index and connects its
client. All sessions run in one process, with one Telegram connection for each
member. Operations of one member do not wait for operations of another member.

A session that does not open at startup does not stop the other members. For
example, its file does not decrypt, or Telegram refuses its connection. The
calls of that member answer 503. `_admin/get_sessions` shows the error name in
`failed`. A new `start_login` of the member opens the session again. If it
fails again, an administrator deletes the session with `_admin/delete_session`.
A failed session cannot log out, so its Telegram device stays authorized. The
member removes that device in the Telegram settings.

## Delete a member session

Send `POST /telegram/_admin/delete_session` with `{"identity": "..."}`. The
application logs out the Telegram device of the member. Then it removes the
state file, the journal and their lock files, and the identity from the index.
If Telegram does not confirm the logout, the deletion stops and the files stay.
A failed session counts toward `max_accounts` until an administrator deletes it.

## Register the MCP endpoint

Each member registers the endpoint once with their own credential:

```bash
claude mcp add -s user --transport http telegram https://<site>/telegram/_meta/mcp
```
