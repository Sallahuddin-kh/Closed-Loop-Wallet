"""
Admin-only onramp credit API: POST /v1/onramp/credit.
Credits a user's wallet from the onramp pool account.
"""
import json
import logging
from django.db import transaction
from django.utils import timezone
from django.conf import settings
from rest_framework import status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiResponse
from django.core.serializers.json import DjangoJSONEncoder

from ..serializers import OnrampCreditSerializer, TransferSerializer
from ..authentication import ClerkJWTAuthentication
from ..permissions import IsAdminUser
from ..models import (
    Wallet,
    Transfer,
    TransferIntent,
    ExternalEvent,
)
from ..tigerbeetle_service import tigerbeetle_service
from ..utils import hash64_tenant_id

logger = logging.getLogger(__name__)

MAX_AMOUNT_PAISA = 500_000_000
MIN_AMOUNT_PAISA = 100


def _store_intent_response(intent, response_body, status_code=200):
    """Persist response into intent.metadata for idempotency replay."""
    try:
        body = json.loads(json.dumps(response_body, cls=DjangoJSONEncoder))
    except Exception:
        body = response_body if isinstance(response_body, dict) else {}
    meta = intent.metadata or {}
    meta["response"] = {"status": status_code, "body": body}
    intent.metadata = meta
    intent.save(update_fields=["metadata"])


def _reconstruct_response_from_intent(intent):
    """Build success response from intent and linked Transfer (for replay)."""
    if intent.status != "posted" or not intent.tb_transfer_id:
        return None
    transfers = Transfer.objects.filter(
        tenant_id=intent.tenant_id,
        tb_transfer_id=intent.tb_transfer_id,
    )
    if not transfers.exists():
        return None
    serializer = TransferSerializer(transfers, many=True)
    return {"ok": True, "data": serializer.data}


