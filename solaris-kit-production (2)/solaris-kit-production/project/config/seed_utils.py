"""
Helpers for the ``seed_*`` management commands (owner: Architect).

Seed commands need a User to put into fields such as ``created_by`` or
``manager``. Use ``get_seed_user`` so that all seed commands behave the same.
"""
from django.contrib.auth import get_user_model

SEED_BOT_USERNAME = "seed_bot"


def get_seed_user(preferred_username=None):
    """
    Return a user for seeded records.

    Order of preference:
    1. the user with ``preferred_username`` (for example the demo "technologist");
    2. the first superuser;
    3. an inactive technical user ``seed_bot`` (created on demand, cannot log in).
    """
    user_model = get_user_model()
    if preferred_username:
        user = user_model.objects.filter(username=preferred_username).first()
        if user is not None:
            return user
    user = user_model.objects.filter(is_superuser=True).order_by("pk").first()
    if user is not None:
        return user
    user, created = user_model.objects.get_or_create(
        username=SEED_BOT_USERNAME, defaults={"is_active": False}
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user
