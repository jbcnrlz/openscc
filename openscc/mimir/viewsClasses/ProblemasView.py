from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.views.generic import ListView, DetailView, CreateView, View, DeleteView
from django.urls import reverse_lazy
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from ..models import *
from ..forms import ProblemaForm, GerarProblemaForm, RegerarParteForm
from commons.services import (
    ESTILOS_GUIA_TUTOR,
    SECOES_GUIA_TUTOR,
    criarPromptGuiaTutor,
    criarPromptParaParte,
    extrair_texto_pdf,
    regerarParte,
)
from django.contrib.auth.models import User
from django.http import Http404
class ProblemaListView(LoginRequiredMixin, ListView):
    model = Problema
    template_name = 'mimir/problemaList.html'
    context_object_name = 'problemas'
    paginate_by = 10

    def get_queryset(self):
        return (
            Problema.para_usuario(self.request.user)
            .select_related('assunto', 'assunto__user', 'criador', 'tema')
            .prefetch_related('editores', 'assunto__editores', 'objetivos', 'partes')
            .order_by('-criado_em')
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context['assuntos_coordenados_ids'] = set(
            Assunto.coordenados_por(user).values_list('id', flat=True)
        )
        context['problemas_editaveis_ids'] = set(
            Problema.editaveis_por(user).values_list('id', flat=True)
        )
        context['problemas_criador_ids'] = {
            p.id for p in context['problemas'] if p.is_criador(user)
        }
        return context

class ProblemaDetailView(LoginRequiredMixin, DetailView):
    model = Problema
    template_name = 'mimir/problemaDetail.html'
    context_object_name = 'problema'

    def get_queryset(self):
        # Retorna todos os problemas para verificação manual de permissão
        return Problema.objects.select_related('assunto', 'assunto__user', 'criador', 'tema').prefetch_related('editores')

    def get_object(self, queryset=None):
        # Obtém o objeto normalmente
        obj = super().get_object(queryset)
        
        # Verifica as permissões: criador/coordenador, editor colaborador, usuário vinculado ao assunto ou especialista
        user = self.request.user
        tem_acesso_caso = obj.usuario_tem_acesso(user)
        tem_feedback = obj.feedbacks.filter(especialista=user).exists()
        
        if not (tem_acesso_caso or tem_feedback):
            raise Http404("Problema não encontrado ou você não tem permissão para visualizá-lo.")
            
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        problema = self.object
        user = self.request.user
        
        # Obter partes ordenadas
        partes = problema.partes.all().order_by('ordem')
        
        # Criador/coordenador ou editor colaborador pode editar o caso
        eh_criador = problema.is_criador(user)
        eh_autor = problema.pode_editar(user)
        eh_editor_colaborador = problema.is_editor_colaborador(user)
        eh_usuario_leitura = (not eh_autor) and problema.assunto.usuario_tem_acesso(user)
        
        # Lista de editores atuais (diretos do caso e herdados do assunto) e usuários disponíveis
        editores_assunto = problema.get_editores_assunto()
        editores_atuais = problema.get_editores_colaboradores()
        excluir_ids = {user.id}
        if problema.criador_id:
            excluir_ids.add(problema.criador_id)
        if problema.assunto_id and problema.assunto.user_id:
            excluir_ids.add(problema.assunto.user_id)
        excluir_ids.update(editores_atuais.values_list('id', flat=True))
        excluir_ids.update(editores_assunto.values_list('id', flat=True))

        editores_disponiveis = (
            User.objects.filter(
                is_active=True,
                groups__name__in=['Professor', 'Tutor', 'Coordenador', 'Especialista'],
            )
            .exclude(id__in=excluir_ids)
            .distinct()
            .order_by('first_name', 'last_name', 'username')
            if eh_criador
            else User.objects.none()
        )
        
        # Obter lista de especialistas (para criador ou editores)
        especialistas = User.objects.filter(
            is_active=True,
            groups__name='Especialista'
        ).exclude(
            id=user.id
        ).order_by('first_name', 'last_name') if eh_autor else User.objects.none()
        
        context['partes'] = partes        
        context['regerar_form'] = RegerarParteForm(max_partes=partes.count()) if eh_autor else None
        context['especialistas'] = especialistas
        context['eh_criador'] = eh_criador
        context['eh_autor'] = eh_autor
        context['eh_editor_colaborador'] = eh_editor_colaborador
        context['eh_usuario_leitura'] = eh_usuario_leitura
        context['editores_assunto'] = editores_assunto
        context['editores_atuais'] = editores_atuais
        context['total_editores_caso'] = len(editores_atuais) + len(editores_assunto)
        context['editores_disponiveis'] = editores_disponiveis
        context['todos_objetivos'] = ObjetivosAprendizagem.objects.all().order_by('descricao') if eh_autor else ObjetivosAprendizagem.objects.none()
        context['objetivos_atuais_ids'] = set(problema.objetivos.values_list('id', flat=True))
        context['user'] = user
        
        return context
class GerarProblemaView(LoginRequiredMixin, View):
    template_name = 'mimir/gerarProblema.html'
    
    def get(self, request):
        form = GerarProblemaForm(user=request.user)
        # Busca os templates do professor logado para alimentar o dropdown
        templates = TemplateContexto.objects.filter(usuario=request.user)
        
        return render(request, self.template_name, {
            'form': form,
            'templates_contexto': templates,
            'secoes_guia_disponiveis': SECOES_GUIA_TUTOR,
            'estilos_guia_disponiveis': ESTILOS_GUIA_TUTOR,
        })
    
    def post(self, request):
        post_data = request.POST.copy()

        # Permite criação rápida inline de Assunto e Tema (igual à tela de geração de perguntas)
        novo_assunto_nome = (post_data.get('novo_assunto_nome') or '').strip()
        if novo_assunto_nome:
            novo_assunto_obj, _ = Assunto.objects.get_or_create(
                user=request.user,
                nome=novo_assunto_nome,
            )
            post_data['assunto'] = str(novo_assunto_obj.id)

        novo_tema_nome = (post_data.get('novo_tema_nome') or '').strip()
        if novo_tema_nome:
            novo_tema_obj, _ = Tema.objects.get_or_create(
                usuario=request.user,
                nome=novo_tema_nome,
            )
            post_data['tema'] = str(novo_tema_obj.id)

        form = GerarProblemaForm(request.user, post_data)

        titulo_apresentacao = (post_data.get('titulo_apresentacao') or '').strip() or None
        titulo_real = (post_data.get('titulo') or '').strip() 
        
        if form.is_valid():
            try:
                # Dados do formulário
                tema = form.cleaned_data['tema']
                assunto = form.cleaned_data['assunto']
                objetivos = form.cleaned_data['objetivos']
                fontes_selecionadas = form.cleaned_data['fontes']
                num_partes = form.cleaned_data['num_partes']
                contexto_inicial = form.cleaned_data['contexto_inicial']
                layout_instrucoes = ""
                
                # NOVO: Se o título real não veio direto do POST solto, constrói o título genérico
                if not titulo_real:
                    titulo_real = f"Problema em {tema.nome} - {assunto.nome}"
                
                if assunto.layoutProblema:
                    try:
                        # CORREÇÃO: passe apenas o caminho do arquivo
                        linhas_layout = extrair_texto_pdf(assunto.layoutProblema.path)
                        layout_instrucoes = "\n".join(linhas_layout)
                    except Exception as e:
                        print(f"Erro ao extrair layout do assunto: {e}")
                        layout_instrucoes = ""
            
                # Criar problema base somente após extrair e gerar as partes com sucesso (evita órfãos)
                if not assunto.pode_editar(request.user):
                    messages.error(request, 'Acesso somente leitura: apenas o coordenador do assunto pode gerar novos problemas neste assunto.')
                    templates = TemplateContexto.objects.filter(usuario=request.user)
                    return render(request, self.template_name, {'form': form, 'templates_contexto': templates})

                completoTudo = ""
                for fp in fontes_selecionadas:
                    conteudo_extraido = extrair_texto_pdf(fp.fonte.path)
                    texto_completo = "\n".join(conteudo_extraido)
                    completoTudo += f"FONTE - {fp.nome}\n" + texto_completo + "\n\n"

                # Gerar partes sequencialmente
                partes_geradas = self.gerar_partes_sequenciais(
                    tema.nome,
                    assunto.nome,
                    [obj.descricao for obj in objetivos],
                    num_partes,
                    contexto_inicial,
                    completoTudo,
                    layout_instrucoes,
                    user=request.user
                )

                problema = Problema.objects.create(
                    titulo=titulo_real, # Usa o título definido
                    titulo_apresentacao=titulo_apresentacao, # NOVO: Salva o título Anti-Spoiler
                    assunto=assunto,
                    criador=request.user,
                    tema=tema,
                    dataAplicacao=form.cleaned_data.get('data_aplicacao'),
                )
                problema.objetivos.set(objetivos)
                problema.fontes.set(fontes_selecionadas)

                # Salvar partes no banco
                for i, enunciado in enumerate(partes_geradas, 1):
                    Parte.objects.create(
                        problema=problema,
                        enunciado=enunciado,
                        ordem=i
                    )

                # Opcional: já gerar o Guia do Tutor personalizado junto com o problema
                if post_data.get('gerar_guia_automatico') == 'on':
                    try:
                        texto_problema_completo = "\n\n".join(
                            [f"Parte {idx}: {enunc}" for idx, enunc in enumerate(partes_geradas, 1)]
                        )
                        conteudo_guia = criarPromptGuiaTutor(
                            titulo=problema.titulo,
                            tema=tema.nome,
                            assunto=assunto.nome,
                            objetivos=[obj.descricao for obj in objetivos],
                            texto_problema=texto_problema_completo,
                            fontes_info=completoTudo,
                            instrucoesGuia=assunto.layoutGuiaTutor or "",
                            secoes_selecionadas=post_data.getlist('secoes_guia') or None,
                            estilo=(post_data.get('estilo_guia') or 'equilibrado').strip(),
                            instrucoes_extras=(post_data.get('instrucoes_guia_extras') or '').strip(),
                            modo_geracao='novo',
                            user=request.user,
                        )
                        if conteudo_guia and conteudo_guia.strip():
                            GuiaTutor.objects.update_or_create(
                                problema=problema,
                                defaults={'conteudo': conteudo_guia.strip()}
                            )
                            messages.success(request, 'Problema e Guia do Tutor personalizado gerados com sucesso!')
                        else:
                            messages.success(request, 'Problema gerado com sucesso! Você pode personalizar o Guia do Tutor abaixo.')
                    except Exception as guia_err:
                        messages.warning(request, f'Problema gerado com sucesso, mas houve falha ao gerar o Guia do Tutor: {guia_err}')
                else:
                    messages.success(request, 'Problema gerado com sucesso!')
                return redirect('mimir:problemaDetail', pk=problema.pk)
                
            except Exception as e:
                messages.error(request, f'Erro ao gerar problema: {str(e)}')
                # Recarrega os templates caso ocorra uma exceção no bloco try
                templates = TemplateContexto.objects.filter(usuario=request.user)
                return render(request, self.template_name, {
                    'form': form, 
                    'templates_contexto': templates,
                    'secoes_guia_disponiveis': SECOES_GUIA_TUTOR,
                    'estilos_guia_disponiveis': ESTILOS_GUIA_TUTOR,
                })
        
        # Recarrega os templates caso o formulário falhe na validação
        templates = TemplateContexto.objects.filter(usuario=request.user)
        return render(request, self.template_name, {
            'form': form, 
            'templates_contexto': templates,
            'secoes_guia_disponiveis': SECOES_GUIA_TUTOR,
            'estilos_guia_disponiveis': ESTILOS_GUIA_TUTOR,
        })    
    
    def gerar_partes_sequenciais(self, tema, assunto, objetivos, num_partes, contexto_inicial, conteudo_fontes, layout_instrucoes="", user=None):
        partes = []
        contexto_accumulado = contexto_inicial
        
        for parte_num in range(1, num_partes + 1):
            resposta = criarPromptParaParte(tema, assunto, objetivos, parte_num, num_partes, contexto_accumulado, conteudo_fontes, layout_instrucoes, user=user)
            if resposta:
                partes.append(resposta)
                contexto_accumulado += f"\n\nParte {parte_num}: {resposta}"
            else:
                # Fallback se a API falhar
                partes.append(f"Parte {parte_num}: Desenvolvimento do problema.")
        
        return partes
class RegerarParteView(LoginRequiredMixin, View):
    def get(self, request, problema_id, parte_ordem=None):
        problema = get_object_or_404(Problema, id=problema_id)
        if not problema.pode_editar(request.user):
            messages.error(request, 'Acesso somente leitura: apenas o criador ou editores autorizados podem regerar partes deste problema.')
            return redirect('mimir:problemaDetail', pk=problema.id)

        if parte_ordem is None:
            parte_ordem = request.GET.get('parte_ordem')

        try:
            parte = get_object_or_404(Parte, problema=problema, ordem=parte_ordem)
            
            form = RegerarParteForm(initial={
                'parte_ordem': parte_ordem,
                'instrucoes': f"Melhore a parte {parte_ordem} mantendo o contexto geral..."
            })
            
            context = {
                'problema': problema,
                'parte': parte,
                'form': form,
                'parte_ordem': parte_ordem
            }
            return render(request, 'mimir/regerarParteForm.html', context)
        except (ValueError, Parte.DoesNotExist):
            messages.error(request, f'Parte {parte_ordem} não encontrada.')
            return self.mostrar_selecao_parte(request, problema)
    
    def mostrar_selecao_parte(self, request, problema):
        """Mostra página para selecionar qual parte regerar"""
        partes = Parte.objects.filter(problema=problema).order_by('ordem')
        context = {
            'problema': problema,
            'partes': partes
        }
        return render(request, 'mimir/selecionarParteRegerar.html', context)

    def post(self, request, problema_id,parte_ordem=None):
        problema = get_object_or_404(Problema, id=problema_id)
        if not problema.pode_editar(request.user):
            messages.error(request, 'Acesso somente leitura: apenas o criador ou editores autorizados podem alterar este problema.')
            return redirect('mimir:problemaDetail', pk=problema.id)
        
        # Extrair texto do layout do assunto
        layout_instrucoes = ""
        if problema.assunto.layoutProblema:
            try:
                linhas_layout = extrair_texto_pdf([problema.assunto.layoutProblema.path, problema.assunto.layoutProblema.name])
                layout_instrucoes = "\n".join(linhas_layout)
            except Exception as e:
                print(f"Erro ao extrair layout do assunto: {e}")
                layout_instrucoes = ""
        # Se parte_ordem não veio na URL, pega do formulário
        parte_ordem = request.POST.get('parte_ordem')

        form = RegerarParteForm(request.POST)

        if form.is_valid():
            parte_ordem = form.cleaned_data['parte_ordem']
            instrucoes = form.cleaned_data['instrucoes']
            
            try:
                # Obter a parte específica
                parte = Parte.objects.get(problema=problema, ordem=parte_ordem)
                
                # Obter partes anteriores para contexto
                partes_anteriores = Parte.objects.filter(
                    problema=problema, 
                    ordem__lt=parte_ordem
                ).order_by('ordem')
                
                contexto_anterior = problema.contexto_inicial if hasattr(problema, 'contexto_inicial') else ""
                for p in partes_anteriores:
                    contexto_anterior += f"\n\nParte {p.ordem}: {p.enunciado}"
                
                # Obter conteúdo das fontes
                completoTudo = ""
                for fp in problema.fontes.all():
                    conteudo_extraido = extrair_texto_pdf([fp.fonte.path,fp.nome])
                    texto_completo = "\n".join(conteudo_extraido)
                    completoTudo += f"FONTE - {fp.nome}\n" + texto_completo + "\n\n"
                
                # Gerar nova parte
                nova_parte = regerarParte(
                    problema.tema.nome, 
                    problema.assunto.nome,
                    [obj.descricao for obj in problema.objetivos.all()],
                    parte_ordem, 
                    contexto_anterior,
                    completoTudo,
                    instrucoes,
                    parte.enunciado,
                    layout_instrucoes,
                    user=request.user 
                )
                #nova_parte = chamarApiLLM(prompt)
                
                if nova_parte:

                    if parte.enunciado != nova_parte:
                        HistoricoParte.objects.create(
                            parte=parte,
                            enunciado=parte.enunciado,
                            salvo_por=request.user
                        )
                    # ----------------------------------

                    # Atualizar a parte existente
                    parte.enunciado = nova_parte
                    parte.save()
                    
                    messages.success(request, f'Parte {parte_ordem} regerada com sucesso!')
                else:
                    messages.error(request, 'Erro ao regerar a parte. Tente novamente.')
                    
            except Parte.DoesNotExist:
                messages.error(request, 'Parte não encontrada.')
            except Exception as e:
                messages.error(request, f'Erro ao regerar parte: {str(e)}')
        
        return redirect('mimir:problemaDetail', pk=problema_id)

class ProblemaCreateView(LoginRequiredMixin, CreateView):
    model = Problema
    form_class = ProblemaForm
    template_name = 'mimir/problemaForm.html'
    success_url = reverse_lazy('mimir:problemaList')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        return kwargs
    
    def form_valid(self, form):
        assunto = form.cleaned_data.get('assunto')
        if assunto and not assunto.pode_editar(self.request.user):
            messages.error(self.request, 'Apenas o coordenador do assunto pode criar novos problemas neste assunto.')
            return redirect('mimir:problemaList')
        form.instance.criador = self.request.user
        return super().form_valid(form)
    
class ProblemaDeleteView(LoginRequiredMixin, DeleteView):
    model = Problema
    template_name = 'mimir/problemaConfirmDelete.html'
    success_url = reverse_lazy('mimir:problemaList')
    context_object_name = 'problema'

    def get_queryset(self):
        from django.db.models import Q
        return Problema.objects.filter(
            Q(criador=self.request.user) | Q(assunto__in=Assunto.coordenados_por(self.request.user))
        ).distinct()

    def delete(self, request, *args, **kwargs):
        messages.success(request, 'Problema excluído com sucesso!')
        return super().delete(request, *args, **kwargs)

class ProblemaDeleteAjaxView(LoginRequiredMixin, View):
    """View para exclusão via AJAX"""
    
    def post(self, request, pk):
        problema = get_object_or_404(Problema, pk=pk)
        if not problema.is_criador(request.user):
            return JsonResponse({
                'success': False,
                'message': 'Apenas o criador do caso (ou coordenador do assunto) pode excluir este problema.'
            }, status=403)
        
        try:
            problema_title = problema.titulo
            problema.delete()
            return JsonResponse({
                'success': True,
                'message': f'Problema "{problema_title}" excluído com sucesso!'
            })
        except Exception as e:
            return JsonResponse({
                'success': False,
                'message': f'Erro ao excluir problema: {str(e)}'
            })