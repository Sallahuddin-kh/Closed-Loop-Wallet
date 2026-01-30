from rest_framework import status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiResponse

from ..serializers import (
    SignUpSerializer,
    SignInSerializer,
    RefreshTokenSerializer,
    UserSerializer,
)
from ..authentication import ClerkJWTAuthentication


class SignUpView(APIView):
    """
    User signup endpoint
    Creates a new user in Clerk and Django
    Returns JWT tokens for immediate API access
    """

    authentication_classes = []  # No authentication required
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=SignUpSerializer,
        responses={
            201: OpenApiResponse(
                response=UserSerializer,
                description='User created successfully',
            ),
            400: OpenApiResponse(description='Invalid input data'),
        },
        tags=['Authentication'],
    )
    def post(self, request):
        from ..utils import generate_jwt_token, generate_refresh_token

        serializer = SignUpSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            user_serializer = UserSerializer(user)

            # Generate tokens for immediate API access
            access_token = generate_jwt_token(user)
            refresh_token = generate_refresh_token(user)

            return Response(
                {
                    'message': 'User created successfully',
                    'user': user_serializer.data,
                    'access_token': access_token,
                    'refresh_token': refresh_token,
                    'token_type': 'Bearer',
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class SignInView(APIView):
    """
    User signin endpoint
    Validates user credentials and returns JWT tokens
    Use the returned access_token in the Authorization header for protected endpoints
    """

    authentication_classes = []  # No authentication required
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=SignInSerializer,
        responses={
            200: OpenApiResponse(
                response=UserSerializer,
                description='Sign in successful',
            ),
            400: OpenApiResponse(description='Invalid credentials'),
        },
        tags=['Authentication'],
    )
    def post(self, request):
        serializer = SignInSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.validated_data['user']
            user_serializer = UserSerializer(user)
            return Response(
                {
                    'message': 'Sign in successful',
                    'user': user_serializer.data,
                    'access_token': serializer.validated_data['access_token'],
                    'refresh_token': serializer.validated_data['refresh_token'],
                    'token_type': 'Bearer',
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class RefreshTokenView(APIView):
    """
    Refresh JWT token endpoint
    Validates refresh token and returns new access token
    """

    authentication_classes = []  # No authentication required (token is in request body)
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=RefreshTokenSerializer,
        responses={
            200: OpenApiResponse(
                response=UserSerializer,
                description='Token refreshed successfully',
            ),
            400: OpenApiResponse(description='Invalid refresh token'),
        },
        tags=['Authentication'],
    )
    def post(self, request):
        serializer = RefreshTokenSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.validated_data['user']
            user_serializer = UserSerializer(user)
            return Response(
                {
                    'message': 'Token refreshed successfully',
                    'user': user_serializer.data,
                    'access_token': serializer.validated_data['access_token'],
                    'token_type': 'Bearer',
                },
                status=status.HTTP_200_OK,
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UserProfileView(APIView):
    """
    Get current user profile
    Requires authentication via JWT token
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        responses={
            200: OpenApiResponse(
                response=UserSerializer,
                description='User profile',
            ),
            401: OpenApiResponse(description='Unauthorized'),
        },
        tags=['User'],
    )
    def get(self, request):
        serializer = UserSerializer(request.user)
        return Response(serializer.data, status=status.HTTP_200_OK)

