"""Tests of the shared foundation: settings, login protection, roles, helpers (owner: Architect)."""
from decimal import Decimal
from io import StringIO

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.core.exceptions import PermissionDenied
from django.core.management import CommandError, call_command
from django.core.paginator import Paginator
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.views.defaults import permission_denied
from django.views.generic import View

from config.roles import (
    ALL_GROUPS,
    GROUP_MANAGER,
    GROUP_STOREKEEPER,
    GROUP_TECHNOLOGIST,
    StorekeeperRequiredMixin,
    ensure_roles,
    role_required,
    user_in_groups,
)
from config.seed_utils import SEED_BOT_USERNAME, get_seed_user
from config.templatetags.solaris_tags import money, qty, usd

User = get_user_model()

PASSWORD = "test-pass-12345"


class SettingsTests(TestCase):
    def test_database_is_postgresql(self):
        self.assertEqual(
            settings.DATABASES["default"]["ENGINE"], "django.db.backends.postgresql"
        )

    def test_three_business_apps_are_installed(self):
        names = settings.INSTALLED_APPS
        self.assertIn("warehouse.apps.WarehouseConfig", names)
        self.assertIn("production.apps.ProductionConfig", names)
        self.assertIn("sales.apps.SalesConfig", names)

    def test_login_required_middleware_is_enabled(self):
        self.assertIn(
            "django.contrib.auth.middleware.LoginRequiredMiddleware", settings.MIDDLEWARE
        )


