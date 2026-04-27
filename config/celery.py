import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')

app = Celery('snews')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()

# Top-level tasks package (not a Django app, so explicit include is needed)
app.conf.imports = ('tasks.scrape', 'tasks.dedup', 'tasks.rewrite', 'tasks.discover')
