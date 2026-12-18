import json
from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.forms import modelform_factory
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from commons.models import AppAccessConfig
from mimir.models import (
    Assunto,
    CampoTemplate,
    ConfiguracaoModeloLLM,
    DocumentoEdital,
    Edital,
    Fontes,
    LLMLog,
    Problema,
    TiposDePergunta,
    garantir_tabela_configuracao_llm,
)
from submission.models import (
    Artigo,
    Atividade,
    Autores,
    Certificado,
    Conferencia,
    EnderecoInstituicao,
    Instituicoes,
    LayoutCertificado,
    Palestrante,
    ParticipanteAtividade,
    SolicitacaoAcesso,
    TipoAtividade,
)


def admin_panel_required(view_func):
    """Restringe o Painel Administrativo a administradores (is_staff ou is_superuser)."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            from commons.access import build_denied_response
            return build_denied_response(request, app_name="painel-admin", display_name="Painel Administrativo")
        if not (request.user.is_superuser or request.user.is_staff):
            messages.warning(request, "Acesso restrito a administradores do sistema.")
            return redirect("commons:acesso_negado")
        return view_func(request, *args, **kwargs)
    return _wrapped


def _estilizar_form_bootstrap(form):
    """Aplica classes Bootstrap 5 automaticamente a todos os campos de um Django Form."""
    for field_name, field in form.fields.items():
        widget = field.widget
        cls_atual = widget.attrs.get("class", "")
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs["class"] = f"{cls_atual} form-check-input".strip()
        elif isinstance(widget, (forms.CheckboxSelectMultiple, forms.RadioSelect)):
            widget.attrs["class"] = f"{cls_atual} list-unstyled mb-0".strip()
        elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
            widget.attrs["class"] = f"{cls_atual} form-select".strip()
            if isinstance(widget, forms.SelectMultiple):
                widget.attrs.setdefault("size", "6")
        else:
            widget.attrs["class"] = f"{cls_atual} form-control".strip()
            if isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("rows", "3")
    return form


def _construir_model_form(model_cls, fields=None, exclude=None):
    """Cria dinamicamente um ModelForm estilizado com Bootstrap 5."""
    kwargs = {}
    if fields is not None:
        kwargs["fields"] = fields
    elif exclude is not None:
        kwargs["exclude"] = exclude
    else:
        kwargs["fields"] = "__all__"

    widgets = {}
    for f in model_cls._meta.fields:
        if isinstance(f, forms.DateField) or f.get_internal_type() == "DateField":
            widgets[f.name] = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
        elif f.get_internal_type() == "DateTimeField":
            widgets[f.name] = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")

    if widgets:
        kwargs["widgets"] = widgets

    FormClass = modelform_factory(model_cls, **kwargs)
    return FormClass


# ============================================================
# REGISTRO DE CATÁLOGOS CRUD GENÉRICOS (Eventos + Mimir Admin)
# ============================================================

def _get_catalogo_config(slug):
    """Retorna a configuração do catálogo CRUD pelo slug."""
    catalogos = {
        "conferencias": {
            "slug": "conferencias",
            "titulo": "Conferências / Eventos",
            "singular": "Conferência",
            "secao": "eventos",
            "icone": "fas fa-calendar-alt",
            "model": Conferencia,
            "fields": ["nome", "sigla", "slug", "submissaoOpen", "submissaoClose", "dataEventoInicio", "dataEventoFim", "logo", "conteudoHtml"],
            "search_fields": ["nome", "sigla", "slug"],
            "list_columns": [
                ("Sigla", lambda o: o.sigla),
                ("Nome", lambda o: o.nome),
                ("Período", lambda o: f"{o.dataEventoInicio.strftime('%d/%m/%Y')} a {o.dataEventoFim.strftime('%d/%m/%Y')}"),
                ("Slug", lambda o: o.slug),
            ],
            "ordering": ["-dataEventoInicio"],
        },
        "palestrantes": {
            "slug": "palestrantes",
            "titulo": "Palestrantes",
            "singular": "Palestrante",
            "secao": "eventos",
            "icone": "fas fa-microphone",
            "model": Palestrante,
            "fields": ["nome", "descricao"],
            "search_fields": ["nome", "descricao"],
            "list_columns": [
                ("Nome", lambda o: o.nome),
                ("Descrição", lambda o: (o.descricao or "")[:90]),
            ],
            "ordering": ["nome"],
        },
        "tipos-atividade": {
            "slug": "tipos-atividade",
            "titulo": "Tipos de Atividade",
            "singular": "Tipo de Atividade",
            "secao": "eventos",
            "icone": "fas fa-tags",
            "model": TipoAtividade,
            "fields": ["nome", "cor"],
            "search_fields": ["nome"],
            "list_columns": [
                ("Nome", lambda o: o.nome),
                ("Cor (Hex)", lambda o: f"#{o.cor}" if o.cor and not o.cor.startswith("#") else o.cor),
            ],
            "ordering": ["nome"],
        },
        "instituicoes": {
            "slug": "instituicoes",
            "titulo": "Instituições",
            "singular": "Instituição",
            "secao": "eventos",
            "icone": "fas fa-university",
            "model": Instituicoes,
            "fields": "__all__",
            "search_fields": ["nome", "sigla"],
            "list_columns": [
                ("Sigla", lambda o: getattr(o, "sigla", "-")),
                ("Nome", lambda o: str(o)),
            ],
            "ordering": ["id"],
        },
        "enderecos": {
            "slug": "enderecos",
            "titulo": "Endereços de Instituição",
            "singular": "Endereço",
            "secao": "eventos",
            "icone": "fas fa-map-marker-alt",
            "model": EnderecoInstituicao,
            "fields": "__all__",
            "search_fields": ["cidade", "logradouro"],
            "list_columns": [
                ("Endereço", lambda o: str(o)),
            ],
            "ordering": ["id"],
        },
        "artigos": {
            "slug": "artigos",
            "titulo": "Artigos Submetidos",
            "singular": "Artigo",
            "secao": "eventos",
            "icone": "fas fa-file-alt",
            "model": Artigo,
            "fields": "__all__",
            "search_fields": ["titulo"],
            "list_columns": [
                ("Título", lambda o: getattr(o, "titulo", str(o))),
                ("Conferência", lambda o: str(getattr(o, "conferencia", "-"))),
            ],
            "ordering": ["-id"],
        },
        "autores": {
            "slug": "autores",
            "titulo": "Autores de Artigos",
            "singular": "Autor",
            "secao": "eventos",
            "icone": "fas fa-user-edit",
            "model": Autores,
            "fields": "__all__",
            "search_fields": ["nome", "email"],
            "list_columns": [
                ("Nome", lambda o: getattr(o, "nome", str(o))),
                ("E-mail", lambda o: getattr(o, "email", "-")),
            ],
            "ordering": ["id"],
        },
        "assuntos": {
            "slug": "assuntos",
            "titulo": "Assuntos do Mimir (Admin Global)",
            "singular": "Assunto",
            "secao": "mimir",
            "icone": "fas fa-book",
            "model": Assunto,
            "fields": ["nome", "user", "editores", "usuarios", "layoutGuiaTutor", "layoutProblema"],
            "search_fields": ["nome", "user__username", "user__first_name"],
            "list_columns": [
                ("Assunto", lambda o: o.nome),
                ("Coordenador", lambda o: o.user.get_full_name() or o.user.username if o.user_id else "-"),
                ("Editores", lambda o: o.editores.count()),
                ("Usuários (Leitura)", lambda o: o.usuarios.count()),
            ],
            "ordering": ["nome"],
        },
        "problemas": {
            "slug": "problemas",
            "titulo": "Problemas / Casos PBL (Admin Global)",
            "singular": "Problema",
            "secao": "mimir",
            "icone": "fas fa-clipboard-list",
            "model": Problema,
            "fields": ["titulo", "titulo_apresentacao", "assunto", "tema", "criador", "editores", "dataAplicacao"],
            "search_fields": ["titulo", "titulo_apresentacao", "assunto__nome", "criador__username"],
            "list_columns": [
                ("Caso / Problema", lambda o: o.titulo),
                ("Assunto", lambda o: o.assunto.nome if o.assunto_id else "-"),
                ("Criador", lambda o: o.usuario_criador.get_full_name() or o.usuario_criador.username if o.usuario_criador else "-"),
                ("Editores (Caso)", lambda o: o.editores.count()),
                ("Editores (Assunto)", lambda o: o.assunto.editores.count() if o.assunto_id else 0),
            ],
            "ordering": ["-criado_em"],
        },
        "fontes": {
            "slug": "fontes",
            "titulo": "Fontes do Mimir (Admin Global)",
            "singular": "Fonte",
            "secao": "mimir",
            "icone": "fas fa-file-pdf",
            "model": Fontes,
            "fields": ["nome", "descricao", "fonte", "user", "visibilidade"],
            "search_fields": ["nome", "descricao", "user__username"],
            "list_columns": [
                ("Nome", lambda o: o.nome),
                ("Proprietário", lambda o: o.user.get_full_name() or o.user.username if o.user_id else "-"),
                ("Visibilidade", lambda o: o.get_visibilidade_display()),
                ("Enviada em", lambda o: o.dataCriacao.strftime("%d/%m/%Y %H:%M") if o.dataCriacao else "-"),
            ],
            "ordering": ["-dataCriacao"],
        },
        "tipos-pergunta": {
            "slug": "tipos-pergunta",
            "titulo": "Tipos de Pergunta (Mimir)",
            "singular": "Tipo de Pergunta",
            "secao": "mimir",
            "icone": "fas fa-list-ul",
            "model": TiposDePergunta,
            "fields": ["descricao", "textoParaLLM"],
            "search_fields": ["descricao"],
            "list_columns": [
                ("Descrição", lambda o: o.descricao),
                ("Formato", lambda o: "Objetiva" if o.is_objetiva else "Dissertativa"),
            ],
            "ordering": ["id"],
        },
    }
    return catalogos.get(slug)


def _base_admin_context(active_section="hub"):
    """Contexto compartilhado da barra lateral do Painel Administrativo."""
    solicitacoes_pendentes = SolicitacaoAcesso.objects.filter(resolvido=False).count()
    return {
        "active_section": active_section,
        "solicitacoes_pendentes_count": solicitacoes_pendentes,
    }


# ============================================================
# 1. HUB ADMINISTRATIVO PRINCIPAL
# ============================================================

@admin_panel_required
def admin_hub(request):
    garantir_tabela_configuracao_llm()
    modelo_llm_ativo = ConfiguracaoModeloLLM.objects.filter(ativo=True).first()

    ctx = _base_admin_context("hub")
    ctx.update({
        "total_usuarios": User.objects.count(),
        "usuarios_ativos": User.objects.filter(is_active=True).count(),
        "total_grupos": Group.objects.count(),
        "total_apps": AppAccessConfig.objects.count(),
        "modelo_llm_ativo": modelo_llm_ativo,
        "total_modelos_llm": ConfiguracaoModeloLLM.objects.count(),
        "total_logs_llm": LLMLog.objects.count(),
        "total_editais": Edital.objects.count(),
        "total_assuntos": Assunto.objects.count(),
        "total_fontes": Fontes.objects.count(),
        "total_conferencias": Conferencia.objects.count(),
        "total_atividades": Atividade.objects.count(),
        "total_certificados": Certificado.objects.count(),
        "total_layouts": LayoutCertificado.objects.count(),
        "ultimas_solicitacoes": SolicitacaoAcesso.objects.select_related("usuario").filter(resolvido=False).order_by("-data_solicitacao")[:5],
    })
    return render(request, "commons/admin_panel/hub.html", ctx)


# ============================================================
# 2. GESTÃO DE USUÁRIOS E GRUPOS
# ============================================================

@admin_panel_required
def admin_usuarios(request):
    q = (request.GET.get("q") or "").strip()
    grupo_id = (request.GET.get("grupo") or "").strip()
    status = (request.GET.get("status") or "").strip()

    qs = User.objects.prefetch_related("groups").order_by("-date_joined")
    if q:
        qs = qs.filter(
            Q(username__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(email__icontains=q)
        )
    if grupo_id.isdigit():
        qs = qs.filter(groups__id=int(grupo_id))
    if status == "ativos":
        qs = qs.filter(is_active=True)
    elif status == "inativos":
        qs = qs.filter(is_active=False)
    elif status == "admins":
        qs = qs.filter(Q(is_staff=True) | Q(is_superuser=True))

    paginator = Paginator(qs.distinct(), 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    ctx = _base_admin_context("usuarios")
    ctx.update({
        "page_obj": page_obj,
        "grupos": Group.objects.all().order_by("name"),
        "q": q,
        "grupo_id": grupo_id,
        "status": status,
    })
    return render(request, "commons/admin_panel/usuarios.html", ctx)


@admin_panel_required
@require_POST
def admin_usuario_salvar(request):
    user_id = (request.POST.get("user_id") or "").strip()
    username = (request.POST.get("username") or "").strip()
    email = (request.POST.get("email") or "").strip()
    first_name = (request.POST.get("first_name") or "").strip()
    last_name = (request.POST.get("last_name") or "").strip()
    password = (request.POST.get("password") or "").strip()
    is_active = request.POST.get("is_active") == "on"
    is_staff = request.POST.get("is_staff") == "on"
    is_superuser = request.POST.get("is_superuser") == "on"
    group_ids = [int(g) for g in request.POST.getlist("groups") if g.isdigit()]

    if not username:
        messages.error(request, "Informe o nome de usuário.")
        return redirect("commons:admin_usuarios")

    if user_id.isdigit():
        u = get_object_or_404(User, pk=int(user_id))
        if User.objects.filter(username__iexact=username).exclude(pk=u.pk).exists():
            messages.error(request, f"Já existe outro usuário com o login '{username}'.")
            return redirect("commons:admin_usuarios")
        u.username = username
        u.email = email
        u.first_name = first_name
        u.last_name = last_name
        u.is_active = is_active
        if request.user.is_superuser:
            u.is_staff = is_staff
            u.is_superuser = is_superuser
        if password:
            u.set_password(password)
        u.save()
        u.groups.set(group_ids)
        messages.success(request, f"Usuário '{u.username}' atualizado com sucesso!")
    else:
        if User.objects.filter(username__iexact=username).exists():
            messages.error(request, f"Já existe um usuário com o login '{username}'.")
            return redirect("commons:admin_usuarios")
        if not password:
            messages.error(request, "Informe uma senha inicial para o novo usuário.")
            return redirect("commons:admin_usuarios")
        u = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=first_name,
            last_name=last_name,
        )
        u.is_active = is_active
        if request.user.is_superuser:
            u.is_staff = is_staff
            u.is_superuser = is_superuser
        u.save()
        u.groups.set(group_ids)
        messages.success(request, f"Usuário '{u.username}' criado com sucesso!")

    return redirect("commons:admin_usuarios")


@admin_panel_required
@require_POST
def admin_usuario_toggle_ativo(request, pk):
    u = get_object_or_404(User, pk=pk)
    if u.pk == request.user.pk:
        messages.warning(request, "Você não pode desativar sua própria conta.")
        return redirect("commons:admin_usuarios")
    u.is_active = not u.is_active
    u.save(update_fields=["is_active"])
    estado = "ativado" if u.is_active else "desativado"
    messages.success(request, f"Usuário '{u.username}' {estado}.")
    return redirect("commons:admin_usuarios")


@admin_panel_required
def admin_grupos(request):
    if request.method == "POST":
        acao = (request.POST.get("acao") or "").strip()
        if acao == "criar":
            nome = (request.POST.get("name") or "").strip()
            if nome:
                grp, created = Group.objects.get_or_create(name=nome)
                if created:
                    messages.success(request, f"Grupo '{grp.name}' criado!")
                else:
                    messages.info(request, f"Grupo '{grp.name}' já existe.")
        elif acao == "renomear":
            gid = request.POST.get("group_id")
            novo_nome = (request.POST.get("name") or "").strip()
            if gid and gid.isdigit() and novo_nome:
                grp = get_object_or_404(Group, pk=int(gid))
                grp.name = novo_nome
                grp.save()
                messages.success(request, f"Grupo renomeado para '{novo_nome}'.")
        elif acao == "excluir":
            gid = request.POST.get("group_id")
            if gid and gid.isdigit():
                grp = get_object_or_404(Group, pk=int(gid))
                nome = grp.name
                grp.delete()
                messages.success(request, f"Grupo '{nome}' removido.")
        return redirect("commons:admin_grupos")

    grupos = (
        Group.objects.annotate(
            total_usuarios=Count("user", distinct=True),
            total_apps=Count("apps_autorizados", distinct=True),
        )
        .prefetch_related("apps_autorizados")
        .order_by("name")
    )
    ctx = _base_admin_context("grupos")
    ctx["grupos"] = grupos
    return render(request, "commons/admin_panel/grupos.html", ctx)


# ============================================================
# 3. SOLICITAÇÕES DE ACESSO (submission.SolicitacaoAcesso)
# ============================================================

@admin_panel_required
def admin_solicitacoes(request):
    if request.method == "POST":
        acao = (request.POST.get("acao") or "").strip()
        ids = [int(i) for i in request.POST.getlist("solicitacao_ids") if i.isdigit()]
        single_id = request.POST.get("solicitacao_id")
        if single_id and single_id.isdigit() and int(single_id) not in ids:
            ids.append(int(single_id))

        if acao == "aprovar" and ids:
            pendentes = SolicitacaoAcesso.objects.select_related("usuario").filter(id__in=ids, resolvido=False)
            qtd = 0
            for sol in pendentes:
                grupo, _ = Group.objects.get_or_create(name=sol.papel_solicitado)
                sol.usuario.groups.add(grupo)
                sol.resolvido = True
                sol.save(update_fields=["resolvido"])
                qtd += 1
            messages.success(request, f"{qtd} solicitação(ões) aprovada(s) e grupos concedidos!")
        elif acao == "excluir" and ids:
            deleted, _ = SolicitacaoAcesso.objects.filter(id__in=ids).delete()
            messages.info(request, f"{deleted} solicitação(ões) removida(s).")
        return redirect("commons:admin_solicitacoes")

    filtro = (request.GET.get("status") or "pendentes").strip()
    qs = SolicitacaoAcesso.objects.select_related("usuario").order_by("resolvido", "-data_solicitacao")
    if filtro == "pendentes":
        qs = qs.filter(resolvido=False)
    elif filtro == "resolvidas":
        qs = qs.filter(resolvido=True)

    ctx = _base_admin_context("solicitacoes")
    ctx.update({
        "solicitacoes": qs,
        "filtro": filtro,
    })
    return render(request, "commons/admin_panel/solicitacoes.html", ctx)


# ============================================================
# 4. GESTÃO DE MODELOS DE IA (LLM) EM TEMPO REAL
# ============================================================

@admin_panel_required
def admin_modelos_llm(request):
    garantir_tabela_configuracao_llm()
    modelos = ConfiguracaoModeloLLM.objects.all().order_by("-ativo", "nome_exibicao")

    ctx = _base_admin_context("llm")
    ctx.update({
        "modelos": modelos,
        "provedor_choices": ConfiguracaoModeloLLM.PROVEDOR_CHOICES,
    })
    return render(request, "commons/admin_panel/modelos_llm.html", ctx)


@admin_panel_required
@require_POST
def admin_modelo_llm_ativar(request, pk):
    garantir_tabela_configuracao_llm()
    modelo = get_object_or_404(ConfiguracaoModeloLLM, pk=pk)
    modelo.ativo = True
    modelo.save()
    messages.success(
        request,
        f"Modelo '{modelo.nome_exibicao}' ({modelo.model_id}) ativado em tempo real! Todas as novas chamadas de IA já estão utilizando este modelo.",
    )
    return redirect("commons:admin_modelos_llm")


@admin_panel_required
@require_POST
def admin_modelo_llm_salvar(request):
    garantir_tabela_configuracao_llm()
    modelo_id = (request.POST.get("modelo_id") or "").strip()
    nome_exibicao = (request.POST.get("nome_exibicao") or "").strip()
    provedor = (request.POST.get("provedor") or "gemini").strip()
    model_id_str = (request.POST.get("model_id") or "").strip()

    if not nome_exibicao or not model_id_str:
        messages.error(request, "Informe o nome de exibição e o ID do modelo.")
        return redirect("commons:admin_modelos_llm")

    if modelo_id.isdigit():
        obj = get_object_or_404(ConfiguracaoModeloLLM, pk=int(modelo_id))
        msg = f"Modelo '{nome_exibicao}' atualizado com sucesso!"
    else:
        obj = ConfiguracaoModeloLLM()
        msg = f"Modelo '{nome_exibicao}' cadastrado com sucesso!"

    obj.nome_exibicao = nome_exibicao
    obj.provedor = provedor
    obj.model_id = model_id_str
    try:
        obj.temperatura = float((request.POST.get("temperatura") or "0.7").replace(",", "."))
    except ValueError:
        obj.temperatura = 0.7
    try:
        obj.max_retries = int(request.POST.get("max_retries") or "2")
    except ValueError:
        obj.max_retries = 2
    obj.base_url = (request.POST.get("base_url") or "").strip() or None
    obj.api_key_override = (request.POST.get("api_key_override") or "").strip() or None
    obj.descricao = (request.POST.get("descricao") or "").strip() or None
    obj.ativo = request.POST.get("ativo") == "on"
    obj.save()

    messages.success(request, msg)
    return redirect("commons:admin_modelos_llm")


@admin_panel_required
@require_POST
def admin_modelo_llm_excluir(request, pk):
    garantir_tabela_configuracao_llm()
    obj = get_object_or_404(ConfiguracaoModeloLLM, pk=pk)
    nome = obj.nome_exibicao
    obj.delete()
    messages.success(request, f"Modelo '{nome}' removido.")
    return redirect("commons:admin_modelos_llm")


# ============================================================
# 5. GESTÃO DE EDITAIS PD&I, DOCUMENTOS E CAMPOS DE TEMPLATE
# ============================================================

@admin_panel_required
def admin_editais(request):
    editais = Edital.objects.annotate(
        total_documentos=Count("documentos_exigidos", distinct=True)
    ).order_by("-criado_em")

    FormEdital = _construir_model_form(
        Edital,
        fields=["orgao_fomento", "titulo", "arquivo_edital", "data_publicacao", "data_limite"],
    )
    form = _estilizar_form_bootstrap(FormEdital())

    if request.method == "POST":
        acao = (request.POST.get("acao") or "criar").strip()
        if acao == "criar":
            form = _estilizar_form_bootstrap(FormEdital(request.POST, request.FILES))
            if form.is_valid():
                edital = form.save()
                processar_ia = request.POST.get("processar_ia") == "on"
                if processar_ia:
                    try:
                        from commons.services import processar_edital_business_logic
                        processar_edital_business_logic(edital.id, user=request.user)
                        messages.success(request, f"Edital '{edital.titulo}' criado e processado pela IA com sucesso!")
                    except Exception as e:
                        messages.warning(request, f"Edital '{edital.titulo}' salvo, mas houve erro ao processar na IA: {e}")
                else:
                    messages.success(request, f"Edital '{edital.titulo}' cadastrado com sucesso!")
                return redirect("commons:admin_edital_detalhe", pk=edital.pk)
            else:
                messages.error(request, "Corrija os erros no formulário de Edital.")

    ctx = _base_admin_context("editais")
    ctx.update({
        "editais": editais,
        "form": form,
    })
    return render(request, "commons/admin_panel/editais.html", ctx)


@admin_panel_required
def admin_edital_detalhe(request, pk):
    edital = get_object_or_404(Edital, pk=pk)
    FormEdital = _construir_model_form(
        Edital,
        fields=["orgao_fomento", "titulo", "arquivo_edital", "data_publicacao", "data_limite", "resumo_llm", "insights_llm"],
    )
    form_edital = _estilizar_form_bootstrap(FormEdital(instance=edital))

    if request.method == "POST":
        acao = (request.POST.get("acao") or "").strip()

        if acao == "atualizar_edital":
            form_edital = _estilizar_form_bootstrap(FormEdital(request.POST, request.FILES, instance=edital))
            if form_edital.is_valid():
                form_edital.save()
                messages.success(request, "Dados do edital atualizados!")
                return redirect("commons:admin_edital_detalhe", pk=edital.pk)

        elif acao == "reprocessar_ia":
            try:
                from commons.services import processar_edital_business_logic
                processar_edital_business_logic(edital.id, user=request.user)
                messages.success(request, f"Edital '{edital.titulo}' reprocessado pela IA com sucesso!")
            except Exception as e:
                messages.error(request, f"Erro ao reprocessar edital na IA: {e}")
            return redirect("commons:admin_edital_detalhe", pk=edital.pk)

        elif acao == "adicionar_documento":
            nome_doc = (request.POST.get("nome") or "").strip()
            tipo_doc = (request.POST.get("tipo") or "arquivo").strip()
            arquivo_modelo = request.FILES.get("arquivo_modelo")
            if nome_doc:
                DocumentoEdital.objects.create(
                    edital=edital,
                    nome=nome_doc,
                    tipo=tipo_doc,
                    arquivo_modelo=arquivo_modelo,
                )
                messages.success(request, f"Documento '{nome_doc}' adicionado ao edital!")
            return redirect("commons:admin_edital_detalhe", pk=edital.pk)

        elif acao == "excluir_documento":
            doc_id = request.POST.get("documento_id")
            if doc_id and doc_id.isdigit():
                doc = get_object_or_404(DocumentoEdital, pk=int(doc_id), edital=edital)
                doc.delete()
                messages.info(request, "Documento removido do edital.")
            return redirect("commons:admin_edital_detalhe", pk=edital.pk)

        elif acao == "adicionar_campo":
            doc_id = request.POST.get("documento_id")
            label = (request.POST.get("label") or "").strip()
            tipo_campo = (request.POST.get("tipo_campo") or "texto_longo").strip()
            ordem_raw = (request.POST.get("ordem") or "1").strip()
            instrucoes = (request.POST.get("instrucoes_originais") or "").strip()
            if doc_id and doc_id.isdigit() and label:
                doc = get_object_or_404(DocumentoEdital, pk=int(doc_id), edital=edital)
                CampoTemplate.objects.create(
                    documento=doc,
                    label=label,
                    tipo_campo=tipo_campo,
                    ordem=int(ordem_raw) if ordem_raw.isdigit() else 1,
                    instrucoes_originais=instrucoes or label,
                )
                messages.success(request, f"Campo '{label}' adicionado ao documento '{doc.nome}'!")
            return redirect("commons:admin_edital_detalhe", pk=edital.pk)

        elif acao == "excluir_campo":
            campo_id = request.POST.get("campo_id")
            if campo_id and campo_id.isdigit():
                campo = get_object_or_404(CampoTemplate, pk=int(campo_id), documento__edital=edital)
                campo.delete()
                messages.info(request, "Campo removido.")
            return redirect("commons:admin_edital_detalhe", pk=edital.pk)

        elif acao == "excluir_edital":
            titulo = edital.titulo
            edital.delete()
            messages.success(request, f"Edital '{titulo}' excluído.")
            return redirect("commons:admin_editais")

    documentos = edital.documentos_exigidos.prefetch_related("campos_template").all()
    ctx = _base_admin_context("editais")
    ctx.update({
        "edital": edital,
        "form_edital": form_edital,
        "documentos": documentos,
        "tipo_doc_choices": DocumentoEdital.TIPO_CHOICES,
        "tipo_campo_choices": CampoTemplate.TIPO_CAMPO_CHOICES,
    })
    return render(request, "commons/admin_panel/edital_detalhe.html", ctx)


# ============================================================
# 6. ATIVIDADES, INSCRITOS E RELATÓRIO DE PRESENÇAS CONFIRMADAS
# ============================================================

@admin_panel_required
def admin_atividades(request):
    conferencia_id = (request.GET.get("conferencia") or "").strip()
    q = (request.GET.get("q") or "").strip()

    qs = Atividade.objects.select_related("conferencia", "tipo", "palestrante").order_by("-data")
    if conferencia_id.isdigit():
        qs = qs.filter(conferencia_id=int(conferencia_id))
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(local__icontains=q) | Q(conferencia__sigla__icontains=q))

    FormAtividade = _construir_model_form(Atividade, exclude=["participantes"])
    form = _estilizar_form_bootstrap(FormAtividade())

    if request.method == "POST":
        acao = (request.POST.get("acao") or "").strip()
        if acao == "criar":
            form = _estilizar_form_bootstrap(FormAtividade(request.POST))
            if form.is_valid():
                atv = form.save()
                messages.success(request, f"Atividade '{atv.nome}' criada com sucesso!")
                return redirect("commons:admin_atividades")
            else:
                messages.error(request, "Verifique os dados da atividade.")
        elif acao == "relatorio_presencas":
            ids = [int(i) for i in request.POST.getlist("atividade_ids") if i.isdigit()]
            if not ids:
                messages.warning(request, "Selecione ao menos uma atividade para gerar o relatório de presenças.")
                return redirect("commons:admin_atividades")
            return _gerar_html_relatorio_presencas(Atividade.objects.filter(id__in=ids))
        elif acao == "ver_inscritos":
            ids = [i for i in request.POST.getlist("atividade_ids") if i.isdigit()]
            if not ids:
                messages.warning(request, "Selecione ao menos uma atividade para visualizar inscritos.")
                return redirect("commons:admin_atividades")
            return redirect(f"/inscritos/?ids={','.join(ids)}")

    ctx = _base_admin_context("atividades")
    ctx.update({
        "atividades": qs,
        "conferencias": Conferencia.objects.all().order_by("-dataEventoInicio"),
        "conferencia_id": conferencia_id,
        "q": q,
        "form": form,
    })
    return render(request, "commons/admin_panel/atividades.html", ctx)


@admin_panel_required
def admin_atividade_editar(request, pk):
    atv = get_object_or_404(Atividade, pk=pk)
    FormAtividade = _construir_model_form(Atividade, exclude=["participantes"])

    if request.method == "POST":
        if request.POST.get("acao") == "excluir":
            nome = atv.nome
            atv.delete()
            messages.success(request, f"Atividade '{nome}' excluída.")
            return redirect("commons:admin_atividades")
        form = _estilizar_form_bootstrap(FormAtividade(request.POST, instance=atv))
        if form.is_valid():
            form.save()
            messages.success(request, f"Atividade '{atv.nome}' atualizada!")
            return redirect("commons:admin_atividades")
    else:
        form = _estilizar_form_bootstrap(FormAtividade(instance=atv))

    ctx = _base_admin_context("atividades")
    ctx.update({
        "titulo": f"Editar Atividade: {atv.nome}",
        "form": form,
        "voltar_url": reverse("commons:admin_atividades"),
        "permite_excluir": True,
    })
    return render(request, "commons/admin_panel/catalogo_form.html", ctx)


@admin_panel_required
def admin_relatorio_presencas(request, pk):
    atv = get_object_or_404(Atividade, pk=pk)
    return _gerar_html_relatorio_presencas(Atividade.objects.filter(pk=atv.pk))


def _gerar_html_relatorio_presencas(queryset):
    """Gera o relatório HTML imprimível de presenças confirmadas (equivalente à action do Django Admin)."""
    html = """<!DOCTYPE html>