@extend_schema(
    request=OnrampCreditSerializer,
    responses={
        200: OpenApiResponse(description="Credit successful"),
        400: OpenApiResponse(description="Validation or duplicate provider event"),
        403: OpenApiResponse(description="Admin only"),
        409: OpenApiResponse(description="Idempotency: request in progress"),
        500: OpenApiResponse(description="Server or TigerBeetle error"),
    },
    tags=["Onramp (Admin)"],
)
class OnrampCreditView(APIView):
    """
    POST /v1/onramp/credit (admin only).
    Credits the specified user's wallet from the onramp pool account.
    Idempotency by (tenant_id, provider_event_id); duplicate provider events
    return success with earlier result or DUPLICATE_PROVIDER_EVENT.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsAdminUser]

    def post(self, request):
        if not request.user.tenant:
            return Response(
                {"ok": False, "error": "User is not associated with a tenant"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        tenant = request.user.tenant
        tenant_id = str(tenant.id)

        ser = OnrampCreditSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {"ok": False, "error": ser.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = ser.validated_data
        provider = data["provider"]
        provider_event_id = data["provider_event_id"]
        to_wallet_id = data["to_wallet_id"]
        amount_paisa = data["amount_paisa"]
        bank_ref = data.get("bank_ref") or ""
        note = data.get("note") or ""

        try:
            to_wallet = Wallet.objects.get(
                wallet_id=to_wallet_id,
                tenant_id=tenant_id,
            )
        except Wallet.DoesNotExist:
            return Response(
                {"ok": False, "error": "to_wallet_id not found in this tenant"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if amount_paisa < MIN_AMOUNT_PAISA or amount_paisa > MAX_AMOUNT_PAISA:
            return Response(
                {
                    "ok": False,
                    "error": f"amount_paisa must be between {MIN_AMOUNT_PAISA} and {MAX_AMOUNT_PAISA}",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        pool_account_id = settings.TB_POOL_ID_ONRAMP
        if not pool_account_id:
            return Response(
                {"ok": False, "error": "TB_POOL_ID_ONRAMP not configured"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        payload_for_event = dict(request.data) if isinstance(request.data, dict) else {}

        with transaction.atomic():
            # 1) Duplicate check on (tenant, provider, provider_event_id) before insert
            existing_event = ExternalEvent.objects.filter(
                tenant=tenant,
                provider=provider,
                provider_event_id=provider_event_id,
            ).first()
            if existing_event:
                intent = TransferIntent.objects.filter(
                    tenant_id=tenant_id,
                    idempotency_key=provider_event_id,
                ).first()
                if intent and intent.status == "posted":
                    resp_body = _reconstruct_response_from_intent(intent)
                    if resp_body:
                        return Response(resp_body, status=status.HTTP_200_OK)
                return Response(
                    {"ok": False, "error": "DUPLICATE_PROVIDER_EVENT"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Insert external_event (may still get IntegrityError in a race)
            try:
                external_event = ExternalEvent.objects.create(
                    tenant=tenant,
                    provider=provider,
                    provider_event_id=provider_event_id,
                    payload=payload_for_event,
                )
            except Exception as e:
                from django.db import IntegrityError
                if isinstance(e, IntegrityError):
                    return Response(
                        {"ok": False, "error": "DUPLICATE_PROVIDER_EVENT"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                raise

            # 2) Idempotency: get or create transfer_intent (idempotency_key = provider_event_id)
            intent = (
                TransferIntent.objects.select_for_update()
                .filter(tenant_id=tenant_id, idempotency_key=provider_event_id)
                .first()
            )
            if intent:
                if intent.status in ("posted", "failed"):
                    stored = (intent.metadata or {}).get("response")
                    if stored:
                        return Response(
                            stored.get("body", {}),
                            status=stored.get("status", 200),
                        )
                    resp_body = _reconstruct_response_from_intent(intent)
                    if resp_body:
                        return Response(resp_body, status=status.HTTP_200_OK)
                    return Response(
                        {"ok": False, "error": "Intent already processed but response not available"},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )
                if intent.status == "created":
                    return Response(
                        {"ok": False, "error": "Request in progress (same idempotency key)"},
                        status=status.HTTP_409_CONFLICT,
                    )

            intent = TransferIntent.objects.create(
                tenant_id=tenant_id,
                type="cash_in",
                from_user=None,
                to_user=None,
                from_wallet=None,
                to_wallet=to_wallet,
                amount_paisa=amount_paisa,
                idempotency_key=provider_event_id,
                status="created",
                metadata={
                    "provider": provider,
                    "provider_event_id": provider_event_id,
                    "bank_ref": bank_ref,
                    "note": note,
                },
            )

            # 3) TigerBeetle: debit pool, credit user wallet
            from django.db import models
            max_tb = Transfer.objects.aggregate(max_id=models.Max("tb_transfer_id"))["max_id"]
            next_tb_id = int(max_tb) + 1 if max_tb is not None else 10_000_000

            tb_payload = [
                {
                    "amount": str(amount_paisa),
                    "code": 20,
                    "credit_account_id": str(to_wallet.tb_account_id),
                    "debit_account_id": str(pool_account_id),
                    "flags": 0,
                    "id": str(next_tb_id),
                    "ledger": 1,
                    "pending_id": "0",
                    "timeout": 0,
                    "timestamp": "0",
                    "user_data_128": "0",
                    "user_data_32": 1,
                    "user_data_64": hash64_tenant_id(tenant_id),
                }
            ]
            try:
                tb_response = tigerbeetle_service.create_transfers(
                    transfers=tb_payload,
                    account_type="ONRAMP",
                )
            except Exception as e:
                logger.exception("TigerBeetle create_transfers failed")
                err_msg = str(e)
                intent.status = "failed"
                intent.error_message = err_msg
                intent.save(update_fields=["status", "error_message"])
                # Create Transfer row with status='failed' for audit
                transfer_metadata = {
                    "request": {
                        "provider": provider,
                        "provider_event_id": provider_event_id,
                        "bank_ref": bank_ref,
                        "note": note,
                        "to_wallet_id": str(to_wallet.wallet_id),
                        "amount_paisa": amount_paisa,
                    },
                    "tb": {"id": next_tb_id, "tenant_hash64": hash64_tenant_id(tenant_id)},
                    "error": err_msg,
                }
                Transfer.objects.create(
                    tenant_id=tenant_id,
                    from_wallet=None,
                    to_wallet=to_wallet,
                    from_tb_account_id=pool_account_id,
                    to_tb_account_id=to_wallet.tb_account_id,
                    amount_paisa=amount_paisa,
                    type="cash_in",
                    status="failed",
                    tb_transfer_id=str(next_tb_id),
                    note=note or None,
                    metadata=transfer_metadata,
                    error_message=err_msg,
                )
                return Response(
                    {"ok": False, "error": f"TigerBeetle error: {e}"},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

            if isinstance(tb_response, dict) and tb_response.get("status", "").lower() in ("error", "partial_error"):
                err_msg = tb_response.get("message", str(tb_response))
                intent.status = "failed"
                intent.error_message = err_msg
                intent.save(update_fields=["status", "error_message"])
                # Create Transfer row with status='failed' for audit
                transfer_metadata = {
                    "request": {
                        "provider": provider,
                        "provider_event_id": provider_event_id,
                        "bank_ref": bank_ref,
                        "note": note,
                        "to_wallet_id": str(to_wallet.wallet_id),
                        "amount_paisa": amount_paisa,
                    },
                    "tb": {"id": next_tb_id, "tenant_hash64": hash64_tenant_id(tenant_id)},
                    "tb_response": tb_response,
                }
                Transfer.objects.create(
                    tenant_id=tenant_id,
                    from_wallet=None,
                    to_wallet=to_wallet,
                    from_tb_account_id=pool_account_id,
                    to_tb_account_id=to_wallet.tb_account_id,
                    amount_paisa=amount_paisa,
                    type="cash_in",
                    status="failed",
                    tb_transfer_id=str(next_tb_id),
                    note=note or None,
                    metadata=transfer_metadata,
                    error_message=err_msg,
                )
                return Response(
                    {"ok": False, "error": err_msg},
                    status=status.HTTP_502_BAD_GATEWAY,
                )

            # 4) Update intent and add Transfer row
            transfer_metadata = {
                "request": {
                    "provider": provider,
                    "provider_event_id": provider_event_id,
                    "bank_ref": bank_ref,
                    "note": note,
                    "to_wallet_id": str(to_wallet.wallet_id),
                    "amount_paisa": amount_paisa,
                },
                "tb": {"id": next_tb_id, "tenant_hash64": hash64_tenant_id(tenant_id)},
            }
            transfer = Transfer.objects.create(
                tenant_id=tenant_id,
                from_wallet=None,
                to_wallet=to_wallet,
                from_tb_account_id=pool_account_id,
                to_tb_account_id=to_wallet.tb_account_id,
                amount_paisa=amount_paisa,
                type="cash_in",
                status="posted",
                tb_transfer_id=str(next_tb_id),
                note=note or None,
                metadata=transfer_metadata,
            )
            intent.status = "posted"
            intent.tb_transfer_id = str(next_tb_id)
            intent.error_code = None
            intent.error_message = None
            intent.save(update_fields=["status", "tb_transfer_id", "error_code", "error_message"])

            response_body = {"ok": True, "data": TransferSerializer([transfer], many=True).data}
            _store_intent_response(intent, response_body, 200)

            # 5) Mark event processed
            external_event.processed_at = timezone.now()
            external_event.save(update_fields=["processed_at"])

        return Response(response_body, status=status.HTTP_200_OK)
