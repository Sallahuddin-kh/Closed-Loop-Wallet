"""
Django management command to test the full flow via HTTP APIs (using requests).
Shows a menu to pick a flow; takes user inputs from the command prompt.

Usage:
  python manage.py test_flow_api
  python manage.py test_flow_api --base-url http://127.0.0.1:8006
  python manage.py test_flow_api --flow 1   # run flow 1 directly (no menu)
  python manage.py test_flow_api --flow 2   # run flow 2 directly (no menu)
  python manage.py test_flow_api --flow 3   # run flow 3 directly (no menu)
  python manage.py test_flow_api --flow 4   # run flow 4 directly (no menu)
"""
import requests
from django.core.management.base import BaseCommand


def get_input(prompt, default=None, required=True):
    """Read a line from stdin; use default if provided and user hits Enter."""
    while True:
        if default is not None:
            full_prompt = f"{prompt} [{default}]: "
        else:
            full_prompt = f"{prompt}: "
        value = input(full_prompt).strip()
        if value:
            return value
        if default is not None:
            return default
        if not required:
            return ""
        print("This field is required.")


class Command(BaseCommand):
    help = (
        "Test flows via APIs (menu: signup+wallet, onramp, internal transfer, offramp). "
        "Prompts for credentials and parameters; uses requests to call the backend."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--base-url",
            type=str,
            default="http://127.0.0.1:8006",
            help="Base URL of the API (default: http://127.0.0.1:8006)",
        )
        parser.add_argument(
            "--flow",
            type=str,
            choices=["1", "2", "3", "4"],
            default=None,
            help="Run flow directly without menu: 1 = Signup + Wallet, 2 = Onramp, 3 = Internal transfer, 4 = Offramp",
        )
        parser.add_argument(
            "--no-input",
            action="store_true",
            help="Skip interactive prompts (only valid with --flow for scripting)",
        )

    def handle(self, *args, **options):
        base_url = options["base_url"].rstrip("/")
        flow = options["flow"]
        no_input = options["no_input"]

        self.stdout.write(self.style.SUCCESS(f"\n--- Testing flow via APIs (base URL: {base_url}) ---\n"))

        if flow:
            # Run selected flow directly
            if flow == "1":
                self._run_create_user_and_wallet(base_url, no_input)
            elif flow == "2":
                self._run_onramp_transaction(base_url, no_input)
            elif flow == "3":
                self._run_internal_transfer(base_url, no_input)
            elif flow == "4":
                self._run_offramp_transfer(base_url, no_input)
        else:
            # Show menu and run chosen flow
            choice = self._show_menu()
            if choice == "1":
                self._run_create_user_and_wallet(base_url, no_input=False)
            elif choice == "2":
                self._run_onramp_transaction(base_url, no_input=False)
            elif choice == "3":
                self._run_internal_transfer(base_url, no_input=False)
            elif choice == "4":
                self._run_offramp_transfer(base_url, no_input=False)
            else:
                self.stdout.write("Exiting.")

        self.stdout.write(self.style.SUCCESS("\n--- Done ---\n"))

    def _show_menu(self):
        """Display flow menu and return user choice."""
        self.stdout.write("")
        self.stdout.write("  1. Create User Account (signup + create wallet)")
        self.stdout.write("  2. Onramp transaction (admin login + credit wallet)")
        self.stdout.write("  3. Internal transfer (sign in + transfer to your wallet)")
        self.stdout.write("  4. Offramp transaction (sign in + withdraw to offramp pool)")
        self.stdout.write("  0. Exit")
        self.stdout.write("")
        return get_input("Select flow (0/1/2/3/4)", default="1", required=False) or "0"

    def _run_create_user_and_wallet(self, base_url, no_input):
        """Flow 1: Create user account (signup) then create wallet via POST wallet API."""
        self.stdout.write(self.style.SUCCESS("\n--- Flow 1: Create User Account + Wallet ---\n"))

        if no_input:
            self.stdout.write(self.style.WARNING("Skipping flow 1 (requires interactive input)."))
            return

        # --- Collect user details for signup API ---
        email = get_input("Email", required=True)
        password = get_input("Password", required=True)
        first_name = get_input("First name", default="")
        last_name = get_input("Last name", default="")
        organization_name = get_input("Organization name (tenant name)", required=True)
        role = get_input("Role (admin/user)", default="user")

        signup_url = f"{base_url}/api/auth/signup/"
        signup_payload = {
            "email": email,
            "password": password,
            "first_name": first_name,
            "last_name": last_name,
            "organization_name": organization_name,
            "role": role,
        }

        self.stdout.write(f"\nCalling signup API: POST {signup_url}")
        try:
            signup_resp = requests.post(signup_url, json=signup_payload, timeout=30)
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Signup request failed: {e}"))
            return

        if signup_resp.status_code not in (200, 201):
            self.stdout.write(
                self.style.ERROR(f"Signup failed: {signup_resp.status_code} - {signup_resp.text}")
            )
            return

        self.stdout.write(self.style.SUCCESS(f"Signup OK: {signup_resp.status_code}"))
        data = signup_resp.json()
        access_token = data.get("access_token")
        if not access_token:
            self.stdout.write(self.style.ERROR("Signup response missing access_token."))
            return

        self.stdout.write("Access token received.\n")

        # --- Call wallet POST API (create or get wallet) ---
        wallet_url = f"{base_url}/api/v1/wallets/me/"
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
        # WalletCreateSerializer has defaults; empty body is valid
        wallet_payload = {}

        self.stdout.write(f"Calling wallet API: POST {wallet_url}")
        try:
            wallet_resp = requests.post(wallet_url, json=wallet_payload, headers=headers, timeout=30)
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Wallet request failed: {e}"))
            return

        if wallet_resp.status_code not in (200, 201):
            self.stdout.write(
                self.style.ERROR(f"Wallet creation failed: {wallet_resp.status_code} - {wallet_resp.text}")
            )
            return

        self.stdout.write(self.style.SUCCESS(f"Wallet OK: {wallet_resp.status_code}"))
        wallet_data = wallet_resp.json()
        self.stdout.write(str(wallet_data))

    def _run_onramp_transaction(self, base_url, no_input):
        """Flow 2: Admin login then POST onramp credit (credit a user wallet from onramp pool)."""
        self.stdout.write(self.style.SUCCESS("\n--- Flow 2: Onramp Transaction ---\n"))

        if no_input:
            self.stdout.write(self.style.WARNING("Skipping flow 2 (requires interactive input)."))
            return

        # --- Admin login: get credentials and call signin API ---
        self.stdout.write("Admin login (use an admin user for this tenant).")
        admin_email = get_input("Admin email", required=True)
        admin_password = get_input("Admin password", required=True)

        signin_url = f"{base_url}/api/auth/signin/"
        signin_payload = {"email": admin_email, "password": admin_password}

        self.stdout.write(f"\nCalling signin API: POST {signin_url}")
        try:
            signin_resp = requests.post(signin_url, json=signin_payload, timeout=30)
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Signin request failed: {e}"))
            return

        if signin_resp.status_code != 200:
            self.stdout.write(
                self.style.ERROR(f"Signin failed: {signin_resp.status_code} - {signin_resp.text}")
            )
            return

        data = signin_resp.json()
        access_token = data.get("access_token")
        if not access_token:
            self.stdout.write(self.style.ERROR("Signin response missing access_token."))
            return

        self.stdout.write(self.style.SUCCESS("Admin signed in; access token received.\n"))

        # --- Collect onramp credit parameters ---
        self.stdout.write("Onramp credit parameters (credit a wallet from the onramp pool).")
        provider = get_input("Provider (e.g. xyz)", required=True)
        provider_event_id = get_input("Provider event ID (idempotency key)", required=True)
        to_wallet_id = get_input("To wallet ID (UUID of recipient wallet)", required=True)
        amount_paisa_str = get_input("Amount (paisa, 100–500000000)", required=True)
        try:
            amount_paisa = int(amount_paisa_str)
        except ValueError:
            self.stdout.write(self.style.ERROR("Amount must be an integer (paisa)."))
            return
        bank_ref = get_input("Bank reference", default="", required=False)
        note = get_input("Note (e.g. Topup)", default="", required=False)

        onramp_url = f"{base_url}/api/v1/onramp/credit/"
        headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
        onramp_payload = {
            "provider": provider,
            "provider_event_id": provider_event_id,
            "to_wallet_id": to_wallet_id,
            "amount_paisa": amount_paisa,
            "bank_ref": bank_ref or "",
            "note": note or "",
        }

        self.stdout.write(f"\nCalling onramp credit API: POST {onramp_url}")
        try:
            onramp_resp = requests.post(onramp_url, json=onramp_payload, headers=headers, timeout=30)
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Onramp request failed: {e}"))
            return

        if onramp_resp.status_code != 200:
            self.stdout.write(
                self.style.ERROR(
                    f"Onramp credit failed: {onramp_resp.status_code} - {onramp_resp.text}"
                )
            )
            return

        self.stdout.write(self.style.SUCCESS(f"Onramp credit OK: {onramp_resp.status_code}"))
        self.stdout.write(str(onramp_resp.json()))

    def _run_internal_transfer(self, base_url, no_input):
        """Flow 3: User sign in then POST internal transfer (debit another wallet, credit authenticated user's wallet)."""
        self.stdout.write(self.style.SUCCESS("\n--- Flow 3: Internal Transfer ---\n"))

        if no_input:
            self.stdout.write(self.style.WARNING("Skipping flow 3 (requires interactive input)."))
            return

        # --- User sign in: get credentials and call signin API ---
        self.stdout.write("Sign in (the authenticated user's wallet will receive the funds).")
        email = get_input("Email", required=True)
        password = get_input("Password", required=True)

        signin_url = f"{base_url}/api/auth/signin/"
        signin_payload = {"email": email, "password": password}

        self.stdout.write(f"\nCalling signin API: POST {signin_url}")
        try:
            signin_resp = requests.post(signin_url, json=signin_payload, timeout=30)
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Signin request failed: {e}"))
            return

        if signin_resp.status_code != 200:
            self.stdout.write(
                self.style.ERROR(f"Signin failed: {signin_resp.status_code} - {signin_resp.text}")
            )
            return

        data = signin_resp.json()
        access_token = data.get("access_token")
        if not access_token:
            self.stdout.write(self.style.ERROR("Signin response missing access_token."))
            return

        self.stdout.write(self.style.SUCCESS("Signed in; access token received.\n"))

        # --- Collect internal transfer parameters ---
        self.stdout.write("Internal transfer (debit source wallet, credit your wallet).")
        idempotency_key = get_input("Idempotency-Key (unique per request)", required=True)
        debit_wallet_id = get_input("Debit wallet ID (UUID of source wallet)", required=True)
        amount_str = get_input("Amount (paisa, min 100)", required=True)
        try:
            amount_paisa = int(amount_str)
        except ValueError:
            self.stdout.write(self.style.ERROR("Amount must be an integer (paisa)."))
            return
        if amount_paisa < 100:
            self.stdout.write(self.style.ERROR("Amount must be at least 100 paisa."))
            return

        transfer_url = f"{base_url}/api/v1/transfers/"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        }
        # API expects array of items; server uses authenticated user's wallet as credit (destination)
        transfer_payload = [
            {
                "debit_wallet_id": debit_wallet_id,
                "amount": str(amount_paisa),
                "ledger": 1,
                "code": 20,
                "flags": 0,
                "user_data_128": "0",
                "user_data_64": "0",
                "user_data_32": 1,
            }
        ]

        self.stdout.write(f"\nCalling internal transfer API: POST {transfer_url}")
        try:
            transfer_resp = requests.post(
                transfer_url, json=transfer_payload, headers=headers, timeout=30
            )
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Transfer request failed: {e}"))
            return

        if transfer_resp.status_code != 200:
            self.stdout.write(
                self.style.ERROR(
                    f"Internal transfer failed: {transfer_resp.status_code} - {transfer_resp.text}"
                )
            )
            return

        self.stdout.write(self.style.SUCCESS(f"Internal transfer OK: {transfer_resp.status_code}"))
        self.stdout.write(str(transfer_resp.json()))

    def _run_offramp_transfer(self, base_url, no_input):
        """Flow 4: User sign in then POST cashout (withdraw from user's wallet to offramp pool)."""
        self.stdout.write(self.style.SUCCESS("\n--- Flow 4: Offramp Transaction ---\n"))

        if no_input:
            self.stdout.write(self.style.WARNING("Skipping flow 4 (requires interactive input)."))
            return

        # --- User sign in ---
        self.stdout.write("Sign in (your wallet will be debited and sent to the offramp pool).")
        email = get_input("Email", required=True)
        password = get_input("Password", required=True)

        signin_url = f"{base_url}/api/auth/signin/"
        signin_payload = {"email": email, "password": password}

        self.stdout.write(f"\nCalling signin API: POST {signin_url}")
        try:
            signin_resp = requests.post(signin_url, json=signin_payload, timeout=30)
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Signin request failed: {e}"))
            return

        if signin_resp.status_code != 200:
            self.stdout.write(
                self.style.ERROR(f"Signin failed: {signin_resp.status_code} - {signin_resp.text}")
            )
            return

        data = signin_resp.json()
        access_token = data.get("access_token")
        if not access_token:
            self.stdout.write(self.style.ERROR("Signin response missing access_token."))
            return

        self.stdout.write(self.style.SUCCESS("Signed in; access token received.\n"))

        # --- Collect cashout (offramp) parameters ---
        self.stdout.write("Offramp / cashout parameters (withdraw from your wallet to offramp pool).")
        idempotency_key = get_input("Idempotency-Key (unique per request)", required=True)
        amount_str = get_input("Amount (paisa, 100–500000000)", required=True)
        try:
            amount_paisa = int(amount_str)
        except ValueError:
            self.stdout.write(self.style.ERROR("Amount must be an integer (paisa)."))
            return
        if amount_paisa < 100 or amount_paisa > 500_000_000:
            self.stdout.write(self.style.ERROR("Amount must be between 100 and 500,000,000 paisa."))
            return
        destination_ref = get_input("Destination reference (e.g. offramp_token)", required=True)
        note = get_input("Note (e.g. Withdraw)", default="", required=False)

        cashout_url = f"{base_url}/api/v1/cashout/"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        }
        cashout_payload = {
            "amount_paisa": amount_paisa,
            "destination_ref": destination_ref,
            "note": note or "",
        }

        self.stdout.write(f"\nCalling cashout (offramp) API: POST {cashout_url}")
        try:
            cashout_resp = requests.post(
                cashout_url, json=cashout_payload, headers=headers, timeout=30
            )
        except requests.exceptions.RequestException as e:
            self.stdout.write(self.style.ERROR(f"Cashout request failed: {e}"))
            return

        if cashout_resp.status_code != 200:
            self.stdout.write(
                self.style.ERROR(
                    f"Offramp / cashout failed: {cashout_resp.status_code} - {cashout_resp.text}"
                )
            )
            return

        self.stdout.write(self.style.SUCCESS(f"Offramp / cashout OK: {cashout_resp.status_code}"))
        self.stdout.write(str(cashout_resp.json()))
