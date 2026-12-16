from .access import get_accessible_apps_for_user


def app_access_context(request):
    """
    Disponibiliza em todos os templates os apps que o usuário atual pode acessar
    e se o usuário tem permissão para gerenciar o painel de controle de acesso.
    """
    user = getattr(request, "user", None)
    is_admin = bool(
        user
        and getattr(user, "is_authenticated", False)
        and (getattr(user, "is_superuser", False) or getattr(user, "is_staff", False))
    )
    return {
        "apps_acessiveis": get_accessible_apps_for_user(user, only_menu=True),
        "can_manage_app_access": is_admin,
    }
