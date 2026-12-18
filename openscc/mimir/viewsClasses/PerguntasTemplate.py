from django.views.generic import ListView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Q
from ..models import Pergunta, Assunto, TiposDePergunta


class PerguntasView(LoginRequiredMixin, ListView):
    model = Pergunta
    template_name = 'mimir/listarPerguntas.html'
    context_object_name = 'perguntas'
    paginate_by = 10

    def get_assuntos_acessiveis(self):
        return Assunto.para_usuario(self.request.user)

    def get_queryset(self):
        user = self.request.user
        assuntos_acessiveis = self.get_assuntos_acessiveis()
        qs = (
            Pergunta.objects.filter(assunto__in=assuntos_acessiveis)
            .select_related('assunto', 'assunto__user', 'tipoDePergunta')
            .order_by('-id')
        )

        escopo = (self.request.GET.get('escopo') or 'todos').strip()
        if escopo in ('minhas', 'coordenados'):
            qs = qs.filter(assunto__in=Assunto.editaveis_por(user))
        elif escopo == 'leitura':
            qs = qs.filter(assunto__usuarios=user).exclude(assunto__user=user).exclude(assunto__editores=user)

        search = (self.request.GET.get('search') or '').strip()
        assunto_id = (self.request.GET.get('assunto') or '').strip()
        tipo_id = (self.request.GET.get('tipo') or '').strip()

        if search:
            q_clean = search.lstrip('#').strip()
            if q_clean.isdigit():
                qs = qs.filter(
                    Q(id=int(q_clean)) |
                    Q(pergunta__icontains=search) |
                    Q(gabarito__icontains=search) |
                    Q(assunto__nome__icontains=search)
                )
            else:
                qs = qs.filter(
                    Q(pergunta__icontains=search) |
                    Q(gabarito__icontains=search) |
                    Q(assunto__nome__icontains=search)
                )
        if assunto_id.isdigit():
            qs = qs.filter(assunto_id=int(assunto_id))
        if tipo_id.isdigit():
            qs = qs.filter(tipoDePergunta_id=int(tipo_id))

        return qs.distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        assuntos_acessiveis = self.get_assuntos_acessiveis()
        assuntos_coordenados_ids = set(
            Assunto.editaveis_por(user).values_list('id', flat=True)
        )
        context['titulo'] = 'Banco de Perguntas'
        context['total_perguntas'] = self.get_queryset().count()
        context['assuntos_filtro'] = assuntos_acessiveis.order_by('nome')
        context['assuntos_coordenados_ids'] = assuntos_coordenados_ids
        context['pode_criar_questao'] = bool(assuntos_coordenados_ids)
        context['tipos_filtro'] = TiposDePergunta.objects.all().order_by('descricao')
        context['search_atual'] = (self.request.GET.get('search') or '').strip()
        context['assunto_atual'] = (self.request.GET.get('assunto') or '').strip()
        context['tipo_atual'] = (self.request.GET.get('tipo') or '').strip()
        context['escopo_atual'] = (self.request.GET.get('escopo') or 'todos').strip()
        return context
