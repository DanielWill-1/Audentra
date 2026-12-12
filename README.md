# Audentra

**Fill in forms by talking.** Pick a form, say or type your answers in your own words, and Audentra turns them into structured fields that you check and save.

**[Try the live demo](https://audentra.onrender.com/demo)** (no sign-up needed). It runs on free hosting that sleeps when idle, so the first visit can take about a minute.

![A voice form with a short message on the left and the filled-in fields on the right](docs/images/voice-form.png)

This is a portfolio project, not a commercial service. Please use made-up details in the demo: every visitor shares the same account.

## What it does

- **Voice and chat filling.** Record or type an answer. The AI fills the matching fields, asks about anything missing, and can read its replies aloud.
- **You stay in control.** Nothing is saved until you review the draft and select Save.
- **Templates.** Build your own forms, share them with other accounts, and collect reviews.
- **Saved forms.** Browse, open, download as JSON, or delete what you saved.
- **Activity log and scheduler.** See your recent changes and plan form-related events.

## How it works

```mermaid
flowchart LR
    B[Browser] -->|pages, audio, chat| D[Django app]
    D -->|speech to text, chat, text to speech| G[Groq]
    D -->|sign-in| A[Supabase Auth]
    D -->|forms and templates| P[(Supabase Postgres)]
```

The browser only talks to Django. API keys and login tokens stay on the server, and Postgres row-level security keeps each account's saved forms separate.

| Part | Built with |
|---|---|
| Web app | Python 3.12, Django 5.2, HTMX, Tailwind CSS |
| Data and sign-in | Supabase (Postgres and Auth) |
| AI | Groq: GPT-OSS 120B for chat, Whisper for speech to text, Orpheus for text to speech |
| Hosting | Render (free plan), Waitress, WhiteNoise |
| Checks | pytest, Ruff, mypy |

## Run it locally

The launcher is a Windows PowerShell script. You need:

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs the right Python version
- [Docker Desktop](https://www.docker.com/products/docker-desktop/), running
- [Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started)

From the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-local.ps1
```

Open <http://127.0.0.1:8000> and select **Try Demo**. Press **Ctrl+C** to stop the server.

The first run takes a few minutes because it downloads everything and sets up a local database. Local data stays on your computer and is separate from the live site. If port 8000 is busy, add `-Port 8001`.

To sign in by hand, use the email and password in `migration/django/.state/local-demo-credentials.txt`. The local password is different from the live one.

### Turn on real AI

Without a key, the app uses canned sample answers. For real ones, create a free key in the [Groq console](https://console.groq.com/keys) and put these lines in `migration/django/.env`:

```ini
GROQ_API_KEY=your-key
P3_SERVICES_ENABLED=true
USE_MOCK_AI=false
SPEECH_BACKEND=groq
TTS_BACKEND=groq
```

Restart the app afterwards. Spoken replies also need you to accept the voice model's terms once, in the [Groq playground](https://console.groq.com/playground?model=canopylabs%2Forpheus-v1-english). Never commit `.env`.

### If something goes wrong

| Problem | Fix |
|---|---|
| "uv is required" or "Supabase CLI is required" | Install it, then open a new terminal |
| Supabase does not start | Start Docker Desktop and wait until it is ready |
| The demo login is rejected | Use the local password from the file above, not the live one |
| Anything else | See the [local runbook](docs/deployment/P10_LOCAL_RUNBOOK.md) |

## Run the checks

```powershell
cd migration\django
$env:UV_PROJECT_ENVIRONMENT = '.venv-p2'
uv run --locked pytest
uv run --locked ruff check .
uv run --locked mypy config apps
```

The tests use an in-memory database and never contact Supabase or Groq.

If you change a dependency in `pyproject.toml`, run `uv lock` and then refresh the file that Render installs from:

```powershell
uv export --locked --no-dev --no-emit-project --format requirements.txt --output-file requirements-render.txt
```

## Deploy it

The [Render guide](docs/deployment/RENDER_DEPLOY_GUIDE.md) covers free hosting, the demo account and the daily AI limits.

## Find your way around

| Path | What is there |
|---|---|
| `migration/django/` | The app: code, templates, static files and tests |
| `supabase/` | Database migrations and access rules |
| `start-local.ps1` | Starts everything locally |
| `render.yaml` | Render hosting setup |
| `docs/` | Guides, plus notes from earlier development |
| `legacy/` | The first version (React and Express), kept for reference and not used |

See [TODO.md](TODO.md) for what is next.

## License

[MIT](LICENSE)
