"""
Admin-only wallet freeze/unfreeze APIs.
POST /v1/admin/wallets/<wallet_id>/freeze
POST /v1/admin/wallets/<wallet_id>/unfreeze
"""
from django.db import transaction
from rest_framework import status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiParameter

from ..serializers import WalletFreezeUnfreezeSerializer
from ..authentication import ClerkJWTAuthentication
from ..permissions import IsAdminUser
from ..models import Wallet, WalletEvent, Tenant


def _get_wallet_for_admin(request, wallet_id):
    """Get wallet by id, scoped to admin's tenant. Returns (wallet, error_response) or (wallet, None)."""
    if not request.user.tenant:
        return None, Response(
            {'ok': False, 'error': 'Admin user is not associated with a tenant'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    tenant_id = str(request.user.tenant.id)
    try:
        wallet = Wallet.objects.get(wallet_id=wallet_id, tenant_id=tenant_id)
        return wallet, None
    except Wallet.DoesNotExist:
        return None, Response(
            {'ok': False, 'error': 'Wallet not found'},
            status=status.HTTP_404_NOT_FOUND,
        )


def _create_wallet_event(wallet, event_type, previous_status, new_status, actor_type, actor_user_id, reason=None, metadata=None):
    """Create a WalletEvent record for the status change."""
    tenant = Tenant.objects.get(id=wallet.tenant_id)
    return WalletEvent.objects.create(
        wallet=wallet,
        tenant=tenant,
        user_id=wallet.user_id,
        event_type=event_type,
        reason=reason or None,
        actor_type=actor_type,
        actor_user_id=actor_user_id or None,
        previous_status=previous_status,
        new_status=new_status,
        metadata=metadata or {},
    )


class FreezeWalletView(APIView):
    """
    POST /v1/admin/wallets/<wallet_id>/freeze (admin only).
    Sets wallet status to frozen and records a wallet_events row.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsAdminUser]

    @extend_schema(
        parameters=[OpenApiParameter(name='wallet_id', type=str, location='path', description='Wallet UUID')],
        request=WalletFreezeUnfreezeSerializer,
        responses={
            200: OpenApiResponse(description='Wallet frozen'),
            400: OpenApiResponse(description='Invalid request or wallet already frozen'),
            401: OpenApiResponse(description='Unauthorized'),
            403: OpenApiResponse(description='Admin only'),
            404: OpenApiResponse(description='Wallet not found'),
        },
        tags=['Wallet Admin'],
    )
    def post(self, request, wallet_id):
        wallet, err = _get_wallet_for_admin(request, wallet_id)
        if err:
            return err

        if wallet.status == 'frozen':
            return Response(
                {'ok': False, 'error': 'Wallet is already frozen'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if wallet.status == 'closed':
            return Response(
                {'ok': False, 'error': 'Cannot freeze a closed wallet'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = WalletFreezeUnfreezeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=False)
        reason = serializer.validated_data.get('reason') if serializer.is_valid() else None

        previous_status = wallet.status
        with transaction.atomic():
            wallet.status = 'frozen'
            wallet.save()
            _create_wallet_event(
                wallet,
                event_type='freeze',
                previous_status=previous_status,
                new_status='frozen',
                actor_type='admin',
                actor_user_id=getattr(request.user, 'clerk_id', None),
                reason=reason,
            )

        return Response(
            {
                'ok': True,
                'data': {
                    'wallet_id': str(wallet.wallet_id),
                    'status': wallet.status,
                },
            },
            status=status.HTTP_200_OK,
        )


class UnfreezeWalletView(APIView):
    """
    POST /v1/admin/wallets/<wallet_id>/unfreeze (admin only).
    Sets wallet status to active and records a wallet_events row.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsAdminUser]

    @extend_schema(
        parameters=[OpenApiParameter(name='wallet_id', type=str, location='path', description='Wallet UUID')],
        request=WalletFreezeUnfreezeSerializer,
        responses={
            200: OpenApiResponse(description='Wallet unfrozen'),
            400: OpenApiResponse(description='Invalid request or wallet not frozen'),
            401: OpenApiResponse(description='Unauthorized'),
            403: OpenApiResponse(description='Admin only'),
            404: OpenApiResponse(description='Wallet not found'),
        },
        tags=['Wallet Admin'],
    )
    def post(self, request, wallet_id):
        wallet, err = _get_wallet_for_admin(request, wallet_id)
        if err:
            return err

        if wallet.status != 'frozen':
            return Response(
                {'ok': False, 'error': 'Wallet is not frozen'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = WalletFreezeUnfreezeSerializer(data=request.data or {})
        serializer.is_valid(raise_exception=False)
        reason = serializer.validated_data.get('reason') if serializer.is_valid() else None

        previous_status = wallet.status
        with transaction.atomic():
            wallet.status = 'active'
            wallet.save()
            _create_wallet_event(
                wallet,
                event_type='unfreeze',
                previous_status=previous_status,
                new_status='active',
                actor_type='admin',
                actor_user_id=getattr(request.user, 'clerk_id', None),
                reason=reason,
            )

        return Response(
            {
                'ok': True,
                'data': {
                    'wallet_id': str(wallet.wallet_id),
                    'status': wallet.status,
                },
            },
            status=status.HTTP_200_OK,
        )
