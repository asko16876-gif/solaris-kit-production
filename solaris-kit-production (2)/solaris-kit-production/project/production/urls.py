"""Initial skeleton: the owner of this app replaces this file. Keep ``app_name`` and the entry route name."""
from django.urls import path

from config.views import SectionPlaceholderView

app_name = "production"

urlpatterns = [
    # Entry point of the "Производство" menu. The real implementation MUST keep this URL name.
    path("", SectionPlaceholderView.as_view(section_title="Производство"), name="product_list"),
]
