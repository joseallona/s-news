from pathlib import Path
from decouple import config, Csv

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = config('SECRET_KEY')
DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost', cast=Csv())

INSTALLED_APPS = [
    'unfold',
    'unfold.contrib.filters',
    'unfold.contrib.forms',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'django_celery_beat',
    'django_celery_results',
    'django_extensions',
    'apps.topics',
    'apps.sources',
    'apps.articles',
    'apps.jobs',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='snews'),
        'USER': config('DB_USER', default='snews'),
        'PASSWORD': config('DB_PASSWORD', default='snews'),
        'HOST': config('DB_HOST', default='db'),
        'PORT': config('DB_PORT', default='5432'),
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'es-es'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Unfold admin
UNFOLD = {
    "SITE_TITLE": "s-news",
    "SITE_HEADER": "s-news",
    "SITE_SUBHEADER": "Panel de Control",
    "SITE_URL": "/",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": False,
    "SIDEBAR": {
        "show_search": True,
        "show_all_applications": False,
        "navigation": [
            {
                "title": "Contenido",
                "items": [
                    {"title": "Artículos", "icon": "article", "link": "/admin/articles/article/"},
                    {"title": "Temas", "icon": "topic", "link": "/admin/topics/topic/"},
                    {"title": "Fuentes", "icon": "rss_feed", "link": "/admin/sources/source/"},
                ],
            },
            {
                "title": "Monitoreo",
                "items": [
                    {"title": "Trabajos de scraping", "icon": "schedule", "link": "/admin/jobs/scrapejob/"},
                    {"title": "API Keys", "icon": "key", "link": "/admin/jobs/apikey/"},
                    {"title": "Proxies", "icon": "router", "link": "/admin/sources/proxy/"},
                ],
            },
            {
                "title": "Tareas",
                "items": [
                    {"title": "Tareas periódicas", "icon": "timer", "link": "/admin/django_celery_beat/periodictask/"},
                    {"title": "Resultados", "icon": "check_circle", "link": "/admin/django_celery_results/taskresult/"},
                ],
            },
        ],
    },
}

# Celery
CELERY_BROKER_URL = config('REDIS_URL', default='redis://redis:6379/0')
CELERY_RESULT_BACKEND = 'django-db'
CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_STORE_ERRORS_EVEN_IF_IGNORED = True
DJANGO_CELERY_RESULTS_TASK_ID_MAX_LENGTH = 191

# Ollama
OLLAMA_URL = config('OLLAMA_URL', default='http://ollama:11434')
OLLAMA_MODEL = config('OLLAMA_MODEL', default='qwen2.5:14b')
OLLAMA_MODEL_FAST = config('OLLAMA_MODEL_FAST', default='qwen2.5:3b')

# MinIO
MINIO_URL = config('MINIO_URL', default='http://minio:9000')
MINIO_ACCESS_KEY = config('MINIO_ACCESS_KEY', default='snews')
MINIO_SECRET_KEY = config('MINIO_SECRET_KEY', default='snews1234')
MINIO_BUCKET = config('MINIO_BUCKET', default='snews-images')
MINIO_PUBLIC_URL = config('MINIO_PUBLIC_URL', default='http://localhost:9000')

# DRF
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [],
    'DEFAULT_PERMISSION_CLASSES': [],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
}
