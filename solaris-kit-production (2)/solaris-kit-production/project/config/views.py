"""
Shared views (owner: Architect).

``SectionPlaceholderView`` is used ONLY by the initial skeleton of each app, so that
the site runs before the app's real pages exist. The developer of each app replaces
the skeleton ``urls.py`` with the real routes and stops using this view.
"""
from django.views.generic import TemplateView


class SectionPlaceholderView(TemplateView):
    template_name = "placeholder.html"
    section_title = "Раздел"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["section_title"] = self.section_title
        return context
