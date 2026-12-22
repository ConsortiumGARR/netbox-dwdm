"""Template tags of the plugin."""

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from utilities.querydict import prepare_cloned_fields

register = template.Library()


@register.simple_tag
def dwdm_static(path):
    """
    The URL of one of the plugin's static files, with its modification time as `?v=`: a browser
    fetches the file again whenever it changes, instead of running an old copy against new data.
    """
    url = static(path)
    found = finders.find(path)
    if not found:
        return url
    from os.path import getmtime

    return f"{url}?v={int(getmtime(found))}"


@register.filter
def clone_query(instance):
    """The query string that opens an add form filled in from `instance`, as its Clone button does."""
    return prepare_cloned_fields(instance).urlencode()


@register.filter
def thz(mhz):
    """A frequency kept in MHz, shown in THz to the MHz."""
    from ..units import mhz_to_thz

    return mhz_to_thz(mhz)
