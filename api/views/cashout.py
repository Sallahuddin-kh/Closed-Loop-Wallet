"""
POST /v1/cashout: move amount from authenticated user's wallet to the offramp pool.
Uses Idempotency-Key header; same validations as internal transfers.
"""
import logging
from django.conf import settings
from django.db import models
from rest_framework import status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiResponse

from ..serializers import CashoutSerializer, TransferSerializer
from ..authentication import ClerkJWTAuthentication
from ..models import Wallet, Transfer, TransferIntent
from ..tigerbeetle_service import tigerbeetle_service
from ..utils import hash64_tenant_id
from ..idempotency import idempotent_endpoint

logger = logging.getLogger(__name__)

MAX_AMOUNT_MVP = 500_000_000  # PKR 5,000,000 in paisa
MIN_AMOUNT_PAISA = 100


@idempotent_endpoint
class CashoutView(APIView):
    """
    POST /v1/cashout: withdraw from the authenticated user's wallet to the offramp pool.
    Requires Idempotency-Key header. Stores destination_ref in intent and transfer metadata.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        request=CashoutSerializer,
        parameters=[
            OpenApiParameter(
                name='Idempotency-Key',
                required=True,
                type=str,
                location=OpenApiParameter.HEADER,
                description='Idempotency key for this cashout request.',
            ),
        ],
        responses={
            200: OpenApiResponse(description='Cashout successful'),
            400: OpenApiResponse(description='Validation error'),
            401: OpenApiResponse(description='Unauthorized'),
            409: OpenApiResponse(description='Idempotency: request in progress'),
            500: OpenApiResponse(description='Server or TigerBeetle error'),
        },
        tags=['Cashout'],
    )
    def post(self, request):
        user = request.user
        if not user.tenant:
            return Response(
                {'ok': False, 'error': 'User is not associated with a tenant'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        tenant_id = str(user.tenant.id)

        ser = CashoutSerializer(data=request.data)
        if not ser.is_valid():
            return Response(
                {'ok': False, 'error': ser.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = ser.validated_data
        amount_paisa = data['amount_paisa']
        destination_ref = data['destination_ref']
        note = data.get('note') or ''

        if amount_paisa < MIN_AMOUNT_PAISA or amount_paisa > MAX_AMOUNT_MVP:
            return Response(
                {
                    'ok': False,
                    'error': f'amount_paisa must be between {MIN_AMOUNT_PAISA} and {MAX_AMOUNT_MVP}',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_id = user.clerk_id or str(user.id)
        try:
            debit_wallet = Wallet.objects.get(tenant_id=tenant_id, user_id=user_id)
        except Wallet.DoesNotExist:
            return Response(
                {'ok': False, 'error': 'Authenticated user has no wallet'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if debit_wallet.status == 'frozen':
            return Response(
                {'ok': False, 'error': 'Wallet is frozen and cannot be debited'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pool_id_offramp = getattr(settings, 'TB_POOL_ID_OFFRAMP', None)
        if not pool_id_offramp:
            return Response(
                {'ok': False, 'error': 'TB_POOL_ID_OFFRAMP not configured'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Update idempotent intent with cash_out type and destination_ref in metadata
        intent = getattr(request, 'transfer_intent', None)
        if intent is not None:
            try:
                intent.type = 'cash_out'
                intent.amount_paisa = amount_paisa
                intent.from_wallet = debit_wallet
                intent.to_wallet = None
                meta = intent.metadata or {}
                meta['destination_ref'] = destination_ref
                intent.metadata = meta
                intent.save(update_fields=['type', 'amount_paisa', 'from_wallet', 'to_wallet', 'metadata'])
            except Exception as e:
                logger.warning('Failed to update cashout intent: %s', e)

        # Next TB transfer ID
        max_tb = Transfer.objects.aggregate(max_id=models.Max('tb_transfer_id'))['max_id']
        if max_tb is not None:
            try:
                next_tb_id = int(max_tb) + 1
            except (ValueError, TypeError):
                next_tb_id = 10_000_000
        else:
            next_tb_id = 10_000_000

        tb_payload = {
            'amount': str(amount_paisa),
            'code': 20,
            'credit_account_id': str(pool_id_offramp),
            'debit_account_id': str(debit_wallet.tb_account_id),
            'flags': 0,
            'id': str(next_tb_id),
            'ledger': 1,
            'pending_id': '0',
            'timeout': 0,
            'timestamp': '0',
            'user_data_128': '0',
            'user_data_32': 1,
            'user_data_64': hash64_tenant_id(tenant_id),
        }

        transfer_metadata = {
            'request': {
                'amount_paisa': amount_paisa,
                'destination_ref': destination_ref,
                'note': note,
            },
            'tb': {'id': next_tb_id, 'tenant_hash64': hash64_tenant_id(tenant_id)},
        }

        try:
            tb_response = tigerbeetle_service.create_transfers(
                transfers=[tb_payload],
                account_type='OFFRAMP',
            )
        except Exception as e:
            logger.exception('TigerBeetle cashout transfer failed: %s', e)
            Transfer.objects.create(
                tenant_id=tenant_id,
                from_wallet=debit_wallet,
                to_wallet=None,
                from_tb_account_id=debit_wallet.tb_account_id,
                to_tb_account_id=pool_id_offramp,
                amount_paisa=amount_paisa,
                type='cash_out',
                status='failed',
                tb_transfer_id=str(next_tb_id),
                note=note or None,
                metadata={**transfer_metadata, 'error': str(e)},
                error_message=str(e),
            )
            if intent is not None:
                try:
                    intent.status = 'failed'
                    intent.tb_transfer_id = str(next_tb_id)
                    intent.error_message = str(e)
                    intent.save(update_fields=['status', 'tb_transfer_id', 'error_message'])
                except Exception:
                    pass
            return Response(
                {'ok': False, 'error': f'Failed to create transfer in TigerBeetle: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        if isinstance(tb_response, dict) and tb_response.get('status', '').lower() in ('error', 'partial_error'):
            err_msg = tb_response.get('message', str(tb_response))
            Transfer.objects.create(
                tenant_id=tenant_id,
                from_wallet=debit_wallet,
                to_wallet=None,
                from_tb_account_id=debit_wallet.tb_account_id,
                to_tb_account_id=pool_id_offramp,
                amount_paisa=amount_paisa,
                type='cash_out',
                status='failed',
                tb_transfer_id=str(next_tb_id),
                note=note or None,
                metadata={**transfer_metadata, 'tb_response': tb_response},
                error_message=err_msg,
            )
            if intent is not None:
                try:
                    intent.status = 'failed'
                    intent.tb_transfer_id = str(next_tb_id)
                    intent.error_message = err_msg
                    intent.save(update_fields=['status', 'tb_transfer_id', 'error_message'])
                except Exception:
                    pass
            return Response(
                {'ok': False, 'error': err_msg},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        transfer = Transfer.objects.create(
            tenant_id=tenant_id,
            from_wallet=debit_wallet,
            to_wallet=None,
            from_tb_account_id=debit_wallet.tb_account_id,
            to_tb_account_id=pool_id_offramp,
            amount_paisa=amount_paisa,
            type='cash_out',
            status='posted',
            tb_transfer_id=str(next_tb_id),
            note=note or None,
            metadata=transfer_metadata,
        )

        if intent is not None:
            try:
                intent.status = 'posted'
                intent.tb_transfer_id = str(next_tb_id)
                intent.error_code = None
                intent.error_message = None
                intent.save(update_fields=['status', 'tb_transfer_id', 'error_code', 'error_message'])
            except Exception:
                pass

        resp_serializer = TransferSerializer([transfer], many=True)
        return Response(
            {'ok': True, 'data': resp_serializer.data},
            status=status.HTTP_200_OK,
        )
