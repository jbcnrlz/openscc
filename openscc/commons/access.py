from functools import wraps
from pathlib import Path
from urllib.parse import quote

from django.apps import apps as django_apps
from django.conf import settings
from django.contrib.auth.mixins import AccessMixin
from django.db.models import Q
from django.db.utils import OperationalError, ProgrammingError
from django.http import JsonResponse
from django.shortcuts import redirect, resolve_url
from django.urls import NoReverseMatch, Resolver404, resolve, reverse


# Fallback utilizado apenas caso as migrations de commons ainda não tenham sido aplicadas
DEFAULT_APP_GROUPS = {
    "mimir": ["Professor", "Aluno", "Tutor"],
    "odin": ["Professor", "Coordenador", "Aluno", "CEPE"],
}

# Prefixos de URL que nunca devem ser bloqueados pelo controle de acesso de apps
ALWAYS_PUBLIC_PREFIXES = (
    "/admin/",
    "/accounts/",
    "/login",
    "/logout",
    "/static/",
    "/media/",
    "/acesso-negado/",
    "/acesso-apps/",
    "/painel-admin/",
)

# View names que nunca devem ser bloqueadas pelo middleware de app
ALWAYS_PUBLIC_VIEW_NAMES = {
    "login",
    "logout",
    "submission:login",
    "submission:logout",
    "submission:createUser",
    "commons:acesso_negado",
    "commons:gerenciar_acesso_apps",
    "commons:salvar_app_config",
    "commons:excluir_app_config",
    "commons:criar_grupo_rapido",
    "mimir:baixarConfigSEB",
}

# Apps internos/infra que não entram na autodescoberta de apps de negócio
SYSTEM_EXCLUDED_APPS = {
    "commons",
    "admin",
    "auth",
    "contenttypes",
    "sessions",
    "messages",
    "staticfiles",
    "widget_tweaks",
}


def _get_model():
    from .models import AppAccessConfig
    return AppAccessConfig


def _user_in_group_names_ci(user, names):
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    if not names:
        return False
    q = Q()
    for name in names:
        q |= Q(name__iexact=name)
    return user.groups.filter(q).exists()


def get_app_config(app_name):
    """Retorna a configuração AppAccessConfig para o app_name informado, ou None."""
    if not app_name:
        return None
    AppAccessConfig = _get_model()
    try:
        return (
            AppAccessConfig.objects.prefetch_related("grupos_autorizados")
            .filter(app_name__iexact=app_name)
            .first()
        )
    except (OperationalError, ProgrammingError):
        return None


def get_all_app_configs():
    """Retorna todas as configurações cadastradas de forma segura."""
    AppAccessConfig = _get_model()
    try:
        return list(
            AppAccessConfig.objects.prefetch_related("grupos_autorizados").all()
        )
    except (OperationalError, ProgrammingError):
        return []


def resolve_app_config_for_request(request):
    """
    Identifica qual AppAccessConfig corresponde à requisição atual.
    Prioriza o namespace/app_name resolvido pelo URLconf e usa url_prefix como fallback.
    Retorna (config, view_name).
    """
    path = request.path_info or request.path or "/"
    resolved_app_name = None
    view_name = None

    try:
        match = resolve(path)
        resolved_app_name = match.app_name or None
        view_name = match.view_name or None
    except Resolver404:
        pass

    configs = get_all_app_configs()
    if not configs:
        return None, view_name

    # 1. Correspondência exata pelo app_name da rota resolvida
    if resolved_app_name:
        for cfg in configs:
            if cfg.app_name.lower() == resolved_app_name.lower():
                return cfg, view_name

    # 2. Fallback por prefixo de URL (ignora '/' raiz para não capturar outros apps)
    best_match = None
    best_len = 0
    for cfg in configs:
        prefix = cfg.get_normalized_prefix()
        if prefix and prefix != "/":
            if path.startswith(prefix) or (path + "/") == prefix:
                if len(prefix) > best_len:
                    best_match = cfg
                    best_len = len(prefix)

    return best_match, view_name


def user_can_access_app(user, app_name):
    """
    Verifica se o usuário pode acessar o app especificado.
    Consulta AppAccessConfig no banco; faz fallback seguro caso a tabela ainda não exista.
    """
    if user and getattr(user, "is_authenticated", False) and getattr(user, "is_superuser", False):
        return True

    AppAccessConfig = _get_model()
    try:
        cfg = (
            AppAccessConfig.objects.prefetch_related("grupos_autorizados")
            .filter(app_name__iexact=app_name)
            .first()
        )
    except (OperationalError, ProgrammingError):
        # Tabela ainda não migrada: usa fallback padrão para não quebrar o sistema
        fallback_groups = DEFAULT_APP_GROUPS.get((app_name or "").lower(), [])
        return _user_in_group_names_ci(user, fallback_groups)

    if cfg is not None:
        return cfg.user_has_access(user)

    # Caso o registro não exista no banco (ex: banco limpo sem seed)
    fallback_groups = DEFAULT_APP_GROUPS.get((app_name or "").lower())
    if fallback_groups is not None:
        return _user_in_group_names_ci(user, fallback_groups)

    return False


