from django.apps import AppConfig


class TopicsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.topics'

    def ready(self):
        import apps.topics.signals  # noqa: F401
