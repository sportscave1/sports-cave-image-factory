"""Re-read OS accounts on every request, tool call and execution boundary."""
from .common import enabled

class Access:
    def __init__(self, users=None):
        self.users = users

    def user(self, user_id, *, session_version=None):
        import os_accounts
        users = self.users or os_accounts.DEFAULT_STORE
        user = users.get_user(str(user_id))
        if not user or str(user.get("id")) != str(user_id) or not os_accounts.account_is_active(user) or user.get("legacy"):
            raise PermissionError("An active individual OS account is required.")
        if session_version is not None and int(user.get("session_version", 1)) != int(session_version):
            raise PermissionError("Your session was revoked. Sign in again.")
        return user

    def require(self, user_id, route, *, admin=False):
        import os_accounts
        user = self.user(user_id)
        if not os_accounts.can_access_page(user, route) or (admin and not os_accounts.is_admin(user)):
            raise PermissionError("You do not have permission for this operation.")
        return user

    def visible(self, user_id, route):
        try:
            self.require(user_id, route)
            return True
        except PermissionError:
            return False
