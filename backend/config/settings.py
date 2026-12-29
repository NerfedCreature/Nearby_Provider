import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/
FRONTEND_DIR = BASE_DIR.parent / "frontend"

# Local work: set DEBUG=1. Otherwise SECRET_KEY must be set.
DEBUG = os.environ.get("DEBUG") == "1"
SECRET_KEY = "dev-only-not-secret" if DEBUG else os.environ["SECRET_KEY"]
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

INSTALLED_APPS = [
    "django.contrib.staticfiles",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# HTML files live in frontend/templates
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [FRONTEND_DIR / "templates"],
    },
]

# CSS and images live in frontend/static
STATIC_URL = "static/"
STATICFILES_DIRS = [FRONTEND_DIR / "static"]
