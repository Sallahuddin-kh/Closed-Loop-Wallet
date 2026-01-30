"""
URL configuration for closedloopwallet project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework import permissions
from api.views import (
    SignUpView,
    SignInView,
    RefreshTokenView,
    UserProfileView,
    WalletMeView,
    WalletBalanceMeView,
    AccountTransfersMeView,
    TransferCreateView,
    OnrampCreditView,
    CashoutView,
    FreezeWalletView,
    UnfreezeWalletView,
)

urlpatterns = [
    path('admin/', admin.site.urls),
    # API Schema - public access
    path('api/schema/', SpectacularAPIView.as_view(
        permission_classes=[permissions.AllowAny],
        authentication_classes=[]  # No authentication required for schema
    ), name='schema'),
    # Swagger UI - public access
    path('api/docs/', SpectacularSwaggerView.as_view(
        url_name='schema',
        permission_classes=[permissions.AllowAny],
        authentication_classes=[]  # No authentication required for docs
    ), name='swagger-ui'),
    # Authentication endpoints
    path('api/auth/signup/', SignUpView.as_view(), name='signup'),
    path('api/auth/signin/', SignInView.as_view(), name='signin'),
    path('api/auth/refresh/', RefreshTokenView.as_view(), name='refresh-token'),
    path('api/auth/profile/', UserProfileView.as_view(), name='user-profile'),
    # Wallet endpoints
    path('api/v1/wallets/me/', WalletMeView.as_view(), name='wallet-me'),
    path('api/v1/wallets/me/balance/', WalletBalanceMeView.as_view(), name='wallet-me-balance'),
    path('api/v1/accounts/transfers/', AccountTransfersMeView.as_view(), name='account-transfers-me'),
    # Transfer endpoints
    path('api/v1/transfers/', TransferCreateView.as_view(), name='transfer-create'),
    # Onramp (admin only)
    path('api/v1/onramp/credit/', OnrampCreditView.as_view(), name='onramp-credit'),
    # Cashout (user withdraw to offramp pool)
    path('api/v1/cashout/', CashoutView.as_view(), name='cashout'),
    # Admin wallet freeze/unfreeze
    path('api/v1/admin/wallets/<uuid:wallet_id>/freeze/', FreezeWalletView.as_view(), name='admin-wallet-freeze'),
    path('api/v1/admin/wallets/<uuid:wallet_id>/unfreeze/', UnfreezeWalletView.as_view(), name='admin-wallet-unfreeze'),
]
