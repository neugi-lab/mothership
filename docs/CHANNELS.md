# Chat channels

One channel is wired: **Telegram**, born DISABLED.
WhatsApp and Slack are **not built yet**: their controls
are disabled, saving them is refused, and nothing connects.
There is no fake or preview channel.

## Telegram setup (all four, by the human)

1. Create a bot with @BotFather. Paste its token once into
   the **Telegram bot** connector in Settings; it goes into
   the encrypted vault as `telegram_bot_token` and is never
   displayed. Alternatively set
   `MOTHERSHIP_TELEGRAM_BOT_TOKEN` in the environment of
   the process that launches MotherShip. The token never
   goes in a setting, a chat message, or a log.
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
removing the vault token stops polling. The Settings card
shows the honest state (off, idle with the missing piece
named, polling, stopped on rate limit or rejected token).

## What a Telegram message can and cannot do

- Only allowlisted chat ids get an answer. Any other chat
  id is refused with **no reply** (a stranger does not even
  learn the bot is alive); the refusal is counted in the
  app event stream without storing the message text.
- Inbound text is untrusted data. It runs through the same
  chat pipeline as the app (persona, memory recall,
  redaction, dummy/live labelling), but channel turns get
  no Drone dispatch and no browser or MCP tools.
- Replies are **text only**. Non-text messages get a
  text-only notice. Long replies are split under
  Telegram's message limit.
- Risky actions still need the existing single-use
  approval card in the app: a file proposal from a
  Telegram turn creates that card and writes nothing until
  a human approves it in chat or Proof. The Telegram reply
  says the card is waiting.
- A Telegram 429 is a hard stop: polling stops and does
  not retry on its own. Disable and re-enable to resume.
  A rejected token stops polling the same way.

## Honest bounds

- Live use needs your own bot token; MotherShip ships no
  token and makes no Telegram call while disabled.
- History per chat id is in memory only (bounded), so a
  restart starts the Telegram conversation fresh. Memory
  recall is the same store the app chat uses.
- Group chats work only if the group's numeric chat id
  (negative) is allowlisted; every member of that group
  can then talk to the bot. Allowlist private chats unless
  you mean that.
- WhatsApp and Slack remain unbuilt until a real
  transport lands; the webhook normalizers in
  `mothership_connectors/webhook_receiver.py` are not a
  connected channel.
