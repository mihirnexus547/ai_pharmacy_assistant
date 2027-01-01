# PharmAssist on Render

Use the existing web service. Install dependencies with `pip install -r requirements.txt` and keep the current start command from the Procfile. Set the web service health check path to `/health`. The endpoint checks database connectivity and returns 503 if unavailable.

## Version 2 customer and staff workflows

1. Customers open `/assistant`, choose **Sign in → Create an account**, and use a username and password of at least ten characters. Orders, messages and photos are scoped to a server-generated account identifier. An account can sign in from a second browser. Usernames do not prove ownership of contact numbers. **My orders** lists up to 100 reservations for the account and supports cancellation of its own reserved items. Previous device-only profiles are not automatically attached, even if a name or number matches. Existing records remain in the database. Staff can assist with earlier reservations.
2. Staff open `/admin` with the configured non-default staff credentials. **Analytics & demand** shows 28 days of totals in India time. Only collected order lines count towards demand, grouped by reservation date because there is no pickup timestamp. Next week's estimate is a rounded-up weighted average of four seven-day totals (40/30/20/10 percent, newest first). The gap is the amount above current stock. No collections give no estimate. Limited data, incomplete current weeks, stockouts and demo orders affect estimates. This feature never reorders stock.
3. Under **Medicine library**, enter a medicine name and a source with revision date. Upload an independently reviewed UTF-8 text or Markdown factsheet using the downloadable template. Limits are 32 KiB, 12,000 characters in total and 4,000 per section. Check review confirmation before publishing. Documents are stored in PostgreSQL. Indexing sends section text to Gemini when configured. A failed embedding call leaves name and lexical search available. Re-publish with Replace to re-index. Remove an upload to restore any bundled version. A document does not change stock. Only the Indications & Uses section enters indication search. The search combines BM25 and cosine ranks with reciprocal rank fusion and term coverage. Source labels identify matches. Clinical review of the bundled materials is still required.
4. In **Pharmacist chat**, the customer submits a message directly to staff. **Pharmacist inbox** shows the queue. Accept, reply, then close. Customer and staff screens poll every six seconds when visible. The queue is separate from AI chat and has no guaranteed response time. A signed-in staff operator must be present. The worker expires requests and their messages after seven inactive days.
5. Staff review the original photo and the extracted lines in **Prescription Reviews**. Catalog candidates, duplicates and missing fields are prompts for manual review. Correct or remove lines and resolve unclear flags before verifying. No automatic dispensing or cart changes occur.

## Mobile verification for web customers

