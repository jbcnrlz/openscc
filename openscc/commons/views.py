from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .access import discover_unregistered_apps, get_app_config, resolve_app_home_url
from .models import AppAccessConfig


def _user_can_manage_apps(user):
    return bool(
        user
        and user.is_authenticated
        and (user.is_superuser or user.is_staff)
    )


def acesso_negado_app(request):
    """Página centralizada exibida quando um usuário não tem permissão para acessar um app."""
    app_name = (request.GET.get("app") or "").strip()
    app_config = get_app_config(app_name) if app_name else None

    grupos_autorizados = []
    if app_config:
        grupos_autorizados = list(app_config.grupos_autorizados.all().order_by("name"))

    grupos_usuario = []
    if request.user.is_authenticated:
        grupos_usuario = list(request.user.groups.all().order_by("name"))

    return render(
        request,
        "commons/acesso_negado.html",
        {
            "app_name": app_name,
            "app_config": app_config,
            "grupos_autorizados": grupos_autorizados,
            "grupos_usuario": grupos_usuario,
        },
    )


@login_required
def gerenciar_acesso_apps(request):
    """
    Painel web para administradores gerenciarem a matriz Apps × Grupos,
    cadastrarem novos apps e configurarem regras de acesso sem editar código.
    """
    if not _user_can_manage_apps(request.user):
        messages.warning(
            request,
            "Apenas administradores podem gerenciar o controle de acesso dos aplicativos.",
        )
        return redirect("commons:acesso_negado")

    apps_qs = AppAccessConfig.objects.prefetch_related("grupos_autorizados").all()
    grupos = list(Group.objects.all().order_by("name"))

    if request.method == "POST":
        # Atualiza a matriz de grupos autorizados para todos os apps listados
        valid_group_ids = {g.id for g in grupos}
        for app_cfg in apps_qs:
            raw_ids = request.POST.getlist(f"app_{app_cfg.id}_groups")
            selected_ids = [
                int(gid)
                for gid in raw_ids
                if gid.isdigit() and int(gid) in valid_group_ids
            ]
            app_cfg.grupos_autorizados.set(selected_ids)

        messages.success(
            request,
            "Matriz de permissões de acesso aos aplicativos atualizada com sucesso!",
        )
        return redirect("commons:gerenciar_acesso_apps")

    app_rows = []
    for app_cfg in apps_qs:
        app_rows.append(
            {
                "config": app_cfg,
                "group_ids": set(app_cfg.grupos_autorizados.values_list("id", flat=True)),
                "resolved_url": resolve_app_home_url(app_cfg),
            }
        )

    unregistered_apps = discover_unregistered_apps()

    return render(
        request,
        "commons/gerenciar_acesso_apps.html",
        {
            "app_rows": app_rows,
            "grupos": grupos,
            "unregistered_apps": unregistered_apps,
        },
    )


@login_required
@require_POST
def salvar_app_config(request):
    """Cria ou edita a configuração de um aplicativo."""
    if not _user_can_manage_apps(request.user):
        messages.warning(request, "Sem permissão para alterar configurações de aplicativos.")
        return redirect("commons:acesso_negado")

    app_id = (request.POST.get("app_id") or "").strip()
    raw_app_name = (request.POST.get("app_name") or "").strip()
    app_name = slugify(raw_app_name)
    display_name = (request.POST.get("display_name") or "").strip()

    if not app_name or not display_name:
        messages.error(request, "Informe o identificador (app_name) e o nome de exibição do app.")
        return redirect("commons:gerenciar_acesso_apps")

    if app_id.isdigit():
        cfg = get_object_or_404(AppAccessConfig, pk=int(app_id))
        if (
            AppAccessConfig.objects.filter(app_name__iexact=app_name)
            .exclude(pk=cfg.pk)
            .exists()
        ):
            messages.error(request, f"Já existe outro app cadastrado com o identificador '{app_name}'.")
            return redirect("commons:gerenciar_acesso_apps")
        action_msg = f"Configuração do app '{display_name}' atualizada com sucesso."
    else:
        if AppAccessConfig.objects.filter(app_name__iexact=app_name).exists():
            messages.error(request, f"O app '{app_name}' já está cadastrado.")
            return redirect("commons:gerenciar_acesso_apps")
        cfg = AppAccessConfig()
        action_msg = f"App '{display_name}' cadastrado com sucesso!"

    cfg.app_name = app_name
    cfg.display_name = display_name
    cfg.description = (request.POST.get("description") or "").strip()
    cfg.url_prefix = (request.POST.get("url_prefix") or "").strip()
    cfg.home_url_name = (request.POST.get("home_url_name") or "").strip()
    cfg.icon_class = (request.POST.get("icon_class") or "fas fa-cubes").strip() or "fas fa-cubes"
    cfg.rotas_publicas = (request.POST.get("rotas_publicas") or "").strip()

    ordem_raw = (request.POST.get("ordem_menu") or "10").strip()
    cfg.ordem_menu = int(ordem_raw) if ordem_raw.isdigit() else 10

    cfg.ativo = request.POST.get("ativo") == "on"
    cfg.acesso_publico = request.POST.get("acesso_publico") == "on"
    cfg.permitir_qualquer_autenticado = request.POST.get("permitir_qualquer_autenticado") == "on"
    cfg.mostrar_no_menu = request.POST.get("mostrar_no_menu") == "on"
    cfg.save()

    if "grupos_autorizados" in request.POST or not app_id.isdigit():
        selected_group_ids = [
            int(gid)
            for gid in request.POST.getlist("grupos_autorizados")
            if gid.isdigit()
        ]
        cfg.grupos_autorizados.set(selected_group_ids)

    messages.success(request, action_msg)
    return redirect("commons:gerenciar_acesso_apps")


@login_required
@require_POST
def excluir_app_config(request, pk):
    """Remove o registro de controle de acesso de um aplicativo."""
    if not _user_can_manage_apps(request.user):
        messages.warning(request, "Sem permissão para remover configurações de aplicativos.")
        return redirect("commons:acesso_negado")

    cfg = get_object_or_404(AppAccessConfig, pk=pk)
    nome = cfg.display_name
    cfg.delete()
    messages.success(request, f"Configuração do app '{nome}' removida.")
    return redirect("commons:gerenciar_acesso_apps")


@login_required
@require_POST
def criar_grupo_rapido(request):
    """Permite criar um novo grupo do Django diretamente pela tela de controle de acesso."""
    if not _user_can_manage_apps(request.user):
        messages.warning(request, "Sem permissão para criar grupos.")
        return redirect("commons:acesso_negado")

    nome = (request.POST.get("group_name") or "").strip()
    if not nome:
        messages.error(request, "Informe um nome válido para o grupo.")
        return redirect("commons:gerenciar_acesso_apps")

    grupo, created = Group.objects.get_or_create(name=nome)
    if created:
        messages.success(request, f"Grupo '{grupo.name}' criado! Agora você pode marcá-lo na matriz.")
    else:
        messages.info(request, f"O grupo '{grupo.name}' já existe.")
    return redirect("commons:gerenciar_acesso_apps")
