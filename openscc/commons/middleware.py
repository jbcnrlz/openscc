from .access import (
    ALWAYS_PUBLIC_PREFIXES,
    ALWAYS_PUBLIC_VIEW_NAMES,
    build_denied_response,
    resolve_app_config_for_request,
)


class AppAccessMiddleware:
    """
    Middleware global que aplica automaticamente as regras de acesso configuradas
    em AppAccessConfig para qualquer app (Mimir, Odin e futuros apps).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info or request.path or "/"

        # Nunca bloqueia rotas essenciais de autenticação, admin, mídia ou gestão de acesso
        for prefix in ALWAYS_PUBLIC_PREFIXES:
            if path.startswith(prefix):
                return self.get_response(request)

        config, view_name = resolve_app_config_for_request(request)
        if config is None:
            return self.get_response(request)

        if view_name in ALWAYS_PUBLIC_VIEW_NAMES:
            return self.get_response(request)

        if config.is_route_public(path, view_name=view_name):
            return self.get_response(request)

        if config.user_has_access(request.user):
            return self.get_response(request)

        return build_denied_response(
            request,
            app_name=config.app_name,
            display_name=config.display_name,
        )
