# Amplify deployment preparation

This branch fixes the missing npm manifest by providing a real static landing-page build. It does not run Python inside Amplify. The existing FastAPI application serves the assistant, admin portal, authentication cookies, REST API and WebSockets on a separate HTTPS backend origin.

## Staging
1. Host the existing backend on a WebSocket-capable Python host using the existing Procfile entry point: uvicorn app.main:app --host 0.0.0.0 --port 8000. Use isolated staging database and credentials.
2. Set PHARMACY_BACKEND_URL to that HTTPS origin in the staging build environment. Never put API keys in the frontend build.
3. Run npm install and npm run build. The generated dist/index.html links to the backend assistant and admin routes; only dist should be published.
4. Configure the Amplify environment to run npm run build and publish dist. amplify.yml is supplied for conventional Amplify Hosting; confirm the Gen 3 deployment configuration supports or mirrors these settings before deploying.
5. Verify landing page, admin authentication, chat, voice WebSockets, and backend health using staging data.

The admin and assistant remain on the backend origin intentionally to preserve same-origin authentication and WebSocket behavior. This is not a full frontend migration. Do not publish the repository root or the tracked checkpoints database. Do not merge or deploy production without explicit approval.
