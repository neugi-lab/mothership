# Chat channels

Three channels are wired, all born DISABLED: **Telegram**
(long-polling), **Slack** (Events API webhook), and
**WhatsApp** (Cloud API webhook). Nothing connects, polls,
accepts, or sends until a human enables a channel and
completes its setup below. There is no fake or preview
channel, and MotherShip ships no token for any of them.

Every channel shares the same contract:

- Only allowlisted peers get an answer. Anyone else is
  refused with **no reply** (a stranger does not even learn
  the channel is alive); the refusal is counted in the app
  event stream without storing the message text.
- Inbound text is untrusted data. It runs through the same
  chat pipeline as the app (persona, memory recall,
  redaction, dummy/live labelling), but channel turns get
  no Drone dispatch and no browser or MCP tools.
- Replies are **text only**. Non-text messages get a
  text-only notice. Long replies are split under the
  provider's message limit.
- Risky actions still need the existing single-use
  approval card in the app: a file proposal from a channel
  turn creates that card and writes nothing until a human
  approves it in chat or Proof. The channel reply says the
  card is waiting.
- A provider 429 is a hard stop: the channel stops and
  does not retry on its own. Disable and re-enable to
  resume. A rejected token stops it the same way.
- Secrets live in the encrypted vault or the environment,
  never in a setting, a chat message, a status payload, an
  event, or a log. The Settings card shows the honest
  state (off, idle with the missing piece named, ready,
  stopped).
- History per peer is in memory only (bounded), so a
  restart starts the channel conversation fresh. Memory
  recall is the same store the app chat uses.

## Telegram setup (all four, by the human)

1. Create a bot with @BotFather. Paste its token once into
   the **Telegram bot** connector in Settings; it goes into
   the encrypted vault as `telegram_bot_token` and is never
   displayed. Alternatively set
   `MOTHERSHIP_TELEGRAM_BOT_TOKEN` in the environment of
   the process that launches MotherShip.
2. Enable the telegram connector with the **send** scope.
   A bot token can send messages, so there is deliberately
   no read-only grant; even polling rides the send grant.
3. Tick **Telegram** under Settings, Chat channels.
4. Put your numeric chat id in **Telegram chat
   allowlist** (comma separated, at most 20). Empty means
   nobody: the channel stays idle and nothing polls.

Polling (Bot API long-poll `getUpdates`, sole host
`api.telegram.org`) runs only while the app server is
serving and all four are in place. Disabling the channel,
clearing the allowlist, revoking the connector, or
removing the vault token stops polling. Group chats work
only if the group's numeric chat id (negative) is
allowlisted; every member of that group can then talk to
the bot. Allowlist private chats unless you mean that.

## Slack setup (all of it, by the human)

Slack delivers by webhook, and the app binds loopback
only, so Slack needs your own public HTTPS endpoint in
front of it: a tunnel or reverse proxy that forwards
**only** `POST /api/channels/slack/events` to the app on
this machine. Exposing the whole app would expose every
other route to the internet; do not do that. The webhook
path itself is authenticated by Slack's signing secret,
the allowlist, and the enable tick, not by the app token.

1. Create a Slack app, add the bot scopes your workspace
   needs (`chat:write`, plus the history scope for where
   you will talk: `im:history` for DMs, `app_mentions:read`
   and/or `channels:history` for channels), and install it
   to your workspace.
2. Paste the bot token once into the **Slack bot**
   connector in Settings (vault `slack_bot_token`, never
   displayed), and the app's **signing secret** into the
   extra field on the same card (vault
   `slack_signing_secret`). Alternatively set
   `MOTHERSHIP_SLACK_BOT_TOKEN` and
   `MOTHERSHIP_SLACK_SIGNING_SECRET` in the environment.
3. Enable the slack connector with the **send** scope.
4. Tick **Slack** under Settings, Chat channels, and put
   your Slack **user id** (for example `U0123ABC456`, from
   your profile) in **Slack allowlist**. Channel ids
   (`C...`, `D...`) in the same list only narrow where
   those users may talk; a channel id alone lets nobody
   in, on purpose. Empty means nobody.
