# Deploy the Audentra demo on Render

This puts the portfolio demo online for free: Render runs the app, Supabase stores the data, and Groq handles chat and voice. Setup takes about 15 minutes. [`render.yaml`](../../render.yaml) holds the build and start commands.

## Demo account

| | |
|---|---|
| Email | `demo@voiceform.local` |
| Password | `Audentra-Demo-2026` |

This login is **public on purpose** and already exists in the hosted Supabase project, with a "Demo patient intake" template. Everyone who uses it shares the same saved forms and the same daily limits, so enter fictional data only.

It works **only on the hosted site**. The local app (`start-local.ps1`) has its own database and its own password for the same email, saved in `migration/django/.state/local-demo-credentials.txt`.

Visitors don't need to type it: **Try Demo** on the site signs them in. To hide that button, set `DEMO_LOGIN_PASSWORD` to an empty value in Render.

The app blocks password changes for this account, but visitors can still edit or delete its template and forms. To restore the password and the template, run this from the repository root:

```powershell
cd migration\django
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

## If you already have a Render service

`render.yaml` applies only to services created as a Blueprint. For one you created by hand, open it in Render, go to **Environment**, and set these yourself:

| Variable | Value |
|---|---|
| `DJANGO_DATABASE_URL` | Same name in `.env`; must contain `pooler.supabase.com` |
| `DJANGO_SUPABASE_DATABASE_URL` | Same name in `.env`; must contain `pooler.supabase.com` |
| `GROQ_API_KEY` | Same name in `.env` |
| `P3_SERVICES_ENABLED` | `true` |
| `USE_MOCK_AI` | `false` |
| `SPEECH_BACKEND` | `groq` |
| `TTS_BACKEND` | `groq` |

To copy a value without displaying it, run this from the repository root and change the name as needed:

```powershell
((Select-String -Path migration\django\.env -Pattern '^DJANGO_DATABASE_URL=').Line -split '=', 2)[1].Trim('"', "'", ' ') | Set-Clipboard
```

Then save and redeploy. Compare the service's build command with `render.yaml` too, because the daily limits need its `migrate` step on a new database.

## Check that it works

1. Open `https://<your-service>.onrender.com/readyz`. It should show `"status": "ok"`.
2. Select **Try Demo**, then **Open the demo**.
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
- Pages with saved data take longer than public pages, because each one waits on the database. Keep the Render service close to it: the Supabase project is in Tokyo and Singapore is Render's nearest region. Render can't move an existing service, so changing region means creating a new one.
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
| Pages load but signing in gives a 500 | The database is unreachable; check `/readyz` and the two rows above |
| The demo login is rejected on the hosted site | Run the reset command above |
| The demo login is rejected locally | Use the local password (see "Demo account") |
