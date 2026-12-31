# PharmAssist on Render

Use the existing web service. Install dependencies with `pip install -r requirements.txt` and keep the current start command from the Procfile. Set the web service health check path to `/health`. The endpoint checks database connectivity and returns 503 if unavailable.

## Data and rollout

- Back up the current pharmacy database before release. Keep `DATABASE_URL` pointed at the existing persistent database. PostgreSQL is recommended. The default local SQLite file will not survive a redeploy on an ephemeral filesystem.
- Startup uses SQLAlchemy to create six additional tables, `shopping_carts`, `basket_lines`, `web_receipts`, `medicine_alerts`, `push_devices` and `prescription_reviews`. It needs table creation privileges. No existing columns are replaced. Demo seeding is disabled when Render sets `RENDER`.
- With PostgreSQL, LangGraph creates its checkpoint tables and indexes on startup using the same database and its own small connection pool. Include these tables in future backups. Local SQLite development uses `data/checkpoints.db`. No old SQLite chat history is imported. Browser profiles now use a random HttpOnly device cookie plus session name. Existing named chat histories are not automatically attached to new profiles. Returning users should use the same browser and session name. Clearing cookies loses profile access. This is a device profile, not verified patient identity.
- Use HTTPS and set `DEBUG=false`. Restrict staff access to the admin site. The existing admin account can read all pending photos. The app does not provide individual pharmacist roles or verify phone ownership. Before processing real health information, review access, retention, backups, provider terms, webhook authentication and abuse controls with the operator.
- Roll back by restoring the previous application version. Leave the new tables in place. Old versions will ignore them. Review pending photos before rollback because the old version has no expiry worker.

## Voice and text

Keep the existing LLM credentials and `DEEPGRAM_API_KEY`, `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`. Confirm account access to Nova-3, Eleven Flash v2.5 and Eleven v3. The assistant supports automatic language selection and explicit English, Hindi, Gujarati, Marathi and Hinglish. The browser controls remain in English. Text clients can send `language` as `auto`, `en`, `hi`, `gu`, `mr` or `hinglish`. Mixed speech uses multilingual recognition.

Keep the existing Twilio POST webhook at `/twilio/inbound`. Calls use multilingual recognition. Registered callers use their calling number for checkout. Press 2 to hear the cart and total. After playback, press 1 within two minutes to reserve or 0 to go back. A changed cart requires another review. Browser checkout uses the Cart confirmation button. The basket has one reference and a separate legacy order ID per product. The website collects no payment. Order-status replies use the saved cart and the latest web receipt on this device profile. Only checkouts created after the web receipt table was introduced can be linked to a profile.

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
