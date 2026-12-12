# Connecting Facebook Messenger and WhatsApp

One Meta app serves both channels. You need: admin access to a Facebook Page, a Meta developer
account, and a public **HTTPS** URL for the backend (the server's domain from
[DEPLOYMENT.md](DEPLOYMENT.md), or a Cloudflare tunnel for local tests).

Meta changes the dashboard layout often. If a menu name below differs, look for the same idea
(e.g. "Messenger API settings" may be under "Use cases → Engage with customers on Messenger").

## Values that go in `backend/.env`

| Variable | Where it comes from |
|---|---|
| `META_VERIFY_TOKEN` | Any random string you choose; you type the same string in Meta's webhook form |
| `META_APP_SECRET` | App settings → Basic → App secret (used to check webhook signatures) |
| `MESSENGER_PAGE_TOKEN` | Messenger settings → generate a Page access token for your Page |
| `WHATSAPP_TOKEN` | WhatsApp → API setup → access token (temporary 24 h), or a permanent System User token |
| `WHATSAPP_PHONE_NUMBER_ID` | WhatsApp → API setup → "Phone number ID" (not the phone number itself) |

Restart the backend after editing `.env`.

## Messenger

1. **developers.facebook.com → My Apps → your app.** Add the **Messenger** product (or the
   "Engage with customers on Messenger from Meta" use case).
2. **Connect the Page:** in Messenger API settings, add your Facebook Page and **generate a Page
   access token** → `MESSENGER_PAGE_TOKEN`.
3. **Webhook:**
   - Callback URL: `https://<your-domain>/webhooks/messenger`
   - Verify token: the value of `META_VERIFY_TOKEN`
   - Click *Verify and save*. The backend answers Meta's check (`hub.challenge`).
4. **Subscribe the Page** to webhook fields **`messages`** and **`message_echoes`**.
   `message_echoes` lets the system notice when a staff member replies from Meta Business Suite;
   the bot then pauses for that customer.
5. **App secret** → `META_APP_SECRET`, so the backend rejects requests not signed by Meta.
6. **Test:** from a Facebook account that has a role on the app (admin, developer or tester), send
   a message to the Page. The reply should arrive within a few seconds, and the conversation
   appears in the dashboard Inbox.

**Who can use it.** While the app is in **development mode**, only people with a role on the app
can chat with the bot. Add your test customers under *App roles → Roles → Testers* (they must
accept). To serve the public, the app needs **App Review** for `pages_messaging` (privacy policy URL,
screencast of the bot, business verification may be required) and must be switched to **Live**.

**24-hour rule.** The Page may reply freely within 24 hours of the customer's last message. The bot
always replies inside that window. Staff replying to old conversations from the dashboard after
24 hours may be rejected by Meta (the backend logs the error).

## WhatsApp (Cloud API)

1. In the same app, add the **WhatsApp** product. Meta creates a test WhatsApp Business Account
   with a **test phone number**.
2. **API setup** page:
   - Copy the **Phone number ID** → `WHATSAPP_PHONE_NUMBER_ID`.
   - Copy the **temporary access token** → `WHATSAPP_TOKEN`. It expires after 24 hours. For a
     lasting token: Business Settings → System users → add a system user → assign the app and
     the WhatsApp account → generate a token with `whatsapp_business_messaging` and
     `whatsapp_business_management`.
   - Under *To*, add and verify up to **5 recipient numbers** (your phone, testers). The test number
     can only message these.
3. **Configuration → Webhook:**
   - Callback URL: `https://<your-domain>/webhooks/whatsapp`
   - Verify token: `META_VERIFY_TOKEN`
   - Subscribe to the **`messages`** field.
4. **Test:** from a verified phone, send "hi" to the test number on WhatsApp. (The first message in
   a new conversation must come from the customer; the bot can then reply for 24 hours.)

**Going live** needs a real phone number not already used on the normal WhatsApp app, a verified
business, and a display name approval. Conversations are billed by Meta per its WhatsApp pricing;
customer-initiated service conversations have a free allowance.

## Checklist when it doesn't work

| Symptom | Check |
|---|---|
| "Callback URL couldn't be validated" | URL is HTTPS and reachable from the internet; `META_VERIFY_TOKEN` matches exactly; `curl "https://<domain>/webhooks/messenger?hub.mode=subscribe&hub.verify_token=<token>&hub.challenge=1"` returns `1` |
| Webhook arrives but no reply | Backend log: `MESSENGER_PAGE_TOKEN not set` or `messenger send failed 4xx`; token expired or wrong Page |
| 403 "bad signature" in logs | `META_APP_SECRET` doesn't belong to this app |
| Message appears in dashboard but status "needs human" | The AI failed (check `ANTHROPIC_API_KEY`) or a staff member took over |
| Customer isn't getting replies but you are | They have no role on the app (development mode) |
| WhatsApp error 131030 | Recipient number not in the test number's allowed list |
