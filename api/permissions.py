from rest_framework import permissions


class IsAdminUser(permissions.BasePermission):
    """
    Only allow access to users with role 'admin'.
    """

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        return getattr(request.user, 'role', None) == 'admin'
