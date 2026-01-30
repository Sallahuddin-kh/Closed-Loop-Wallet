from drf_spectacular.extensions import OpenApiAuthenticationExtension
from api.authentication import ClerkJWTAuthentication


class ClerkJWTAuthenticationScheme(OpenApiAuthenticationExtension):
    """
    OpenAPI extension for ClerkJWTAuthentication
    This tells drf-spectacular how to document our custom authentication
    """
    target_class = ClerkJWTAuthentication
    name = 'Bearer'

    def get_security_definition(self, auto_schema):
        """
        Return the security scheme definition for Bearer JWT authentication
        """
        return {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'JWT',
            'description': 'JWT token obtained from /api/auth/signin/ or /api/auth/signup/. Enter token without "Bearer " prefix.',
        }
