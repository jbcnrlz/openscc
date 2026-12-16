# mimir/decorators.py
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import user_passes_test
from django.shortcuts import redirect
from functools import wraps

def grupo_requerido(*nomes_grupos):
    """
    Decorator para verificar se o usuário pertence a um dos grupos especificados
    """
    def in_groups(u):
        if u.is_authenticated:
            if u.groups.filter(name__in=nomes_grupos).exists():
                return True
        return False
    
    return user_passes_test(in_groups, login_url='mimir:acessoNegado')

def acesso_mimir_requerido(view_func):
    """
    Decorator para verificar se o usuário tem acesso ao sistema Mimir
    (controlado dinamicamente por commons.models.AppAccessConfig).
    """
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        from commons.access import build_denied_response, get_app_config, user_can_access_app

        if not user_can_access_app(request.user, "mimir"):
            cfg = get_app_config("mimir")
            return build_denied_response(
                request,
                app_name="mimir",
                display_name=cfg.display_name if cfg else "Mimir",
            )

        return view_func(request, *args, **kwargs)
    return _wrapped_view