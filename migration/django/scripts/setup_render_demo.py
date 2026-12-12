"""Create or reset the public demo account in the hosted Supabase project.

Reads the private migration/django/.env. Safe to run again: it restores the published
password and the sample template, and leaves every other account alone.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
import psycopg
from dotenv import load_dotenv
from p10_local_supabase import DEMO_EMAIL, DEMO_FIELDS, DEMO_TEMPLATE_ID
from psycopg.types.json import Jsonb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config.demo import PUBLIC_DEMO_PASSWORD as DEMO_PASSWORD  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hosted",
        action="store_true",
        required=True,
        help="confirm that this changes the hosted Supabase project in .env",
    )
    parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    publishable_key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
    admin_key = os.getenv("SUPABASE_TEST_ADMIN_KEY", "")
    database_url = os.getenv("DJANGO_SUPABASE_DATABASE_URL", "")
    if not (url.startswith("https://") and publishable_key and admin_key and database_url):
        print(json.dumps({"ok": False, "failure": "hosted_settings_missing_from_env"}))
        return 2

    account = {
        "email": DEMO_EMAIL,
        "password": DEMO_PASSWORD,
        "email_confirm": True,
        "user_metadata": {"first_name": "VoiceForm", "last_name": "Demo"},
    }
    try:
        with httpx.Client(base_url=f"{url}/auth/v1", timeout=30) as auth:
            admin = {"apikey": admin_key}
            response = auth.post("/admin/users", headers=admin, json=account)
            created = response.is_success
            if not created:
                if response.json().get("error_code") != "email_exists":
                    response.raise_for_status()
                user_id = ""
                page = 1
                while not user_id:
                    listing = auth.get(
                        "/admin/users", headers=admin, params={"page": page, "per_page": 200}
                    )
                    users = listing.raise_for_status().json()["users"]
                    if not users:
                        raise LookupError("demo account not found")
                    user_id = next((u["id"] for u in users if u["email"] == DEMO_EMAIL), "")
                    page += 1
                auth.put(
                    f"/admin/users/{user_id}", headers=admin, json=account
                ).raise_for_status()
            signed_in = auth.post(
                "/token",
                params={"grant_type": "password"},
                headers={"apikey": publishable_key},
                json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD},
            )
            user_id = signed_in.raise_for_status().json()["user"]["id"]

        # Write the template as the demo user, so row-level security still applies.
        with psycopg.connect(database_url, connect_timeout=30, prepare_threshold=None) as data:
            data.execute("SET LOCAL ROLE authenticated")
            data.execute(
                "SELECT set_config('request.jwt.claim.sub', %s, true),"
                " set_config('request.jwt.claims', %s, true)",
                [user_id, json.dumps({"sub": user_id, "role": "authenticated"})],
            )
            data.execute(
                """
                INSERT INTO public.templates
                    (id, name, category, description, form_data, visibility, created_by)
                VALUES (%s, %s, 'healthcare', %s, %s, 'visible', %s)
                ON CONFLICT (id) DO UPDATE SET
                    name = EXCLUDED.name,
                    category = EXCLUDED.category,
                    description = EXCLUDED.description,
                    form_data = EXCLUDED.form_data,
                    visibility = EXCLUDED.visibility
                """,
                [
                    DEMO_TEMPLATE_ID,
                    "Demo patient intake",
                    "Synthetic example. Use fictional values only.",
                    Jsonb({"fields": DEMO_FIELDS}),
                    user_id,
                ],
            )
    except (httpx.HTTPError, psycopg.Error, LookupError, KeyError, ValueError) as error:
        # Provider messages can contain connection details, so report only the kind.
        status = getattr(getattr(error, "response", None), "status_code", None)
        print(json.dumps({"ok": False, "failure": type(error).__name__, "status": status}))
        return 2
    print(json.dumps({"ok": True, "account": "created" if created else "reset"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
