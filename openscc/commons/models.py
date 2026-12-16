from django.db import models
from django.contrib.auth.models import Group


class AppAccessConfig(models.Model):
    """
    Configuração centralizada de controle de acesso por aplicativo/módulo.
    Permite definir dinamicamente quais grupos de usuários podem acessar cada app
    (Mimir, Odin e futuros apps do OpenSCC).
    """
    app_name = models.SlugField(
        max_length=100,
        unique=True,
        verbose_name="Identificador do App (app_name)",
        help_text="Nome técnico do app/namespace Django (ex: mimir, odin, thor).",
    )
    display_name = models.CharField(
        max_length=120,
        verbose_name="Nome de Exibição",
        help_text="Nome amigável exibido nos menus e mensagens (ex: Mimir, Odin).",
    )
    description = models.TextField(
        blank=True,
        verbose_name="Descrição",
        help_text="Breve descrição da finalidade do aplicativo.",
    )
    url_prefix = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Prefixo de URL",
        help_text="Ex: /mimir/ ou /odin/. Opcional quando o app define app_name nas URLs.",
    )
    home_url_name = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Nome da Rota Inicial",
        help_text="Nome da URL para o menu (ex: mimir:home, odin:dashboard).",
    )
    icon_class = models.CharField(
        max_length=100,
        default="fas fa-cubes",
        verbose_name="Classe do Ícone",
        help_text="Classe FontAwesome para exibição no menu (ex: fas fa-brain, fas fa-compass).",
    )
    ativo = models.BooleanField(
        default=True,
        verbose_name="App Ativo",
        help_text="Se desmarcado, apenas superusuários podem acessar o app.",
    )
    acesso_publico = models.BooleanField(
        default=False,
        verbose_name="Acesso Público (sem login)",
        help_text="Se marcado, qualquer visitante (mesmo sem login) pode acessar este app.",
    )
    permitir_qualquer_autenticado = models.BooleanField(
        default=False,
        verbose_name="Permitir qualquer usuário logado",
        help_text="Se marcado, qualquer usuário autenticado pode acessar sem exigir grupo específico.",
    )
    grupos_autorizados = models.ManyToManyField(
        Group,
        blank=True,
        related_name="apps_autorizados",
        verbose_name="Grupos Autorizados",
        help_text="Grupos do Django que possuem permissão para acessar este aplicativo.",
    )
    rotas_publicas = models.TextField(
        blank=True,
        verbose_name="Rotas Públicas / Exceções",
        help_text=(
            "Uma rota por linha que permanece acessível sem restrição de grupo. "
            "Aceita nome completo da rota (ex: odin:campaign_landing) ou prefixo de URL (ex: /odin/inscricao/)."
        ),
    )
    mostrar_no_menu = models.BooleanField(
        default=True,
        verbose_name="Exibir no Menu",
        help_text="Exibe automaticamente o link deste app no menu para usuários autorizados.",
    )
    ordem_menu = models.PositiveIntegerField(
        default=10,
        verbose_name="Ordem no Menu",
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Controle de Acesso de App"
        verbose_name_plural = "Controle de Acesso de Apps"
        ordering = ["ordem_menu", "display_name"]

    def __str__(self):
        return f"{self.display_name} ({self.app_name})"

    def get_normalized_prefix(self):
        prefix = (self.url_prefix or "").strip()
        if not prefix:
            return ""
        if not prefix.startswith("/"):
            prefix = "/" + prefix
        if not prefix.endswith("/"):
            prefix = prefix + "/"
        return prefix

    def get_public_routes_list(self):
        if not self.rotas_publicas:
            return []
        return [line.strip() for line in self.rotas_publicas.splitlines() if line.strip()]

    def is_route_public(self, request_path, view_name=None):
        """Verifica se o path ou view_name está nas exceções públicas deste app."""
        public_entries = self.get_public_routes_list()
        if not public_entries:
            return False
        for entry in public_entries:
            if entry.startswith("/"):
                if request_path.startswith(entry):
                    return True
            elif view_name and view_name == entry:
                return True
        return False

    def user_has_access(self, user):
        """Avalia se o usuário informado tem permissão de acesso a este app."""
        if user and getattr(user, "is_authenticated", False) and getattr(user, "is_superuser", False):
            return True

        if not self.ativo:
            return False

        if self.acesso_publico:
            return True

        if not user or not getattr(user, "is_authenticated", False):
            return False

        if self.permitir_qualquer_autenticado:
            return True

        allowed_ids = list(self.grupos_autorizados.values_list("id", flat=True))
        if not allowed_ids:
            return False
        return user.groups.filter(id__in=allowed_ids).exists()
