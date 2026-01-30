from django.db import models
import uuid


class Transfer(models.Model):
    """
    Transfer model
    Mirrors the following schema:

    create table transfers (
      transfer_id uuid primary key,               -- your internal transfer ID
      tenant_id text not null,                    -- Clerk organization ID

      from_wallet_id uuid not null,
      to_wallet_id uuid not null,

      from_tb_account_id numeric(39,0) not null,
      to_tb_account_id numeric(39,0) not null,

      amount_paisa bigint not null check (amount_paisa > 0),

      type text not null,                         -- internal, cash_in, cash_out, adjustment
      status text not null,                       -- created, posted, failed

      idempotency_key text not null,

      tb_transfer_id numeric(39,0),               -- set after TB success

      note text null,                             -- "Dinner", "Topup", etc
      metadata jsonb not null default '{}'::jsonb,-- bank refs, provider data, etc

      error_code text null,
      error_message text null,

      created_at timestamptz not null default now(),
      updated_at timestamptz not null default now(),

      unique (tenant_id, idempotency_key)
    );
    """

    TYPE_CHOICES = [
        ('internal', 'Internal'),
        ('cash_in', 'Cash In'),
        ('cash_out', 'Cash Out'),
        ('adjustment', 'Adjustment'),
    ]

    STATUS_CHOICES = [
        ('created', 'Created'),
        ('posted', 'Posted'),
        ('failed', 'Failed'),
    ]

    transfer_id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Internal transfer ID",
    )
    tenant_id = models.TextField(help_text="Tenant identifier (e.g. Clerk org or internal tenant id)")

    from_wallet = models.ForeignKey(
        'Wallet',
        on_delete=models.PROTECT,
        related_name='outgoing_transfers',
        null=True,
        blank=True,
        help_text="Source wallet (null for pool-originated cash_in)",
    )
    to_wallet = models.ForeignKey(
        'Wallet',
        on_delete=models.PROTECT,
        related_name='incoming_transfers',
        null=True,
        blank=True,
        help_text="Destination wallet (null for pool-destination cash_out)",
    )

    from_tb_account_id = models.DecimalField(
        max_digits=39,
        decimal_places=0,
        help_text="Source TigerBeetle account id (numeric(39,0))",
    )
    to_tb_account_id = models.DecimalField(
        max_digits=39,
        decimal_places=0,
        help_text="Destination TigerBeetle account id (numeric(39,0))",
    )

    amount_paisa = models.BigIntegerField(help_text="Amount in paisa (must be > 0)")

    type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        help_text="Transfer type: internal, cash_in, cash_out, adjustment",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        help_text="Transfer status: created, posted, failed",
    )

    tb_transfer_id = models.DecimalField(
        max_digits=39,
        decimal_places=0,
        null=True,
        blank=True,
        help_text="TigerBeetle transfer id (numeric(39,0)), set after TB success",
    )

    note = models.TextField(null=True, blank=True, help_text='Human readable note, e.g. "Dinner", "Topup"')
    metadata = models.JSONField(default=dict, help_text="Arbitrary metadata as JSON (bank refs, provider data, etc)")

    error_code = models.TextField(null=True, blank=True, help_text="Error code from TB or internal processing")
    error_message = models.TextField(null=True, blank=True, help_text="Error message from TB or internal processing")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'transfers'
        verbose_name = 'Transfer'
        verbose_name_plural = 'Transfers'
        ordering = ['-created_at']

    def __str__(self):
        return f"Transfer {self.transfer_id} (tenant={self.tenant_id}, type={self.type}, status={self.status})"

