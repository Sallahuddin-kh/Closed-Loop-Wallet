"""
Django management command to test if a Clerk organization exists.

Usage:
  python manage.py test_clerk_org --organization-id=<org_id>
  python manage.py test_clerk_org -o <org_id>
"""

import json

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Test if a Clerk organization exists for the given organization_id."

    def add_arguments(self, parser):
        parser.add_argument(
            "-o",
            "--organization-id",
            dest="organization_id",
            type=str,
            required=True,
            help="Clerk organization_id to verify (e.g. org_xxx).",
        )
        parser.add_argument(
            "--verbose",
            action="store_true",
            help="Show full Clerk response for debugging.",
        )

    def handle(self, *args, **options):
        org_id = options["organization_id"]
        verbose = options["verbose"]

        self.stdout.write(self.style.SUCCESS("\n=== Clerk Organization Existence Test ===\n"))

        # Ensure Clerk secret key is configured
        clerk_secret_key = getattr(settings, "CLERK_SECRET_KEY", None)
        if not clerk_secret_key:
            raise CommandError("CLERK_SECRET_KEY is not set in settings/.env.")

        self.stdout.write(f"Checking organization_id: {org_id}")

        url = f"https://api.clerk.com/v1/organizations/{org_id}"
        headers = {
            "Authorization": f"Bearer {clerk_secret_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            response = requests.get(url, headers=headers, timeout=10)
        except requests.exceptions.RequestException as e:
            raise CommandError(f"Request to Clerk failed: {e}")

        status = response.status_code

        # 200 means org exists
        if status == 200:
            self.stdout.write(self.style.SUCCESS("✓ Organization exists in Clerk."))
            if verbose:
                try:
                    data = response.json()
                    pretty = json.dumps(data, indent=2)
                    self.stdout.write("Organization details:\n" + pretty)
                except ValueError:
                    self.stdout.write("Raw response:\n" + response.text)
        elif status == 404:
            self.stdout.write(self.style.ERROR("✗ Organization does NOT exist (404 from Clerk)."))
            if verbose:
                self.stdout.write("Raw response:\n" + response.text)
        else:
            # Other status codes: show details for debugging
            self.stdout.write(
                self.style.ERROR(f"✗ Unexpected status code from Clerk: {status}")
            )
            try:
                data = response.json()
                pretty = json.dumps(data, indent=2)
                self.stdout.write("Response body:\n" + pretty)
            except ValueError:
                self.stdout.write("Raw response:\n" + response.text)

        self.stdout.write("")  # final newline

