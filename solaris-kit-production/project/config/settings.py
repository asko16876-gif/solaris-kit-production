"""
Django settings for the Solaris project (vitamin production management).

Owner: Architect (see docs/FILE_OWNERSHIP.md). Other developers must NOT edit this file.
All secrets and machine-specific values are read from the local ``.env`` file.
"""
import os
from pathlib import Path

from django.contrib.messages import constants as message_constants
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load variables from <project root>/.env (the file is NOT stored in Git).
load_dotenv(BASE_DIR / ".env")


def get_env(name, default=None, required=False):
    """Return an environment variable or raise a clear error if it is required."""
    value = os.environ.get(name, default)
    if required and (value is None or value == ""):
        raise ImproperlyConfigured(
            f"Environment variable {name} is not set. Copy .env.example to .env "
            f"and fill it in (see README.md)."
        )
    return value


def get_bool(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def get_list(name, default=""):
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
SECRET_KEY = get_env("SECRET_KEY", required=True)
DEBUG = get_bool("DEBUG", default=False)
ALLOWED_HOSTS = get_list("ALLOWED_HOSTS", default="127.0.0.1,localhost")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Shared project code: roles, template tags, form mixins (owner: Architect).
    "config",
    # Business apps. Order matches the dependency direction:
    # warehouse <- production <- sales
    "warehouse.apps.WarehouseConfig",
    "production.apps.ProductionConfig",
    "sales.apps.SalesConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Every page requires login unless a view is explicitly marked with
    # @login_not_required (only the login page is). Available since Django 5.1.
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # Adds can_manage_warehouse / can_manage_production / can_manage_sales.
                "config.context_processors.roles",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Database: PostgreSQL ONLY (SQLite is forbidden by the project requirements)
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": get_env("DB_NAME", required=True),
        "USER": get_env("DB_USER", required=True),
        "PASSWORD": get_env("DB_PASSWORD", default=""),
        "HOST": get_env("DB_HOST", default="localhost"),
        "PORT": get_env("DB_PORT", default="5432"),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "sales:dashboard"
LOGOUT_REDIRECT_URL = "login"

# ---------------------------------------------------------------------------
# Internationalisation: UI is in Russian, code and comments are in English.
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "ru"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static and media files
# ---------------------------------------------------------------------------
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------------------
# E-mail: notifications to administrators (for example, about registered returns).
# By default every message is PRINTED TO THE CONSOLE (the window with ``runserver``),
# so no mail server is needed. To send real mail, set EMAIL_BACKEND and the EMAIL_* values in .env.
# ---------------------------------------------------------------------------
EMAIL_BACKEND = get_env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = get_env("EMAIL_HOST", default="localhost")
EMAIL_PORT = int(get_env("EMAIL_PORT", default="25"))
EMAIL_HOST_USER = get_env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = get_env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = get_bool("EMAIL_USE_TLS", default=False)
DEFAULT_FROM_EMAIL = get_env("DEFAULT_FROM_EMAIL", default="Solaris <noreply@solaris.local>")

# ---------------------------------------------------------------------------
# Messages: map Django's "error" level to Bootstrap's "danger" alert class.
# ---------------------------------------------------------------------------
MESSAGE_TAGS = {
    message_constants.DEBUG: "secondary",
    message_constants.INFO: "info",
    message_constants.SUCCESS: "success",
    message_constants.WARNING: "warning",
    message_constants.ERROR: "danger",
}

# ---------------------------------------------------------------------------
# Project-wide constants used by all apps (see docs/INTEGRATION_CONTRACTS.md)
# ---------------------------------------------------------------------------
PAGINATE_BY = 10  # list pages show 10 records per page
EXPIRY_WARNING_DAYS = 30  # "expires soon" window for raw material receipts
# Customer-facing prices and sales amounts are in sums (label used by the ``money`` filter).
# Raw material purchases are in US dollars (``usd`` filter); the exchange rate is entered
# by hand with every receipt, never stored here (see docs/ARCHITECTURAL_DECISIONS.md, AD-12).
CURRENCY_LABEL = "сум"
