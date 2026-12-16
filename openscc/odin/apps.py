from django.apps import AppConfig


class OdinConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'odin'

    def ready(self):
        # Registra os signals do funil de candidatos
        from . import signals  # noqa: F401
