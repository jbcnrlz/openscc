from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import DetailView, UpdateView, View

from commons.services import (
    ESTILOS_GUIA_TUTOR,
    SECOES_GUIA_TUTOR,
    criarPromptGuiaTutor,
    extrair_texto_pdf,
)
from ..forms import EditarGuiaTutorForm
from ..models import Assunto, Fontes, GuiaTutor, Parte, Problema


def _coletar_texto_fontes(fontes_qs):
    """Extrai texto das fontes selecionadas de forma resiliente."""
    blocos = []
    for fp in fontes_qs:
        try:
            conteudo_extraido = extrair_texto_pdf([fp.fonte.path, fp.nome])
            texto_completo = "\n".join(conteudo_extraido)
            blocos.append(f"FONTE - {fp.nome}\n{texto_completo}")
        except Exception as e:
            blocos.append(f"FONTE - {fp.nome}\n(Não foi possível extrair o arquivo: {e})")
    return "\n\n".join(blocos)


def _gerar_conteudo_guia_flexivel(problema, request, guia_existente=None):
    """
    Lê as configurações flexíveis enviadas pelo docente (modo, estilo, seções modulares,
    instruções extras, layout do assunto, fontes selecionadas e partes) e gera o conteúdo via IA.
    """
    post = request.POST
    modo_geracao = (post.get("modo_geracao") or ("refinar" if guia_existente and post.get("instrucoes_extras") else "novo")).strip().lower()
    if modo_geracao not in ("novo", "refinar", "complementar"):
        modo_geracao = "novo"

    estilo = (post.get("estilo") or "equilibrado").strip().lower()
    secoes_selecionadas = post.getlist("secoes")
    instrucoes_extras = (post.get("instrucoes_extras") or "").strip()

    # Controle de uso do layout padrão do assunto (ativo por padrão quando não enviado no form rápido)
    if "config_avancada" in post:
        usar_layout_assunto = post.get("usar_layout_assunto") == "on"
    else:
        usar_layout_assunto = True
    instrucoes_assunto = (problema.assunto.layoutGuiaTutor or "") if usar_layout_assunto else ""

    # Seleção flexível de partes (ou todas por padrão)
    partes_qs = Parte.objects.filter(problema=problema).order_by("ordem")
    partes_ids = [int(pid) for pid in post.getlist("partes_ids") if pid.isdigit()]
    if partes_ids:
        partes_filtradas = partes_qs.filter(id__in=partes_ids)
        if partes_filtradas.exists():
            partes_qs = partes_filtradas
    texto_problema = "\n\n".join([f"Parte {p.ordem}: {p.enunciado}" for p in partes_qs])

    # Seleção flexível de fontes PDF (sempre respeitando Fontes.acessiveis_para)
    if post.get("selecionou_fontes") == "1":
        fontes_ids = [int(fid) for fid in post.getlist("fontes_ids") if fid.isdigit()]
        fontes_qs = Fontes.acessiveis_para(request.user).filter(id__in=fontes_ids)
    else:
        fontes_qs = problema.fontes.all()
    fontes_info = _coletar_texto_fontes(fontes_qs)

    conteudo_atual = guia_existente.conteudo if guia_existente else ""

    conteudo_gerado = criarPromptGuiaTutor(
        titulo=problema.titulo,
        tema=problema.tema.nome,
        assunto=problema.assunto.nome,
        objetivos=[obj.descricao for obj in problema.objetivos.all()],
        texto_problema=texto_problema,
        fontes_info=fontes_info,
        instrucoesGuia=instrucoes_assunto,
        secoes_selecionadas=secoes_selecionadas or None,
        estilo=estilo,
        instrucoes_extras=instrucoes_extras,
        modo_geracao=modo_geracao,
        conteudo_atual=conteudo_atual,
        user=request.user,
    )

    if modo_geracao == "complementar" and conteudo_atual.strip() and conteudo_gerado:
        return f"{conteudo_atual.rstrip()}\n\n---\n\n{conteudo_gerado.lstrip()}", modo_geracao

    return conteudo_gerado, modo_geracao


