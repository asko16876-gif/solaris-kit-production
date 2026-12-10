"""
Role helpers shared by all apps (owner: Architect).

Roles are implemented with the standard Django ``Group`` model. The Administrator
is any user with ``is_superuser=True`` and always passes every role check.

Typical usage in class-based views::

    from config.roles import StorekeeperRequiredMixin

    class SupplierCreateView(StorekeeperRequiredMixin, CreateView):
        ...

Typical usage in function-based views::

    from config.roles import GROUP_TECHNOLOGIST, role_required

    @role_required(GROUP_TECHNOLOGIST)
    def my_view(request):
        ...

Typical usage in templates (provided by config.context_processors.roles)::

    {% if can_manage_warehouse %} ... {% endif %}

Pages are readable by every authenticated user. Only create/update/delete
operations are restricted (see docs/INTEGRATION_CONTRACTS.md, section "Roles").
"""
from functools import wraps

from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied

GROUP_STOREKEEPER = "Кладовщик"
GROUP_TECHNOLOGIST = "Технолог"
GROUP_MANAGER = "Менеджер"

ALL_GROUPS = (GROUP_STOREKEEPER, GROUP_TECHNOLOGIST, GROUP_MANAGER)

ADMIN_LABEL = "Администратор"


def ensure_roles():
    """
    Create the three role groups if they do not exist yet.

    Returns a list of ``(group, created)`` tuples. Safe to call many times.
    Tests of any app can call it in ``setUp`` to get the groups.
    """
    return [Group.objects.get_or_create(name=name) for name in ALL_GROUPS]


def user_in_groups(user, *group_names):
    """True if the user is a superuser or belongs to at least one of the groups."""
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return user.groups.filter(name__in=group_names).exists()


class RoleRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    """
    Allow access only to the listed groups (and superusers).

    Anonymous users are redirected to the login page; authenticated users
    without the required role get HTTP 403 (templates/403.html).
    """

    allowed_groups = ()

    def test_func(self):
        return user_in_groups(self.request.user, *self.allowed_groups)


class StorekeeperRequiredMixin(RoleRequiredMixin):
    allowed_groups = (GROUP_STOREKEEPER,)


class TechnologistRequiredMixin(RoleRequiredMixin):
    allowed_groups = (GROUP_TECHNOLOGIST,)


class SalesManagerRequiredMixin(RoleRequiredMixin):
    allowed_groups = (GROUP_MANAGER,)


def role_required(*group_names):
    """Decorator for function-based views: 403 unless the user has one of the roles."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not user_in_groups(request.user, *group_names):
                raise PermissionDenied
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
