from django.contrib import admin
from .models import AppAccessConfig


@admin.register(AppAccessConfig)
class AppAccessConfigAdmin(admin.ModelAdmin):
    list_display = (
        "display_name",
        "app_name",
        "url_prefix",
        "ativo",
        "acesso_publico",
        "permitir_qualquer_autenticado",
        "mostrar_no_menu",
        "ordem_menu",
        "listar_grupos",
    )
    list_filter = (
        "ativo",
        "acesso_publico",
        "permitir_qualquer_autenticado",
        "mostrar_no_menu",
        "grupos_autorizados",
    )
    search_fields = ("app_name", "display_name", "description", "url_prefix", "home_url_name")
    filter_horizontal = ("grupos_autorizados",)
    ordering = ("ordem_menu", "display_name")

    fieldsets = (
        (
            "Identificação do Aplicativo",
            {
                "fields": (
                    "app_name",
                    "display_name",
                    "description",
                    "url_prefix",
                    "home_url_name",
                    "icon_class",
                )
            },
        ),
        (
            "Regras de Acesso",
            {
                "fields": (
                    "ativo",
                    "acesso_publico",
                    "permitir_qualquer_autenticado",
                    "grupos_autorizados",
                    "rotas_publicas",
                )
            },
        ),
        (
            "Exibição no Menu",
            {
                "fields": (
                    "mostrar_no_menu",
                    "ordem_menu",
                )
            },
        ),
    )

    @admin.display(description="Grupos Autorizados")
    def listar_grupos(self, obj):
        if obj.acesso_publico:
            return "Público (todos)"
        if obj.permitir_qualquer_autenticado:
            return "Qualquer usuário logado"
        nomes = list(obj.grupos_autorizados.values_list("name", flat=True))
        return ", ".join(nomes) if nomes else "Apenas superusuários"
