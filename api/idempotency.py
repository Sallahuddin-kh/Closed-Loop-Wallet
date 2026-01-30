import json
from typing import Callable, Optional

from django.http import JsonResponse, HttpRequest, HttpResponse
from django.db import transaction
from django.core.serializers.json import DjangoJSONEncoder
from django.utils.deprecation import MiddlewareMixin

from .models import TransferIntent
from .utils import verify_jwt_token


IDEMPOTENCY_HEADER = "Idempotency-Key"


def idempotent_endpoint(view_or_class):
    """
    Mark a view or view class as idempotent.

    Usage with class-based views:

        @idempotent_endpoint
        class TransferCreateView(APIView):
            ...

    The middleware checks for the `_idempotent_endpoint` attribute on the
    resolved view (or its `view_class` for CBVs).
    """
    setattr(view_or_class, "_idempotent_endpoint", True)
    return view_or_class


class IdempotencyMiddleware(MiddlewareMixin):
    """
    Idempotency middleware for financial APIs using TransferIntent.

    Key properties:
    - Applies ONLY to views that explicitly opt-in via @idempotent_endpoint
    - Uses (tenant_id, Idempotency-Key) as the idempotency scope
    - Does NOT call TigerBeetle; it only manages intents & response replay
    """

    def process_view(self, request: HttpRequest, view_func: Callable, view_args, view_kwargs):
        """
        Pre-view idempotency handling:
        - Enforce Idempotency-Key header
        - Resolve tenant_id from JWT
        - Lock / create TransferIntent row
        - Short‑circuit if intent is already completed
        """
        # 1) Apply only to views that opt-in
        view_class = getattr(view_func, "view_class", None)
        target = view_class or view_func

        if not getattr(target, "_idempotent_endpoint", False):
            return None

        # 2) Read Idempotency-Key header
        idem_key = request.headers.get(IDEMPOTENCY_HEADER)
        if not idem_key:
            return JsonResponse(
                {
                    "ok": False,
                    "error": f"{IDEMPOTENCY_HEADER} header is required for this endpoint.",
                },
                status=400,
            )

        # 3) Resolve tenant_id from our own JWT token
        tenant_id = self._get_tenant_id_from_jwt(request)
        if tenant_id is None:
            return JsonResponse(
                {
                    "ok": False,
                    "error": "Unable to resolve tenant from JWT token.",
                },
                status=401,
            )

        # 4) Intent handling under row-level lock
        with transaction.atomic():
            intent = (
                TransferIntent.objects.select_for_update()
                .filter(tenant_id=tenant_id, idempotency_key=idem_key)
                .first()
            )

            if intent is not None:
                # Existing intent: determine behaviour based on status
                if intent.status in ("posted", "failed"):
                    # Completed request: attempt to replay stored response payload
                    stored = (intent.metadata or {}).get("response")
                    if stored:
                        status_code = stored.get("status", 200)
                        body = stored.get("body", {})
                        return JsonResponse(
                            body,
                            status=status_code,
                            safe=isinstance(body, dict),
                        )

                    # Fallback path for older intents that predate response storage.
                    # Try to reconstruct a safe response from the Transfer table.
                    fallback = self._reconstruct_response_from_transfers(intent)
                    if fallback is not None:
                        return fallback

                    # As a last resort, return a clear, non-technical error.
                    return JsonResponse(
                        {
                            "ok": False,
                            "error": (
                                "This idempotent transfer has already been processed, "
                                "but the original response is not available. "
                                "Please treat the operation as unknown and contact support "
                                "before retrying with a new Idempotency-Key."
                            ),
                        },
                        status=500,
                    )

                if intent.status == "created":
                    # Another request is already processing this intent
                    return JsonResponse(
                        {
                            "ok": False,
                            "error": "Request with this Idempotency-Key is already in progress.",
                        },
                        status=409,
                    )

                # Any other unexpected status: treat conservatively
                return JsonResponse(
                    {
                        "ok": False,
                        "error": f"Idempotent intent in unexpected status '{intent.status}'.",
                    },
                    status=500,
                )

            # No intent yet: create a new "created" intent
            intent = TransferIntent.objects.create(
                tenant_id=tenant_id,
                type="internal",  # default logical type for now; views may refine
                status="created",
                idempotency_key=idem_key,
                amount_paisa=0,  # view may update with actual amount if desired
                metadata={},
            )

        # Attach intent and tenant info to request for the view to use
        request.transfer_intent = intent
        request.idempotency_tenant_id = tenant_id
        request.idempotency_key = idem_key

        # Let the view proceed
        return None

    # ---------- Internal helpers ----------

    def _get_tenant_id_from_jwt(self, request: HttpRequest) -> Optional[str]:
        """
        Extract tenant_id from our own JWT in the Authorization header.
        We reuse api.utils.verify_jwt_token to avoid duplicating logic.
        """
        auth_header = request.headers.get("Authorization") or request.headers.get(
            "authorization"
        )
        if not auth_header:
            return None

        parts = auth_header.split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return None

        token = parts[1]
        payload = verify_jwt_token(token)
        if not payload:
            return None

        tenant_id = payload.get("tenant_id")
        if tenant_id is None:
            return None

        return str(tenant_id)

    def process_response(self, request: HttpRequest, response: HttpResponse) -> HttpResponse:
        """
        After the view returns, persist the response payload for any
        request that had an attached TransferIntent.
        """
        intent: Optional[TransferIntent] = getattr(request, "transfer_intent", None)
        if intent is not None:
            # Persist response payload & status for future replays
            try:
                self._store_response_payload(intent, response)
            except Exception as e:
                print(f"Error storing response payload: {e}")
                # In a financial system we log but never hide the original response
                # to avoid masking the real outcome.
                # Logging is handled by Django's logging configuration.
                pass

        return response

    def _store_response_payload(self, intent: TransferIntent, response: HttpResponse) -> None:
        """
        Persist the response payload & status into the intent.metadata['response'].

        This allows future retries with the same (tenant_id, idempotency_key)
        to replay the exact same response without calling the view again.
        """
        # Try to extract a JSON-serialisable body
        body = None

        # DRF Response has .data
        if hasattr(response, "data"):
            body = response.data
        else:
            # Fallback: attempt to parse JSON content; swallow errors
            try:
                content = response.content.decode("utf-8") if response.content else ""
                body = json.loads(content) if content else {}
            except Exception:
                body = {}

        # Normalise body to be JSONField-safe (convert UUID, datetime, Decimal, etc.)
        try:
            body = json.loads(json.dumps(body, cls=DjangoJSONEncoder))
        except Exception:
            # As a last resort, fall back to an empty object to avoid breaking idempotency.
            body = {}

        meta = intent.metadata or {}
        meta["response"] = {
            "status": response.status_code,
            "body": body,
        }
        intent.metadata = meta
        intent.save(update_fields=["metadata"])

    def _reconstruct_response_from_transfers(
        self, intent: TransferIntent
    ) -> Optional[JsonResponse]:
        """
        Fallback for intents that were created before we started storing
        the full response payload.

        We reconstruct a reasonable response by looking at Transfer rows
        linked via tb_transfer_id and tenant_id. This allows duplicate
        requests to still see a consistent outcome without re-executing
        TigerBeetle.
        """
        # Avoid circular imports by importing here
        try:
            from .models import Transfer  # type: ignore
            from .serializers import TransferSerializer  # type: ignore
        except Exception:
            return None

        if not intent.tb_transfer_id:
            return None

        qs = Transfer.objects.filter(
            tenant_id=intent.tenant_id,
            tb_transfer_id=intent.tb_transfer_id,
        )
        if not qs.exists():
            return None

        # Use the same serializer and envelope shape as the live API response
        serializer = TransferSerializer(qs, many=True)
        is_success = intent.status == "posted"
        status_code = 200 if is_success else 500
        body = {"ok": is_success, "data": serializer.data}
        return JsonResponse(body, status=status_code, safe=True)