<html lang="pt-br">
<head>
    <meta charset="UTF-8">
    <title>Relatório de Presenças Confirmadas</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 0; padding: 0; color: #111; }
        .container { padding: 24px; }
        h2, h3, p { margin: 5px 0; }
        .info-header { margin-bottom: 20px; border-bottom: 2px solid #000; padding-bottom: 10px; }
        table { width: 100%; border-collapse: collapse; margin-top: 16px; }
        th, td { border: 1px solid #000; padding: 9px 10px; text-align: left; font-size: 14px; }
        th { background-color: #f2f2f2; }
        .page-break { page-break-after: always; }
        .page-break:last-child { page-break-after: auto; }
        @media print { .no-print { display: none !important; } @page { margin: 1.5cm; } }
        .btn-bar { margin-bottom: 20px; display: flex; gap: 10px; }
        .print-btn { background: #198754; color: #fff; border: none; padding: 10px 18px; cursor: pointer; font-size: 15px; border-radius: 6px; text-decoration: none; }
        .back-btn { background: #6c757d; color: #fff; border: none; padding: 10px 18px; cursor: pointer; font-size: 15px; border-radius: 6px; text-decoration: none; }
        .status-badge { background: #d4edda; color: #155724; padding: 3px 8px; border-radius: 12px; font-weight: bold; }
    </style>
</head>
<body>
    <div class="container">
        <div class="btn-bar no-print">
            <button class="print-btn" onclick="window.print()">Imprimir Relatório</button>
            <a class="back-btn" href="/painel-admin/atividades/">Voltar para Atividades</a>
        </div>
"""
    for atividade in queryset:
        participacoes = list(
            ParticipanteAtividade.objects.filter(atividade=atividade, presenca=True).select_related("user")
        )
        participacoes.sort(key=lambda p: (p.user.first_name or p.user.username).lower())

        html += f"""
        <div class="page-break">
            <div class="info-header">
                <h2>Relatório de Presenças Confirmadas</h2>
                <h3>{atividade.nome}</h3>
                <p><strong>Data/Hora:</strong> {atividade.data.strftime('%d/%m/%Y às %H:%M')}</p>
                <p><strong>Local:</strong> {atividade.local}</p>
                <p><strong>Total de Presentes:</strong> {len(participacoes)}</p>
            </div>
            <table>
                <thead>
                    <tr>
                        <th style="width: 6%; text-align: center;">#</th>
                        <th style="width: 49%;">Nome do Participante</th>
                        <th style="width: 20%;">Usuário</th>
                        <th style="width: 25%; text-align: center;">Horário do Registro</th>
                    </tr>
                </thead>
                <tbody>
        """
        if not participacoes:
            html += '<tr><td colspan="4" style="text-align:center; padding:18px;">Nenhuma presença confirmada até o momento.</td></tr>'
        else:
            for idx, p in enumerate(participacoes, 1):
                nome_completo = p.user.get_full_name() or "Sem nome cadastrado"
                data_reg = p.data_registro.strftime("%d/%m/%Y %H:%M:%S") if p.data_registro else "N/A"
                html += f"""
                    <tr>
                        <td style="text-align:center;">{idx}</td>
                        <td>{nome_completo}</td>
                        <td>{p.user.username}</td>
                        <td style="text-align:center;"><span class="status-badge">{data_reg}</span></td>
                    </tr>
                """
        html += "</tbody></table></div>"

    html += "</div></body></html>"
    return HttpResponse(html)


# ============================================================
# 7. CERTIFICADOS E LAYOUTS DE CERTIFICADO
# ============================================================

@admin_panel_required
def admin_certificados(request):
    if request.method == "POST":
        acao = (request.POST.get("acao") or "").strip()
        ids = [int(i) for i in request.POST.getlist("certificado_ids") if i.isdigit()]
        if ids:
            qs_sel = Certificado.objects.filter(id__in=ids)
            if acao == "emitir":
                qtd = qs_sel.update(emitido=True)
                messages.success(request, f"{qtd} certificado(s) marcado(s) como emitido(s).")
            elif acao == "publicar":
                qtd = qs_sel.update(publicado=True)
                messages.success(request, f"{qtd} certificado(s) publicado(s).")
            elif acao == "despublicar":
                qtd = qs_sel.update(publicado=False)
                messages.info(request, f"{qtd} certificado(s) despublicado(s).")
            elif acao == "excluir":
                qtd, _ = qs_sel.delete()
                messages.success(request, f"{qtd} certificado(s) excluído(s).")
        else:
            messages.warning(request, "Selecione ao menos um certificado.")
        return redirect("commons:admin_certificados")

    q = (request.GET.get("q") or "").strip()
    tipo = (request.GET.get("tipo") or "").strip()
    status = (request.GET.get("status") or "").strip()

    qs = Certificado.objects.select_related("participante", "atividade", "layout").order_by("-data_emissao")
    if q:
        qs = qs.filter(
            Q(participante__username__icontains=q)
            | Q(participante__first_name__icontains=q)
            | Q(participante__email__icontains=q)
            | Q(atividade__nome__icontains=q)
            | Q(codigo_validacao__icontains=q)
        )
    if tipo:
        qs = qs.filter(tipo_certificado=tipo)
    if status == "publicados":
        qs = qs.filter(publicado=True)
    elif status == "nao_publicados":
        qs = qs.filter(publicado=False)
    elif status == "emitidos":
        qs = qs.filter(emitido=True)

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    ctx = _base_admin_context("certificados")
    ctx.update({
        "page_obj": page_obj,
        "tipo_choices": Certificado.TIPO_CHOICES,
        "q": q,
        "tipo": tipo,
        "status": status,
    })
    return render(request, "commons/admin_panel/certificados.html", ctx)


@admin_panel_required
def admin_certificado_form(request, pk=None):
    instance = get_object_or_404(Certificado, pk=pk) if pk else None
    FormCert = _construir_model_form(
        Certificado,
        fields=["participante", "atividade", "layout", "tipo_certificado", "data_atividade", "carga_horaria", "emitido", "publicado"],
    )
    if request.method == "POST":
        if instance and request.POST.get("acao") == "excluir":
            instance.delete()
            messages.success(request, "Certificado excluído.")
            return redirect("commons:admin_certificados")
        form = _estilizar_form_bootstrap(FormCert(request.POST, instance=instance))
        if form.is_valid():
            form.save()
            messages.success(request, "Certificado salvo com sucesso!")
            return redirect("commons:admin_certificados")
    else:
        form = _estilizar_form_bootstrap(FormCert(instance=instance))

    ctx = _base_admin_context("certificados")
    ctx.update({
        "titulo": "Editar Certificado" if instance else "Novo Certificado",
        "form": form,
        "voltar_url": reverse("commons:admin_certificados"),
        "permite_excluir": bool(instance),
    })
    return render(request, "commons/admin_panel/catalogo_form.html", ctx)


@admin_panel_required
def admin_layouts_certificado(request):
    if request.method == "POST":
        acao = (request.POST.get("acao") or "").strip()
        lid = request.POST.get("layout_id")
        if lid and lid.isdigit():
            layout = get_object_or_404(LayoutCertificado, pk=int(lid))
            if acao == "marcar_padrao":
                LayoutCertificado.objects.filter(conferencia=layout.conferencia).update(padrao=False)
                layout.padrao = True
                layout.save(update_fields=["padrao"])
                messages.success(request, f"Layout '{layout.nome}' definido como padrão para {layout.conferencia}!")
            elif acao == "duplicar":
                layout.pk = None
                layout.id = None
                layout.nome = f"{layout.nome} (Cópia)"
                layout.padrao = False
                layout.save()
                messages.success(request, f"Layout duplicado como '{layout.nome}'!")
            elif acao == "excluir":
                nome = layout.nome
                layout.delete()
                messages.success(request, f"Layout '{nome}' removido.")
        return redirect("commons:admin_layouts_certificado")

    layouts = LayoutCertificado.objects.select_related("conferencia").order_by("-padrao", "conferencia__nome", "nome")
    ctx = _base_admin_context("layouts")
    ctx["layouts"] = layouts
    return render(request, "commons/admin_panel/layouts_certificado.html", ctx)


@admin_panel_required
def admin_layout_certificado_form(request, pk=None):
    instance = get_object_or_404(LayoutCertificado, pk=pk) if pk else None
    FormLayout = _construir_model_form(LayoutCertificado, fields="__all__")

    if request.method == "POST":
        if instance and request.POST.get("acao") == "excluir":
            nome = instance.nome
            instance.delete()
            messages.success(request, f"Layout '{nome}' excluído.")
            return redirect("commons:admin_layouts_certificado")
        form = _estilizar_form_bootstrap(FormLayout(request.POST, request.FILES, instance=instance))
        if form.is_valid():
            obj = form.save(commit=False)
            # Validação de JSON dos campos de configuração se presentes
            for json_field in ("instituicoes_config", "assinaturas_config"):
                val = getattr(obj, json_field, None)
                if isinstance(val, str) and val.strip():
                    try:
                        json.loads(val)
                    except json.JSONDecodeError:
                        messages.error(request, f"JSON inválido no campo '{json_field}'.")
                        ctx = _base_admin_context("layouts")
                        ctx.update({
                            "titulo": "Editar Layout de Certificado" if instance else "Novo Layout de Certificado",
                            "form": form,
                            "voltar_url": reverse("commons:admin_layouts_certificado"),
                            "permite_excluir": bool(instance),
                        })
                        return render(request, "commons/admin_panel/catalogo_form.html", ctx)
            obj.save()
            if obj.padrao:
                LayoutCertificado.objects.filter(conferencia=obj.conferencia).exclude(pk=obj.pk).update(padrao=False)
            messages.success(request, f"Layout '{obj.nome}' salvo com sucesso!")
            return redirect("commons:admin_layouts_certificado")
    else:
        form = _estilizar_form_bootstrap(FormLayout(instance=instance))

    ctx = _base_admin_context("layouts")
    ctx.update({
        "titulo": "Editar Layout de Certificado" if instance else "Novo Layout de Certificado",
        "form": form,
        "voltar_url": reverse("commons:admin_layouts_certificado"),
        "permite_excluir": bool(instance),
    })
    return render(request, "commons/admin_panel/catalogo_form.html", ctx)


# ============================================================
# 8. CATÁLOGO CRUD GENÉRICO PARA TODOS OS DEMAIS MODELOS
# ============================================================

@admin_panel_required
def admin_catalogo_lista(request, slug):
    cfg = _get_catalogo_config(slug)
    if not cfg:
        raise Http404("Catálogo administrativo não encontrado.")

    model = cfg["model"]
    q = (request.GET.get("q") or "").strip()
    qs = model.objects.all()

    if q and cfg.get("search_fields"):
        query_q = Q()
        for sf in cfg["search_fields"]:
            query_q |= Q(**{f"{sf}__icontains": q})
        qs = qs.filter(query_q)

    if cfg.get("ordering"):
        qs = qs.order_by(*cfg["ordering"])

    paginator = Paginator(qs.distinct(), 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    rows = []
    for obj in page_obj.object_list:
        vals = []
        for _, getter in cfg["list_columns"]:
            try:
                vals.append(getter(obj))
            except Exception:
                vals.append("-")
        rows.append({"obj": obj, "values": vals})

    ctx = _base_admin_context(f"cat_{slug}")
    ctx.update({
        "cfg": cfg,
        "columns": [c[0] for c in cfg["list_columns"]],
        "rows": rows,
        "page_obj": page_obj,
        "q": q,
    })
    return render(request, "commons/admin_panel/catalogo_lista.html", ctx)


@admin_panel_required
def admin_catalogo_form(request, slug, pk=None):
    cfg = _get_catalogo_config(slug)
    if not cfg:
        raise Http404("Catálogo administrativo não encontrado.")

    model = cfg["model"]
    instance = get_object_or_404(model, pk=pk) if pk else None
    FormClass = _construir_model_form(model, fields=cfg.get("fields"))

    if request.method == "POST":
        if instance and request.POST.get("acao") == "excluir":
            nome_obj = str(instance)
            instance.delete()
            messages.success(request, f"{cfg['singular']} '{nome_obj}' excluído(a) com sucesso.")
            return redirect("commons:admin_catalogo_lista", slug=slug)

        post_data = request.POST.copy()
        if slug == "conferencias" and not (post_data.get("slug") or "").strip() and post_data.get("nome"):
            post_data["slug"] = slugify(post_data["nome"])

        form = _estilizar_form_bootstrap(FormClass(post_data, request.FILES, instance=instance))
        if form.is_valid():
            obj = form.save()
            messages.success(request, f"{cfg['singular']} '{obj}' salvo(a) com sucesso!")
            return redirect("commons:admin_catalogo_lista", slug=slug)
        else:
            messages.error(request, "Verifique os campos destacados abaixo.")
    else:
        form = _estilizar_form_bootstrap(FormClass(instance=instance))

    ctx = _base_admin_context(f"cat_{slug}")
    ctx.update({
        "titulo": f"Editar {cfg['singular']}" if instance else f"Novo(a) {cfg['singular']}",
        "cfg": cfg,
        "form": form,
        "voltar_url": reverse("commons:admin_catalogo_lista", kwargs={"slug": slug}),
        "permite_excluir": bool(instance),
    })
    return render(request, "commons/admin_panel/catalogo_form.html", ctx)
