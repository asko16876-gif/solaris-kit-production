"""
Root URL configuration (owner: Architect).

All three business apps are mounted here in advance, so Production and Sales
developers never need to touch this file. Each app exposes its own ``urls.py``
with ``app_name`` set (namespaces: warehouse, production, sales).

Reserved top-level prefixes: admin/, accounts/, warehouse/, production/, media/, static/.
The Sales app owns the site root: the dashboard lives at "/" (name ``sales:dashboard``)
and the Sales routes ``clients/``, ``orders/`` and ``reports/`` are defined in sales/urls.py.
"""
import re

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.urls import include, path, re_path
from django.views.static import serve

admin.site.site_header = "Solaris — администрирование"
admin.site.site_title = "Solaris"
admin.site.index_title = "Управление данными"

urlpatterns = [
    path("admin/", admin.site.urls),
    # The only page that is open to anonymous users (see LoginRequiredMiddleware in settings).
    path(
        "accounts/login/",
        login_not_required(
            auth_views.LoginView.as_view(
                template_name="registration/login.html",
                redirect_authenticated_user=True,
            )
        ),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("warehouse/", include("warehouse.urls")),
    path("production/", include("production.urls")),
    path("", include("sales.urls")),
]

if settings.DEBUG:
    # Local development only: serve uploaded product images from MEDIA_ROOT.
    # The view is opened to anonymous visitors on purpose: the public showcase
    # (sales:showcase, AD-29) shows product pictures. Keep nothing but product images in media/.
    urlpatterns += [
        re_path(
            r"^%s(?P<path>.*)$" % re.escape(settings.MEDIA_URL.lstrip("/")),
            login_not_required(serve),
            {"document_root": settings.MEDIA_ROOT},
        ),
    ]
