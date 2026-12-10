"""Initial skeleton: the owner of this app replaces this file. Keep ``app_name`` and the entry route names."""
from django.urls import path

from config.views import SectionPlaceholderView

app_name = "sales"

urlpatterns = [
    # Dashboard = site root. The real implementation MUST keep this URL name and the empty route.
    path("", SectionPlaceholderView.as_view(section_title="Главная"), name="dashboard"),
]
