from .settings import *

DEBUG = True

for engine in TEMPLATES:
    if engine["BACKEND"] == "django.template.backends.django.DjangoTemplates":
        engine["APP_DIRS"] = False
        engine.setdefault("OPTIONS", {})["loaders"] = [
            "django.template.loaders.filesystem.Loader",
            "django.template.loaders.app_directories.Loader",
        ]