class LoginProtectionTests(TestCase):
    protected_urls = (
        "sales:dashboard",
        "warehouse:material_list",
        "production:product_list",
    )

    def test_anonymous_is_redirected_to_login(self):
        for name in self.protected_urls:
            with self.subTest(url=name):
                url = reverse(name)
                response = self.client.get(url)
                self.assertRedirects(
                    response,
                    f"{reverse('login')}?next={url}",
                    fetch_redirect_response=False,
                )

    def test_login_page_is_open_for_anonymous(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Вход в систему")

    def test_successful_login_goes_to_dashboard(self):
        User.objects.create_user("anna", password=PASSWORD)
        response = self.client.post(
            reverse("login"), {"username": "anna", "password": PASSWORD}
        )
        self.assertRedirects(response, reverse("sales:dashboard"), fetch_redirect_response=False)

    def test_wrong_password_shows_error(self):
        User.objects.create_user("anna", password=PASSWORD)
        response = self.client.post(
            reverse("login"), {"username": "anna", "password": "wrong"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["user"].is_authenticated)

    def test_logout_requires_post_and_logs_out(self):
        user = User.objects.create_user("anna", password=PASSWORD)
        self.client.force_login(user)
        response = self.client.post(reverse("logout"))
        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertEqual(
            self.client.get(reverse("sales:dashboard")).status_code, 302
        )

    def test_authenticated_user_sees_all_menu_sections(self):
        user = User.objects.create_user("anna", password=PASSWORD)
        self.client.force_login(user)
        response = self.client.get(reverse("sales:dashboard"))
        self.assertEqual(response.status_code, 200)
        for title in ("Склад", "Производство", "Продажи"):
            self.assertContains(response, title)

    def test_admin_index_requires_staff(self):
        response = self.client.get(reverse("admin:index"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response["Location"])


class RolesTests(TestCase):
    def setUp(self):
        ensure_roles()
        self.storekeeper = User.objects.create_user("store", password=PASSWORD)
        self.storekeeper.groups.add(Group.objects.get(name=GROUP_STOREKEEPER))
        self.manager = User.objects.create_user("mgr", password=PASSWORD)
        self.manager.groups.add(Group.objects.get(name=GROUP_MANAGER))
        self.admin = User.objects.create_superuser("root", password=PASSWORD)
        self.nobody = User.objects.create_user("nobody", password=PASSWORD)

    def test_ensure_roles_creates_three_groups_once(self):
        self.assertEqual(Group.objects.filter(name__in=ALL_GROUPS).count(), 3)
        ensure_roles()
        self.assertEqual(Group.objects.filter(name__in=ALL_GROUPS).count(), 3)

    def test_group_names_match_the_specification(self):
        self.assertEqual(ALL_GROUPS, ("Кладовщик", "Технолог", "Менеджер"))
        self.assertEqual(GROUP_TECHNOLOGIST, "Технолог")

    def test_user_in_groups(self):
        self.assertTrue(user_in_groups(self.storekeeper, GROUP_STOREKEEPER))
        self.assertFalse(user_in_groups(self.storekeeper, GROUP_MANAGER))
        self.assertTrue(user_in_groups(self.storekeeper, GROUP_MANAGER, GROUP_STOREKEEPER))
        self.assertFalse(user_in_groups(self.nobody, *ALL_GROUPS))
        self.assertFalse(user_in_groups(AnonymousUser(), *ALL_GROUPS))
        self.assertFalse(user_in_groups(None, *ALL_GROUPS))

    def test_superuser_passes_every_role_check(self):
        for group_name in ALL_GROUPS:
            self.assertTrue(user_in_groups(self.admin, group_name))

    def _call_mixin_view(self, user):
        class DemoView(StorekeeperRequiredMixin, View):
            def get(self, request):
                return HttpResponse("ok")

        request = RequestFactory().get("/demo/")
        request.user = user
        return DemoView.as_view()(request)

    def test_mixin_redirects_anonymous_to_login(self):
        response = self._call_mixin_view(AnonymousUser())
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_mixin_gives_403_to_wrong_role(self):
        with self.assertRaises(PermissionDenied):
            self._call_mixin_view(self.manager)

    def test_mixin_allows_right_role_and_admin(self):
        self.assertEqual(self._call_mixin_view(self.storekeeper).status_code, 200)
        self.assertEqual(self._call_mixin_view(self.admin).status_code, 200)

    def test_role_required_decorator(self):
        @role_required(GROUP_MANAGER)
        def view(request):
            return HttpResponse("ok")

        request = RequestFactory().get("/demo/")
        request.user = self.manager
        self.assertEqual(view(request).status_code, 200)
        request.user = self.storekeeper
        with self.assertRaises(PermissionDenied):
            view(request)

    def test_context_processor_flags_and_label(self):
        self.client.force_login(self.storekeeper)
        context = self.client.get(reverse("sales:dashboard")).context
        self.assertTrue(context["can_manage_warehouse"])
        self.assertFalse(context["can_manage_production"])
        self.assertFalse(context["can_manage_sales"])
        self.assertEqual(context["user_role_label"], GROUP_STOREKEEPER)

        self.client.force_login(self.admin)
        context = self.client.get(reverse("sales:dashboard")).context
        self.assertTrue(context["can_manage_warehouse"])
        self.assertTrue(context["can_manage_production"])
        self.assertTrue(context["can_manage_sales"])
        self.assertEqual(context["user_role_label"], "Администратор")

    def test_forbidden_page_renders_custom_template_with_menu(self):
        request = RequestFactory().get("/demo/")
        request.user = self.manager
        request.resolver_match = None
        response = permission_denied(request, PermissionDenied())
        self.assertEqual(response.status_code, 403)
        content = response.content.decode()
        self.assertIn("Доступ запрещён", content)
        self.assertIn("Производство", content)  # the page keeps the shared layout and menu


class ManagementCommandTests(TestCase):
    def test_create_roles_command_is_idempotent(self):
        out = StringIO()
        call_command("create_roles", stdout=out)
        call_command("create_roles", stdout=out)
        self.assertEqual(Group.objects.filter(name__in=ALL_GROUPS).count(), 3)
        self.assertIn("Роли готовы", out.getvalue())

    @override_settings(DEBUG=True)
    def test_create_demo_users_creates_one_user_per_role(self):
        call_command("create_demo_users", stdout=StringIO())
        call_command("create_demo_users", stdout=StringIO())  # second run must not fail
        self.assertEqual(User.objects.count(), 4)
        self.assertTrue(User.objects.get(username="demo_admin").is_superuser)
        self.assertTrue(
            User.objects.get(username="manager").groups.filter(name=GROUP_MANAGER).exists()
        )
        self.assertTrue(
            User.objects.get(username="technologist")
            .groups.filter(name=GROUP_TECHNOLOGIST)
            .exists()
        )
        self.assertTrue(
            User.objects.get(username="storekeeper")
            .groups.filter(name=GROUP_STOREKEEPER)
            .exists()
        )

    @override_settings(DEBUG=False)
    def test_create_demo_users_refuses_without_debug(self):
        with self.assertRaises(CommandError):
            call_command("create_demo_users", stdout=StringIO())
        self.assertEqual(User.objects.count(), 0)


class SeedUserTests(TestCase):
    def test_prefers_named_user_then_superuser_then_bot(self):
        bot = get_seed_user()
        self.assertEqual(bot.username, SEED_BOT_USERNAME)
        self.assertFalse(bot.is_active)
        self.assertFalse(bot.has_usable_password())

        admin = User.objects.create_superuser("root", password=PASSWORD)
        self.assertEqual(get_seed_user(), admin)

        tech = User.objects.create_user("technologist", password=PASSWORD)
        self.assertEqual(get_seed_user("technologist"), tech)
        self.assertEqual(get_seed_user("does_not_exist"), admin)


class PaginationIncludeTests(TestCase):
    def _render(self, page_number, query=""):
        request = RequestFactory().get(f"/list/?{query}")
        page = Paginator(list(range(45)), settings.PAGINATE_BY).page(page_number)
        return render_to_string(
            "includes/pagination.html", {"page_obj": page, "request": request}
        )

    def test_page_size_is_ten(self):
        self.assertEqual(settings.PAGINATE_BY, 10)

    def test_links_keep_search_and_filter_parameters(self):
        html = self._render(2, "q=vitamin&supplier=3&page=2")
        self.assertIn("page=3", html)
        self.assertIn("q=vitamin", html)
        self.assertIn("supplier=3", html)

    def test_current_page_is_marked_and_single_page_is_hidden(self):
        self.assertIn('class="page-item active"', self._render(2))
        request = RequestFactory().get("/list/")
        page = Paginator(list(range(5)), settings.PAGINATE_BY).page(1)
        html = render_to_string("includes/pagination.html", {"page_obj": page, "request": request})
        self.assertNotIn("pagination", html)


class TemplateFilterTests(TestCase):
    def test_money_formats_with_thousands_and_currency(self):
        self.assertEqual(money(Decimal("1234567.5")), "1 234 567,50 сум")
        self.assertEqual(money(Decimal("0")), "0,00 сум")
        self.assertEqual(money(None), "—")

    def test_qty_strips_trailing_zeros(self):
        self.assertEqual(qty(Decimal("12.500")), "12,5")
        self.assertEqual(qty(Decimal("3.000")), "3")
        self.assertEqual(qty(Decimal("10")), "10")
        self.assertEqual(qty(Decimal("1250.250")), "1 250,25")
        self.assertEqual(qty(None), "—")

    def test_usd_formats_dollars(self):
        self.assertEqual(usd(Decimal("1234.5")), "$1\u00a0234,50")
        self.assertEqual(usd(Decimal("0.0125"), 4), "$0,0125")
        self.assertEqual(usd(Decimal("-3")), "-$3,00")
        self.assertEqual(usd(None), "—")


# ---------------------------------------------------------------------------
# Public media files (product images must be visible on the open showcase, AD-29)
# ---------------------------------------------------------------------------
class PublicMediaTests(TestCase):
    """
    Media files are served by Django only when DEBUG is on (local development). The test turns
    DEBUG on, reloads the URL configuration, and restores everything afterwards.
    """

    def setUp(self):
        import importlib
        import tempfile
        from pathlib import Path

        from django.urls import clear_url_caches

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        (Path(self._tmp.name) / "products").mkdir()
        (Path(self._tmp.name) / "products" / "demo.txt").write_text("picture", encoding="utf-8")

        override = override_settings(DEBUG=True, MEDIA_ROOT=self._tmp.name)
        override.enable()

        import config.urls

        importlib.reload(config.urls)
        clear_url_caches()

        def restore():
            override.disable()
            importlib.reload(config.urls)
            clear_url_caches()

        self.addCleanup(restore)

    def test_anonymous_visitor_can_open_a_media_file(self):
        response = self.client.get("/media/products/demo.txt")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"picture")

    def test_pages_are_still_closed_to_anonymous_visitors(self):
        response = self.client.get(reverse("warehouse:material_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_missing_media_file_is_404_not_a_redirect(self):
        self.assertEqual(self.client.get("/media/products/none.png").status_code, 404)


class LoginPageTests(TestCase):
    def test_login_page_opens_even_if_the_showcase_route_does_not_exist_yet(self):
        # The link to ``sales:showcase`` is optional: it must not break the login page.
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Вход в систему")


class EmailSettingsTests(TestCase):
    def test_default_backend_is_console_when_nothing_is_configured(self):
        import importlib
        import os
        from unittest import mock

        import config.settings as project_settings

        keys = ("EMAIL_BACKEND", "EMAIL_HOST", "EMAIL_PORT", "EMAIL_USE_TLS", "DEFAULT_FROM_EMAIL")
        clean_env = {key: value for key, value in os.environ.items() if key not in keys}
        try:
            with mock.patch.dict(os.environ, clean_env, clear=True):
                reloaded = importlib.reload(project_settings)
                self.assertEqual(reloaded.EMAIL_BACKEND, "django.core.mail.backends.console.EmailBackend")
                self.assertEqual(reloaded.EMAIL_PORT, 25)
                self.assertFalse(reloaded.EMAIL_USE_TLS)
            with mock.patch.dict(os.environ, {**clean_env, "EMAIL_PORT": "587", "EMAIL_USE_TLS": "True"}, clear=True):
                reloaded = importlib.reload(project_settings)
                self.assertEqual(reloaded.EMAIL_PORT, 587)
                self.assertTrue(reloaded.EMAIL_USE_TLS)
        finally:
            importlib.reload(project_settings)
