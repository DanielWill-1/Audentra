# To do

## Next: a real guest mode

**Today:** "Try Demo" is really a sign-in button. It signs every visitor in to one shared account (`demo@voiceform.local`), so visitors can see, change and delete each other's saved forms. The demo page and a banner say so, but it is a stopgap.

**Goal:** "Try Demo" opens a guest workspace with no account. What the guest saves stays in their own browser.

- [ ] Open the voice page without signing in, using a built-in sample template.
- [ ] Save drafts and filled forms in the browser (`localStorage`, or IndexedDB if they get large). Keep recordings out of it.
- [ ] Show a guest's saved forms from the browser, with download and delete.
- [ ] Say clearly that clearing browser data deletes everything, and add a "Clear my data" button.
- [ ] Let guests use the AI safely. Chat and voice currently require a signed-in account, and the daily limits count per account. Guests need their own limit, such as a signed guest cookie plus a limit per IP address, and must still count toward the whole-site limit.
- [ ] Hide or explain what guests can't use: sharing, reviews, scheduler and activity log.
- [ ] Offer to copy guest forms into a new account after sign-up.
- [ ] Remove the shared demo account, its banner and `setup_render_demo.py`.

## Then: private templates

**Today:** new templates are visible to everyone signed in. An owner can already hide one, but only through "Make hidden" in its **...** menu or the Visibility field, which is easy to miss.

- [ ] Make new templates private by default.
- [ ] Add a clear Private / Public switch on each template card.
- [ ] Show a Private or Public badge on every template, including on the dashboard and the "Fill a form" page.
- [ ] Ask for confirmation before making a template public.
- [ ] Test that a private template can't be opened by another account, even with its direct link.

## Small things

- [ ] Hide or delete the test templates "tstttt" and "testing" on the live site. They are marked visible, so every visitor sees them.
- [ ] Make the site match the MIT license. The home page says "Apache 2.0 / MIT" and `/open` shows the Apache 2.0 text.
- [ ] Dashboard settings (language, sensitivity, response pace, industry) are saved in the browser but change nothing. Connect them or remove them.
- [ ] Help Center shows invented ratings, view counts and dates. Replace them with real content or remove them.
- [ ] Try recording on a real phone.
- [ ] `migration/django/README.md` and the older files in `docs/` still describe the old migration work. Trim them.
