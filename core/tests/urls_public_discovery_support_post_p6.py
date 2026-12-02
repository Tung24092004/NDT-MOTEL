"""Test-only URL configuration that serves fixture media for browser QA."""

from django.conf import settings
from django.urls import re_path
from django.views.static import serve

from motel_management.urls import urlpatterns as project_urlpatterns


urlpatterns = [
    re_path(
        r"^media/(?P<path>.*)$",
        serve,
        {"document_root": settings.MEDIA_ROOT},
    ),
    *project_urlpatterns,
]
