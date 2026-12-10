"""
Shared form helpers (owner: Architect).

``BootstrapFormMixin`` gives every form the same Bootstrap 5 look, so the three
apps look consistent without each developer styling widgets by hand::

    class SupplierForm(BootstrapFormMixin, forms.ModelForm):
        ...

For inline formsets pass ``form=MyBootstrapForm`` to ``inlineformset_factory``.
"""
from django import forms


class BootstrapFormMixin:
    """Add Bootstrap 5 CSS classes to all widgets and mark invalid fields."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css_class = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css_class = "form-select"
            elif isinstance(widget, forms.FileInput):
                css_class = "form-control"
            else:
                css_class = "form-control"
            existing = widget.attrs.get("class", "")
            widget.attrs["class"] = f"{existing} {css_class}".strip()

    def is_valid(self):
        valid = super().is_valid()
        if not valid:
            for name in self.errors:
                field = self.fields.get(name)
                if field is not None:
                    classes = field.widget.attrs.get("class", "")
                    if "is-invalid" not in classes:
                        field.widget.attrs["class"] = f"{classes} is-invalid".strip()
        return valid
