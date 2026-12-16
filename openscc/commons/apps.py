from django.apps import AppConfig


class CommonsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "commons"
    verbose_name = "Configurações Globais e Controle de Acesso"

    def ready(self):
        from django.contrib.auth.models import User
        from .access import user_can_access_app

        def has_app_access(self, app_name):
            return user_can_access_app(self, app_name)

        User.add_to_class("has_app_access", has_app_access)