def resolve_app_home_url(config):
    """Resolve de forma segura a URL inicial de um AppAccessConfig."""
    if config.home_url_name:
        try:
            return reverse(config.home_url_name)
        except NoReverseMatch:
            pass
    prefix = config.get_normalized_prefix()
    if prefix:
        return prefix
    return f"/{config.app_name}/"


def get_accessible_apps_for_user(user, only_menu=True):
    """
    Retorna a lista de apps acessíveis para o usuário informado, prontos para exibição em menus.
    """
    configs = get_all_app_configs()
    result = []
    for cfg in configs:
        if only_menu and not cfg.mostrar_no_menu:
            continue
        if cfg.user_has_access(user):
            result.append({
                "config": cfg,
                "app_name": cfg.app_name,
                "display_name": cfg.display_name,
                "description": cfg.description,
                "icon_class": cfg.icon_class or "fas fa-cubes",
                "url": resolve_app_home_url(cfg),
                "ativo": cfg.ativo,
            })
    return result


def discover_unregistered_apps():
    """
    Detecta apps locais do projeto registrados em INSTALLED_APPS que ainda não possuem
    configuração em AppAccessConfig, facilitando o cadastro de novos apps futuros.
    """
    base_dir = Path(settings.BASE_DIR).resolve()
    registered = {cfg.app_name.lower() for cfg in get_all_app_configs()}
    discovered = []

    for app_config in django_apps.get_app_configs():
        label = app_config.label.lower()
        if label in SYSTEM_EXCLUDED_APPS or label in registered:
            continue
        try:
            app_path = Path(app_config.path).resolve()
            app_path.relative_to(base_dir)
        except Exception:
            # App de terceiros ou interno do Django (fora de BASE_DIR)
            continue

        discovered.append({
            "app_name": app_config.label,
            "display_name": app_config.verbose_name or app_config.label.capitalize(),
            "url_prefix": f"/{app_config.label}/",
            "home_url_name": f"{app_config.label}:home",
        })

    return discovered


def is_ajax_or_api_request(request):
    """Identifica requisições AJAX ou de API para responder JSON em vez de redirecionar HTML."""
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return True
    accept = request.headers.get("accept", "")
    if "application/json" in accept and "text/html" not in accept:
        return True
    if "/api/" in (request.path_info or ""):
        return True
    return False


def build_denied_response(request, app_name=None, display_name=None):
    """Constrói a resposta adequada quando o acesso a um app é negado."""
    app_label = display_name or app_name or "este aplicativo"

    if is_ajax_or_api_request(request):
        status_code = 401 if not request.user.is_authenticated else 403
        return JsonResponse(
            {
                "error": f"Acesso negado ao aplicativo {app_label}.",
                "app": app_name or "",
            },
            status=status_code,
        )

    if not request.user.is_authenticated:
        login_url = resolve_url(settings.LOGIN_URL)
        next_url = quote(request.get_full_path(), safe="/:?=&")
        return redirect(f"{login_url}?next={next_url}")

    try:
        denied_url = reverse("commons:acesso_negado")
    except NoReverseMatch:
        denied_url = "/acesso-negado/"

    if app_name:
        return redirect(f"{denied_url}?app={quote(app_name)}")
    return redirect(denied_url)


def app_access_required(app_name):
    """
    Decorator explícito para views que desejam exigir acesso ao app configurado em AppAccessConfig.
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if user_can_access_app(request.user, app_name):
                return view_func(request, *args, **kwargs)
            cfg = get_app_config(app_name)
            return build_denied_response(
                request,
                app_name=app_name,
                display_name=cfg.display_name if cfg else app_name,
            )
        return _wrapped_view
    return decorator


class AppAccessRequiredMixin(AccessMixin):
    """
    Mixin para Class-Based Views que verifica permissão no app definido em `required_app`.
    """
    required_app = None

    def dispatch(self, request, *args, **kwargs):
        app_name = self.required_app
        if app_name and not user_can_access_app(request.user, app_name):
            cfg = get_app_config(app_name)
            return build_denied_response(
                request,
                app_name=app_name,
                display_name=cfg.display_name if cfg else app_name,
            )
        return super().dispatch(request, *args, **kwargs)