5. In the Slack app's Event Subscriptions, set the request
   URL to your public HTTPS address plus
   `/api/channels/slack/events`, and subscribe to
   `message.im` and/or `app_mention` (and
   `message.channels` only if you mean channel traffic).
   Complete steps 2 to 4 first: the URL verification
   challenge is answered only while the channel is fully
   enabled and the signature verifies.

Events are verified with the signing secret (`v0=` HMAC,
5-minute replay window) before any parsing; a bad
signature is refused and nothing runs. Bot messages,
edits, deletes, and joins are acknowledged and ignored,
provider retries are deduplicated by message id, and
replies post to `chat.postMessage` on `slack.com` only.

## WhatsApp setup (all of it, by the human)

WhatsApp also delivers by webhook, so it needs the same
kind of public HTTPS endpoint in front of the loopback
app, forwarding **only**
`/api/channels/whatsapp/webhook` (GET for Meta's
verification handshake, POST for messages). Do not expose
the whole app.

1. In your Meta app, set up WhatsApp Cloud API with your
   own business number. Create a system-user access token
   with WhatsApp messaging permission.
2. Paste the access token once into the **WhatsApp Cloud
   API** connector in Settings (vault
   `whatsapp_access_token`, never displayed), the **app
   secret** into its extra field (vault
   `whatsapp_app_secret`), and a **verify token** you
   invent into the third field (vault
   `whatsapp_verify_token`). Alternatively set
   `MOTHERSHIP_WHATSAPP_ACCESS_TOKEN`,
   `MOTHERSHIP_WHATSAPP_APP_SECRET`, and
   `MOTHERSHIP_WHATSAPP_VERIFY_TOKEN` in the environment.
3. Enable the whatsapp connector with the **send** scope.
4. Tick **WhatsApp** under Settings, Chat channels, put
   your number with country code in **WhatsApp
   allowlist**, and put the numeric **phone number id**
   from the Meta app (not the phone number) in **WhatsApp
   phone number id**. Empty allowlist means nobody.
5. In the Meta app's WhatsApp webhook settings, set the
   callback URL to your public HTTPS address plus
   `/api/channels/whatsapp/webhook`, enter the same verify
   token, and subscribe to the `messages` field. Complete
   steps 2 to 4 first: the verification challenge is
   echoed only while the channel is fully enabled and the
   verify token matches.

Messages are verified with the app secret
(`X-Hub-Signature-256` HMAC) before any parsing; a bad
signature is refused and nothing runs. Delivery status
receipts are acknowledged and ignored, batches are
handled message by message, redeliveries are deduplicated
by message id, and replies post to
`graph.facebook.com` under your phone number id only.
The Graph API version is pinned in
`mothership_app/webhook_channels.py`
(`GRAPH_API_VERSION`); Meta retires versions on a rolling
schedule, so bump it deliberately after checking the
current Graph API changelog.

## Honest bounds

- Live use needs your own accounts, tokens, and (for
  Slack/WhatsApp) your own public HTTPS tunnel or reverse
  proxy. MotherShip opens no public port, ships no
  tunnel, and makes no provider call while a channel is
  disabled or incompletely configured.
- The webhook paths skip the app-token and Host/Origin
  checks because a provider behind your proxy cannot
  present them; in exchange they check the provider
  signature (or verify token), the allowlist, and the
  enable tick before anything runs, cap the body, refuse
  duplicate signature headers and chunked encoding, and
  rate-limit. That is why the proxy must forward only
  those paths.
- Slack Socket Mode and WhatsApp template/broadcast
  sending are not built; this is Events API / Cloud API
  text chat with allowlisted peers only. Interactive
  buttons are never sent and never approve anything:
  approvals stay in the app.
- Disabling a channel, clearing its allowlist, revoking
  its connector, or removing its vault secrets refuses
  the next webhook and stops replies; nothing is queued.
