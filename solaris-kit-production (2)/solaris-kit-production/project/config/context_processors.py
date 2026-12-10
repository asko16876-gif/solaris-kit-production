"""Template context processors (owner: Architect)."""
from .roles import (
    ADMIN_LABEL,
    GROUP_MANAGER,
    GROUP_STOREKEEPER,
    GROUP_TECHNOLOGIST,
)


def roles(request):
    """
    Expose role flags to every template so pages can hide buttons the user cannot use.

    Variables: ``can_manage_warehouse``, ``can_manage_production``,
    ``can_manage_sales`` and ``user_role_label`` (text for the navbar).
    One database query per request at most.
    """
    user = getattr(request, "user", None)
    context = {
        "can_manage_warehouse": False,
        "can_manage_production": False,
        "can_manage_sales": False,
        "user_role_label": "",
    }
    if user is None or not user.is_authenticated:
        return context

    if user.is_superuser:
        context.update(
            can_manage_warehouse=True,
            can_manage_production=True,
            can_manage_sales=True,
            user_role_label=ADMIN_LABEL,
        )
        return context

    names = set(user.groups.values_list("name", flat=True))
    context.update(
        can_manage_warehouse=GROUP_STOREKEEPER in names,
        can_manage_production=GROUP_TECHNOLOGIST in names,
        can_manage_sales=GROUP_MANAGER in names,
        user_role_label=", ".join(sorted(names)) or "без роли",
    )
    return context
