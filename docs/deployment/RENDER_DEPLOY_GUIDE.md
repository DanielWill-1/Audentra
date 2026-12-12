# Deploy the Audentra demo on Render

This puts the portfolio demo online for free: Render runs the app, Supabase stores the data, and Groq handles chat and voice. Setup takes about 15 minutes. [`render.yaml`](../../render.yaml) holds the build and start commands.

## Demo account

| | |
|---|---|
| Email | `demo@voiceform.local` |
| Password | `Audentra-Demo-2026` |

This login is **public on purpose** and already exists in the hosted Supabase project, with a "Demo patient intake" template. Everyone who uses it shares the same saved forms and the same daily limits, so enter fictional data only.

Anyone signed in can change the password. To restore the password and the template, run this from `migration/django`:

```powershell
$env:UV_PROJECT_ENVIRONMENT = '.venv-p2'
uv run --locked python scripts/setup_render_demo.py --hosted
```

It needs `SUPABASE_TEST_ADMIN_KEY` in your private `.env`. Keep that key off Render; the app doesn't use it. Saved forms are not removed; delete those in the app.

## Before you start

1. **Accept Groq's voice terms.** Open the [Orpheus playground](https://console.groq.com/playground?model=canopylabs%2Forpheus-v1-english) with the Groq account that owns your API key and accept the terms. Until then spoken replies fail, while chat and transcription still work.
2. **Check that Supabase is running.** Free projects pause after about a week without use. Resume yours from the Supabase dashboard.
3. **Push your changes to `main`.** Render deploys from GitHub.

## Deploy

1. Generate a secret key and copy the output. Don't use Render's own generator; its values are shorter than the 50 characters this app requires.

   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(64))"
   ```

2. In the [Render Dashboard](https://dashboard.render.com), choose **New > Blueprint** and connect this GitHub repository. Render finds `render.yaml`.
3. Fill in the values it asks for. Copy all except the first from your private `migration/django/.env`:

   | Variable | Value |
   |---|---|
   | `DJANGO_SECRET_KEY` | The key from step 1 |
   | `DJANGO_DATABASE_URL` | Same name in `.env`; must contain `pooler.supabase.com` |
   | `DJANGO_SUPABASE_DATABASE_URL` | Same name in `.env`; must contain `pooler.supabase.com` |
   | `SUPABASE_URL` | Same name in `.env` |
   | `SUPABASE_PUBLISHABLE_KEY` | Same name in `.env`; starts with `sb_publishable_` |
   | `GROQ_API_KEY` | Same name in `.env` |

4. Create the Blueprint and wait for the service to show **Live**.

You don't need to set the site address. The app reads it from Render.

## Check that it works

1. Open `https://<your-service>.onrender.com/readyz`. It should show `"status": "ok"`.
2. Sign in with the demo account.
3. Open the "Demo patient intake" template in AI voice fill and accept cloud AI processing.
4. Type "The patient is Ana Rivera, here for a checkup". The name and reason should fill in.
5. Record a short message, then choose **Speak response**.
6. Save the form and check that it appears in Activity Log.

## Daily limits

Limits count requests per UTC day. They are stored in the database, so they survive restarts and sleep.

| Feature | Per account | Whole site | Variables |
|---|---:|---:|---|
| Chat | 30 | 120 | `DEMO_CHAT_PER_USER`, `DEMO_CHAT_PER_SITE` |
| Transcription | 20 | 150 | `DEMO_STT_PER_USER`, `DEMO_STT_PER_SITE` |
| Spoken replies | 15 | 60 | `DEMO_TTS_PER_USER`, `DEMO_TTS_PER_SITE` |

A long spoken reply uses several requests, because Groq accepts 200 characters at a time. Each account is also limited to 30 AI requests per minute, and recordings to 5 MB.

Sign-up is open, so the whole-site limits are what protect your Groq quota. To change a limit, add its variable under **Environment** in Render. Groq may still refuse requests sooner, because it also limits tokens; compare with [your Groq limits](https://console.groq.com/settings/limits).

**Turn all AI off:** set `P3_SERVICES_ENABLED` to `false`. The rest of the app keeps working, and the chat form falls back to canned sample answers.

## What to expect on the free plan

- The site sleeps after 15 minutes without visitors. The next visit can take about a minute to load, so open it before you show it to someone.
- Render's sleep doesn't affect Supabase's pause. If `/readyz` fails after a quiet week, resume the Supabase project.

## If something fails

| What you see | Fix |
|---|---|
| Build fails with a setting name | That variable is missing or invalid under **Environment** |
| Log shows `missing_or_too_short` or rejects `DJANGO_SECRET_KEY` | Use a key of 50 characters or more from step 1 |
| `failed to resolve host` or `Network is unreachable` for a database | The URL uses `db.<project>.supabase.co`; use the pooler address |
| `/readyz` fails but `/livez` works | Supabase is paused, or a database password is wrong |
| "The response is too long or cannot be spoken by this voice" | Accept the Orpheus terms (see "Before you start") |
| "Speech provider authentication failed" | The Groq key was revoked or mistyped |
| "has reached today's ... limit" | The daily limit is working; wait for midnight UTC or raise it |
| The demo login is rejected | Run the reset command above |