class GerarGuiaTutorView(LoginRequiredMixin, View):
    def get(self, request, problema_id):
        return redirect(f"{reverse('mimir:visualizarGuiaTutor', kwargs={'pk': problema_id})}?configurar=1")

    def post(self, request, problema_id):
        problema = get_object_or_404(Problema, id=problema_id)
        if not problema.pode_editar(request.user):
            messages.error(request, "Acesso somente leitura: apenas o criador ou editores autorizados podem gerar o Guia do Tutor.")
            return redirect("mimir:problemaDetail", pk=problema_id)

        try:
            guia_existente = GuiaTutor.objects.filter(problema=problema).first()
            conteudo_guia, modo_usado = _gerar_conteudo_guia_flexivel(
                problema, request, guia_existente=guia_existente
            )

            if conteudo_guia and conteudo_guia.strip():
                guia, created = GuiaTutor.objects.get_or_create(problema=problema)
                guia.conteudo = conteudo_guia.strip()
                guia.save()

                if created:
                    messages.success(request, "Guia do Tutor gerado com sucesso!")
                elif modo_usado == "complementar":
                    messages.success(request, "Novas seções adicionadas ao Guia do Tutor com sucesso!")
                elif modo_usado == "refinar":
                    messages.success(request, "Guia do Tutor refinado pela IA preservando sua estrutura!")
                else:
                    messages.success(request, "Guia do Tutor regenerado com sucesso!")
            else:
                messages.error(request, "A IA retornou um conteúdo vazio ao gerar o Guia do Tutor. Tente novamente.")
        except Exception as e:
            messages.error(request, f"Erro ao gerar Guia do Tutor: {str(e)}")

        if request.POST.get("redirect_to") == "editar":
            return redirect("mimir:editarGuiaTutor", problema_id=problema_id)
        return redirect("mimir:visualizarGuiaTutor", pk=problema_id)


class VisualizarGuiaTutorView(LoginRequiredMixin, DetailView):
    model = Problema
    template_name = "mimir/guiaTutor.html"
    context_object_name = "problema"

    def get_queryset(self):
        return Problema.para_usuario(self.request.user).select_related(
            "assunto", "tema"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        guia = getattr(self.object, "guia_tutor", None)
        pode_editar = self.object.pode_editar(self.request.user)

        context["guia_tutor"] = guia
        context["pode_editar_assunto"] = pode_editar
        context["secoes_disponiveis"] = SECOES_GUIA_TUTOR
        context["estilos_disponiveis"] = ESTILOS_GUIA_TUTOR
        context["partes_problema"] = self.object.partes.all().order_by("ordem")
        context["fontes_acessiveis"] = (
            Fontes.acessiveis_para(self.request.user).order_by("-dataCriacao")
            if pode_editar
            else Fontes.objects.none()
        )
        context["fontes_problema_ids"] = set(self.object.fontes.values_list("id", flat=True))
        context["abrir_studio"] = bool(
            pode_editar and (not guia or self.request.GET.get("configurar") == "1")
        )
        return context


class AtualizarGuiaTutorView(LoginRequiredMixin, View):
    def get(self, request, problema_id):
        # Evita erro 405 caso acessado via link direto, levando ao Studio de personalização
        return redirect(f"{reverse('mimir:visualizarGuiaTutor', kwargs={'pk': problema_id})}?configurar=1")

    def post(self, request, problema_id):
        problema = get_object_or_404(Problema, id=problema_id)
        if not problema.pode_editar(request.user):
            messages.error(request, "Acesso somente leitura: apenas o criador ou editores autorizados podem atualizar o Guia do Tutor.")
            return redirect("mimir:visualizarGuiaTutor", pk=problema_id)

        try:
            guia, created = GuiaTutor.objects.get_or_create(problema=problema)
            novo_conteudo, modo_usado = _gerar_conteudo_guia_flexivel(
                problema, request, guia_existente=None if created else guia
            )

            if novo_conteudo and novo_conteudo.strip():
                guia.conteudo = novo_conteudo.strip()
                guia.save()
                if modo_usado == "complementar":
                    messages.success(request, "Novas seções adicionadas ao Guia do Tutor com sucesso!")
                elif modo_usado == "refinar":
                    messages.success(request, "Guia do Tutor refinado com sucesso!")
                else:
                    messages.success(request, "Guia do Tutor atualizado com sucesso!")
            else:
                messages.error(request, "Erro ao atualizar o Guia do Tutor (resposta vazia da IA).")
        except Exception as e:
            messages.error(request, f"Erro ao atualizar guia: {str(e)}")

        if request.POST.get("redirect_to") == "editar":
            return redirect("mimir:editarGuiaTutor", problema_id=problema_id)
        return redirect("mimir:visualizarGuiaTutor", pk=problema_id)


class EditarGuiaTutorView(LoginRequiredMixin, UpdateView):
    model = GuiaTutor
    form_class = EditarGuiaTutorForm
    template_name = "mimir/editarGuiaTutor.html"
    context_object_name = "guia_tutor"

    def get_object(self, queryset=None):
        problema_id = self.kwargs.get("problema_id")
        problema = get_object_or_404(
            Problema.editaveis_por(self.request.user),
            id=problema_id,
        )
        guia_tutor, _ = GuiaTutor.objects.get_or_create(
            problema=problema,
            defaults={"conteudo": f"## Guia do Tutor - {problema.titulo}\n\n"},
        )
        return guia_tutor

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["problema"] = self.object.problema
        context["secoes_disponiveis"] = SECOES_GUIA_TUTOR
        context["estilos_disponiveis"] = ESTILOS_GUIA_TUTOR
        return context

    def get_success_url(self):
        messages.success(self.request, "Guia do Tutor salvo com sucesso!")
        return reverse_lazy("mimir:visualizarGuiaTutor", kwargs={"pk": self.object.problema.id})
