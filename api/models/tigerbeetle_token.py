from django.db import models


class TigerBeetleToken(models.Model):
    """
    Model to cache TigerBeetle access token for system-level authentication
    Supports both ONRAMP and OFFRAMP accounts
    """
    ACCOUNT_TYPE_CHOICES = [
        ('ONRAMP', 'Onramp'),
        ('OFFRAMP', 'Offramp'),
        ('USER', 'User'),
    ]
    
    account_type = models.CharField(
        max_length=10,
        choices=ACCOUNT_TYPE_CHOICES,
        default='USER',
        help_text="Account type: ONRAMP, OFFRAMP, or USER"
    )
    access_token = models.TextField(help_text="TigerBeetle access token")
    token_type = models.CharField(max_length=50, default='bearer', help_text="Token type (usually 'bearer')")
    expires_in = models.IntegerField(null=True, blank=True, help_text="Token expiration time in seconds")
    scope = models.CharField(max_length=255, blank=True, help_text="Token scope")
    created_at = models.DateTimeField(auto_now_add=True, help_text="When the token was created")
    expires_at = models.DateTimeField(null=True, blank=True, help_text="Calculated expiration datetime")
    
    class Meta:
        db_table = 'tigerbeetle_tokens'
        verbose_name = 'TigerBeetle Token'
        verbose_name_plural = 'TigerBeetle Tokens'
        ordering = ['-created_at']
        unique_together = [['account_type']]  # One token per account type
    
    def __str__(self):
        return f"TB Token ({self.account_type}) - expires: {self.expires_at}"
    
    def is_expired(self):
        """Check if token is expired"""
        if not self.expires_at:
            return False
        from django.utils import timezone
        return timezone.now() >= self.expires_at
    
    @classmethod
    def get_valid_token(cls, account_type: str):
        """
        Get a valid (non-expired) token for a specific account type, or None if none exists
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP'
            
        Returns:
            TigerBeetleToken instance or None
        """
        try:
            token = cls.objects.get(account_type=account_type)
            if not token.is_expired():
                return token
        except cls.DoesNotExist:
            pass
        return None
    
    @classmethod
    def create_or_update_token(cls, account_type: str, token_data: dict):
        """
        Create or update the token in database for a specific account type
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP'
            token_data: Token data dictionary from TB API
            
        Returns:
            TigerBeetleToken instance
        """
        from django.utils import timezone
        from datetime import timedelta
        
        # Calculate expiration time
        expires_at = None
        if token_data.get('expires_in'):
            expires_at = timezone.now() + timedelta(seconds=token_data['expires_in'])
        
        # Get or create token for this account type
        token, created = cls.objects.get_or_create(
            account_type=account_type,
            defaults={
                'access_token': token_data.get('access_token', ''),
                'token_type': token_data.get('token_type', 'bearer'),
                'expires_in': token_data.get('expires_in'),
                'scope': token_data.get('scope', ''),
                'expires_at': expires_at,
            }
        )
        
        # Update if token already exists
        if not created:
            token.access_token = token_data.get('access_token', '')
            token.token_type = token_data.get('token_type', 'bearer')
            token.expires_in = token_data.get('expires_in')
            token.scope = token_data.get('scope', '')
            token.expires_at = expires_at
            token.save()
        
        return token
