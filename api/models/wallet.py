from django.db import models
import uuid


class Wallet(models.Model):
    """
    Wallet model
    Mirrors the following schema:

    create table wallets (
      wallet_id uuid primary key,
      tenant_id text not null,
      user_id text not null,
      tb_account_id numeric(39,0) not null,
      status text not null default 'active',  -- active, frozen, closed
      created_at timestamptz not null default now(),
      updated_at timestamptz not null default now(),
      unique (tenant_id, user_id)
    );

    create index wallets_tenant_user_idx on wallets (tenant_id, user_id);
    """

    STATUS_CHOICES = [
        ('active', 'Active'),
        ('frozen', 'Frozen'),
        ('closed', 'Closed'),
    ]

    wallet_id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Wallet ID",
    )
    tenant_id = models.TextField(help_text="Tenant identifier (e.g. Clerk org or internal tenant id)")
    user_id = models.TextField(help_text="User identifier (e.g. Clerk user id or internal user id)")
    tb_account_id = models.DecimalField(
        max_digits=39,
        decimal_places=0,
        help_text="TigerBeetle account id (numeric(39,0))",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='active',
        help_text="Wallet status: active, frozen, closed",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'wallets'
        verbose_name = 'Wallet'
        verbose_name_plural = 'Wallets'
        constraints = [
            models.UniqueConstraint(
                fields=['tenant_id', 'user_id'],
                name='wallets_tenant_user_unique',
            ),
        ]
        indexes = [
            models.Index(
                fields=['tenant_id', 'user_id'],
                name='wallets_tenant_user_idx',
            ),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f"Wallet {self.wallet_id} (tenant={self.tenant_id}, user={self.user_id})"