To enable SMS sign-in, create a [Twilio Verify service](https://www.twilio.com/docs/verify/api/verification) that can deliver SMS to India. Check delivery permissions and spending controls in Twilio. In the Render web service, open **Environment** and set all three secrets together, then choose **Save and deploy**.

| Variable | Value |
| --- | --- |
| `TWILIO_ACCOUNT_SID` | Twilio account SID starting with AC |
| `TWILIO_AUTH_TOKEN` | Auth token for the same account, also used by the voice webhook |
| `TWILIO_VERIFY_SERVICE_SID` | Verify service SID starting with VA |

Keep the values out of source control, chat and client code. Until all three values are present, unenrolled customers can still use passwords. After deployment, `GET /api/account` should report `otp_enabled` as true. This checks configuration presence only. Test actual delivery using a consenting test number before inviting customers. Invalid credentials or delivery failures can prevent sign-in. Enrolled customers always require SMS, including if configuration is later removed. There is no self-service phone change or account recovery. Arrange a support process for lost numbers before rollout.

With verification enabled, new customers supply an Indian mobile number at registration. Existing customers sign in again with their password and link a number once. Subsequent sign-ins send a code to that saved number. Only one account may use each number. Web checkout uses the verified number automatically. This does not attach past orders by phone number, change staff authentication or add SMS authentication to telephone calls.

The login and registration responses may request `step=phone` (submit credentials again with `phone`) or `step=otp` (display the masked destination). Keep the HttpOnly challenge cookie and send the code as a string to `POST /api/account/otp/verify` using `{"code":"…"}`. To resend, post `{}` to `/api/account/otp/resend`. Each challenge allows five attempts in five minutes, with a 60-second resend delay. Resending preserves the deadline and attempt count. Twilio manages the codes. The database stores the number, a challenge token digest and temporary account details, including a password hash for pending signups. Expired challenges are swept by the notification worker. Permanent number bindings are in `verified_mobiles`. Protect database backups accordingly.

## Authentication and APIs

The account endpoints are `POST /api/account/register`, `POST /api/account/login`, `GET /api/account` and `POST /api/account/logout`. Keep the HttpOnly cookie across requests. The legacy session name and X-Profile header grant no permissions. Chat and browser audio require this cookie. Customer sessions last 24 hours and staff sessions last 30 minutes. Logout revokes the server session. Rate limits are per process. The single staff account is shared, so individual staff roles, account recovery and external auditing remain future work.

The browser consumes newline-delimited JSON at `POST /chat/stream` using the same body as `POST /chat`. Append delta text, discard the draft on reset and replace it with the final response. Transactional turns and cart tool results wait for validation. Direct policy answers bypass the model. Short stock, price and greeting requests prioritize Groq if both providers are configured. Other model requests use the Gemini-first fallback chain. The active model context is capped at eight recent turns with a budget for previous messages. Clear chat removes the account's assistant checkpoints via `DELETE /api/account/memory`. It does not remove pharmacist messages or reservations. Assistant checkpoints otherwise persist. The worker removes expired login sessions and operational timing samples older than 35 days.

## Data and rollout

- Back up the current pharmacy database before release. Keep `DATABASE_URL` pointed at the existing persistent database. PostgreSQL is recommended. The default local SQLite file will not survive a redeploy on an ephemeral filesystem.
- Startup creates missing tables without replacing existing columns. New tables include customer_accounts, login_sessions, medicine_documents, pharmacist_requests, pharmacist_messages and operations_activity. Existing staff sessions must sign in again. Demo seeding remains disabled on Render.
- PostgreSQL uses a separate LangGraph checkpoint pool in the same database. Include all tables in backups. Local SQLite development uses `data/checkpoints.db`.
- Use HTTPS and set `DEBUG=false`. Restrict staff access to the admin site. The existing admin account can read all pending photos. The app does not provide individual pharmacist roles. Treat checkout numbers collected before SMS enrollment as unverified. Before processing real health information, review access, retention, backups, provider terms, webhook authentication and abuse controls with the operator.
- Roll back by restoring the previous application version. Leave the new tables in place. Old versions will ignore them. Review pending photos before rollback because the old version has no expiry worker.

## Voice and text

Keep the existing LLM credentials and `DEEPGRAM_API_KEY`, `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`. Confirm account access to Nova-3, Eleven Flash v2.5 and Eleven v3. The assistant supports automatic language selection and explicit English, Hindi, Gujarati, Marathi and Hinglish. The browser controls remain in English. Text clients can send `language` as `auto`, `en`, `hi`, `gu`, `mr` or `hinglish`. Mixed speech uses multilingual recognition.

Configure the account’s `TWILIO_AUTH_TOKEN` in Render to enable signature verification for the voice webhook and media socket. Without that secret telephone requests are rejected. Browser voice does not require it. Keep the existing Twilio POST webhook at `/twilio/inbound`. Calls use multilingual recognition. Registered callers use their calling number for checkout. Press 2 to hear the cart and total. After playback, press 1 within two minutes to reserve or 0 to go back. A changed cart requires another review. Browser checkout uses the Cart confirmation button. The basket has one reference and a separate legacy order ID per product. The website collects no payment. Order-status replies use the saved cart and the latest web receipt on this account. Only checkouts created after the web receipt table was introduced can be linked to a profile.

## Prescription photos

Uploads are disabled by default. To enable them after privacy review, set `PRESCRIPTION_UPLOADS=true`, `GEMINI_API_KEY`, `ADMIN_USERNAME` and a unique strong `ADMIN_PASSWORD`. The optional `PRESCRIPTION_MODEL` defaults to `gemini-3.5-flash-lite`. Use a model supporting images and structured JSON output.

The customer consents before a sanitized photo is sent to Google Gemini. Accepted formats are JPEG, PNG and WebP, up to 5 MB and 16 megapixels. The pharmacy database retains the sanitized image until staff verify or reject the reading under **Admin → Prescription reviews**. The first sweep at or after seven days deletes each submission. Customers can delete them sooner. Provider and backup retention are separate. A review verifies transcription only. It never generates a reservation or authorizes dispensing.

## Refill and stock alerts

In **Medicines**, choose **Remind me** for a one-time or recurring refill reminder. Choose **Notify me** on a sold-out product for a one-time restock alert. Both are opt-in and shown in **Alerts**. The browser checks for updates every 30 seconds while visible.

A background task polls once per minute while the web process runs. An overdue recurring reminder fires once on restart and advances to the next scheduled date. The worker checks current availability, so a brief restock between checks can be missed. On the free plan nothing runs during sleep. Alerts, push retries and photo expiry resume automatically on wake. This setup uses no cron job or separate worker. Reminders may arrive late.

Optional Web Push requires HTTPS, browser permission and a stable VAPID key pair. Store the following as Render environment variables. Keep the private key out of version control.

| Variable | Value |
|---|---|
| `VAPID_PUBLIC_KEY` | URL-safe base64, unpadded, uncompressed P-256 public key |
| `VAPID_PRIVATE_KEY` | URL-safe base64, unpadded, 32-byte private key |
| `VAPID_SUBJECT` | HTTPS service origin or operator mailto URI |

Use **Alerts → Enable browser push** on each device. Notifications contain a generic message. Detailed information stays in the app. In-app alerts work without push configuration. Push endpoints are restricted to Google FCM, Mozilla and Apple. No SMS or email is sent.

## Verification

Run `python tests/shop_flows.py` in the project environment. It uses an isolated SQLite database and mocks provider responses. After deploying to staging, check `/health`, then test a voice call in each target language, a multi-item reservation, a synthetic prescription and a real opt-in push subscription. Confirm the stock count and admin review history before promoting to live traffic.
