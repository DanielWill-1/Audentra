# Handoff: demo launch, 13 December 2026

The app is live at <https://audentra.onrender.com>. This covers the launch, the speed and interface work that followed, and what is left.

## What changed

**Simpler stack**
- Removed Google sign-in and Google speech. Supabase handles sign-in; Groq handles chat, speech to text and text to speech.
- Deleted the leaked `service-account.json` and the database backups. They remain in git history; the owner revoked the key and accepted that.

**Live site**
- Added the Render setup, daily AI limits (per account and whole site), and a public demo account.
- Applied the missing migrations to hosted Supabase and repaired its migration history, so `supabase db push` reports it is up to date.
- Startup no longer fails when local HTTP addresses are copied into `DJANGO_CSRF_TRUSTED_ORIGINS`.

**Speed**

Pages were slow because each one opened new database connections to Tokyo and repeated its setup for every small query. Now the app:
- keeps a small pool of database connections open
- runs a page's reads in one transaction, with one setup statement instead of four (`shared_rls_reads` in `apps/db/rls.py`)
- skips queries whose results the page doesn't show
- reuses its connection to Supabase Auth, and trusts a verified login for 60 seconds

Median times with the Render settings and the hosted database, measured from the owner's PC:

| Page | Before | After |
|---|---:|---:|
| Dashboard | 6.8 s | 1.4 s |
| Templates | 6.8 s | 1.6 s |
| Voice form | 4.4 s | 0.8 s |
| Saved forms | 2.9 s | 0.9 s |
| Activity log | 3.4 s | 1.2 s |

The live site has not been measured with these changes. Before them, its dashboard took 4.0 s.

**Interface**
- "Try Demo" now explains the shared account and signs in with one click. It used to lead to an empty login form.
- A banner marks the shared demo account inside the app, and its password can't be changed there.
- Templates say who can see them, and ones you can't edit no longer show Edit and Delete.
- A progress bar appears as soon as you click. Stop and Transcribe appear only when they can be used.
- The local launcher accepts any install of the Supabase CLI, not only the npm one.
- Phones have a sign-out button. Settings links to Change password.
- Rewrote leftover developer wording.

**Bugs fixed**
- Retrying a form save no longer reports a false conflict.
- Activity Log shows UTC times, matching its filters.
- If the AI fails while JavaScript is off, the draft stays on screen.
- The check that blocks database queries without a signed-in user only covered one server thread. It now covers all of them. Database access rules were enforced throughout.

## How it was checked

- 192 tests pass; Ruff and mypy are clean.
- The Render build and start commands ran in a 512 MB Linux container against the hosted database: every page loaded, using about 150 MB.
- A browser run covered the demo, recording controls, a real AI reply, templates, settings, and the phone menu.
- On the local database, a second account could not see the first account's saved forms.

Not checked: a real microphone, or a real phone.

## Good to know

- **60-second login trust:** signing out in the app takes effect at once. A session ended elsewhere, such as in the Supabase dashboard, can keep working for up to a minute. File operations always recheck. To turn this off, set `AUTH_VERIFY_CACHE_SECONDS` to `0` in `config/settings/render.py`.
- **Dependencies:** Render installs from `requirements-render.txt`, not `uv.lock`. The README has the command to refresh it, and a test fails if they differ.
- **Render service:** it was created by hand, so `render.yaml` doesn't control it. Its settings live in the Render dashboard.

## Owner follow-ups

- [ ] Remove `SUPABASE_TEST_ADMIN_KEY` from Render if it is there. The app doesn't use it.
- [ ] Confirm that the Groq key replaced during this work is revoked.
- [ ] Hide or delete the test templates "tstttt" and "testing" on the live site.

Next up is the guest mode in [TODO.md](../../TODO.md).
