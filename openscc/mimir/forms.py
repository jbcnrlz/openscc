from .models import *
from django import forms
from django.core.validators import FileExtensionValidator
from django.contrib.auth.models import User
import datetime

class EditarGuiaTutorForm(forms.ModelForm):
    class Meta:
        model = GuiaTutor
        fields = ['conteudo']
        widgets = {
            'conteudo': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 25,
                'style': 'font-family: monospace;'
            }),
        }
        labels = {
            'conteudo': 'Conteúdo do Guia'
        }
class TemaForm(forms.ModelForm):
    class Meta:
        model = Tema
        fields = ['nome']
        widgets = {
            'nome': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Digite o nome do tema'
            })
        }
    
    def clean_nome(self):
        nome = self.cleaned_data['nome']
        if len(nome.strip()) < 3:
            raise forms.ValidationError('O nome do tema deve ter pelo menos 3 caracteres.')
        return nome

class ProvaForm(forms.ModelForm):
    class Meta:
        model = Prova
        fields = ['titulo', 'descricao', 'assunto', 'requer_seb', 'seb_config_keys']
        widgets = {
            'titulo': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Título da prova'
            }),
            'descricao': forms.Textarea(attrs={
                'class': 'form-control',
                'placeholder': 'Descrição da prova',
                'rows': 3
            }),
            'assunto': forms.Select(attrs={
                'class': 'form-control'
            }),
            'requer_seb': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
                'role': 'switch',
            }),
            'seb_config_keys': forms.Textarea(attrs={
                'class': 'form-control font-monospace small',
                'rows': 2,
                'placeholder': 'Opcional: uma Browser Exam Key ou Config Key por linha'
            }),
        }

class PerguntaForm(forms.ModelForm):
    class Meta:
        model = Pergunta
        fields = ['assunto', 'pergunta', 'gabarito', 'tipoDePergunta', 'aceita_upload_resposta']
        labels = {
            'assunto': 'Assunto',
            'pergunta': 'Enunciado da Pergunta',
            'gabarito': 'Resposta Correta (Gabarito)',
            'tipoDePergunta': 'Tipo de Pergunta'
        }
        widgets = {
            'pergunta': forms.Textarea(attrs={
                'rows': 6,
                'placeholder': 'Digite o enunciado completo da pergunta...',
                'class': 'form-control'
            }),
            'gabarito': forms.Textarea(attrs={
                'rows': 4,
                'placeholder': 'Digite a resposta correta...',
                'class': 'form-control'
            }),
            'assunto': forms.Select(attrs={'class': 'form-select'}),
            'tipoDePergunta': forms.Select(attrs={'class': 'form-select'}),
            'aceita_upload_resposta': forms.CheckboxInput(attrs={
                'class': 'form-check-input',
                'onchange': 'toggleUploadResposta()',
                'id': 'aceita_upload_checkbox'
            }),
        }
    
    def __init__(self, user, *args, **kwargs):
        # Extrair 'instance' do kwargs antes de chamar o super
        instance = kwargs.get('instance', None)
        
        # Chamar o super corretamente
        super().__init__(*args, **kwargs)
        
        # Filtrar assuntos onde o usuário pode criar/editar (coordenador ou editor do assunto)
        self.fields['assunto'].queryset = Assunto.editaveis_por(user).order_by('nome')
        self.fields['tipoDePergunta'].queryset = TiposDePergunta.objects.all()

class FontesForm(forms.ModelForm):
    class Meta:
        model = Fontes
        fields = ['fonte', 'nome', 'descricao', 'visibilidade']
        widgets = {
            "nome": forms.TextInput(attrs={"class": "form-control", 'accept': '.pdf'}),
            "descricao": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "fonte": forms.FileInput(attrs={"class": "form-control"}),
            "visibilidade": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        super(FontesForm, self).__init__(*args, **kwargs)        
        # Adiciona validação de extensão
        self.fields['fonte'].validators.append(
            FileExtensionValidator(allowed_extensions=['pdf'])
        )

class GeracaoPerguntasForm(forms.Form):
    fontes_selecionadas = forms.ModelMultipleChoiceField(
        queryset=Fontes.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        label="Fontes de Conteúdo (PDFs)",
        required=False,
    )

    assunto = forms.ModelChoiceField(
        queryset=Assunto.objects.none(),
        label="Assunto / Disciplina",
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    prompt_personalizado = forms.CharField(
        widget=forms.Textarea(attrs={
            'rows': 3,
            'class': 'form-control',
            'placeholder': 'Ex: Foque nos capítulos sobre árvores binárias e complexidade; inclua exemplos práticos de código em Python...'
        }),
        required=False,
        label="Tópico Específico / Diretrizes para a IA",
        help_text="Opcional: oriente o foco temático, estilo das alternativas ou restrições pedagógicas."
    )

    nivel_dificuldade = forms.ChoiceField(
        choices=[
            ('facil', 'Fácil (Compreensão e Lembrança — Bloom)'),
            ('medio', 'Médio (Aplicação e Análise — Bloom)'),
            ('dificil', 'Difícil (Avaliação e Estudo de Caso Complexo — Bloom)'),
        ],
        initial='medio',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fontes_selecionadas'].queryset = Fontes.acessiveis_para(user).order_by('-dataCriacao')
        self.fields['assunto'].queryset = Assunto.editaveis_por(user).order_by('nome')

class GerarProblemaForm(forms.Form):
    tema = forms.ModelChoiceField(
        queryset=Tema.objects.none(),
        label="Tema",
        required=True,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    assunto = forms.ModelChoiceField(
        queryset=Assunto.objects.none(), # Alterado para none() na declaração
        label="Assunto",
        required=True,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    fontes = forms.ModelMultipleChoiceField(
        queryset=Fontes.objects.none(),
        label="Fontes de Referência",
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
        help_text="Selecione as fontes que serão usadas como base para gerar o problema"
    )
    objetivos = forms.ModelMultipleChoiceField(
        queryset=ObjetivosAprendizagem.objects.none(), # Alterado para none() preventivamente
        label="Objetivos de Aprendizagem",
        required=True,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'})
    )
    num_partes = forms.IntegerField(
        label="Número de Partes",
        min_value=1,
        max_value=10,
        initial=3,
        required=True,
        widget=forms.NumberInput(attrs={'class': 'form-control'})
    )
    contexto_inicial = forms.CharField(
        label="Contexto Inicial",
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Ex: Um paciente de 45 anos chega à UBS com queixa de...'}),
        required=True,
        help_text="Descreva o cenário inicial do problema"
    )
    data_aplicacao = forms.DateTimeField(
        label="Data de Aplicação",
        required=True,
        widget=forms.DateTimeInput(attrs={'class': 'form-control', 'type': 'datetime-local'})
    )
    
    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        
        # Filtra os Temas do usuário logado (o model usa 'usuario')
        self.fields['tema'].queryset = Tema.objects.filter(usuario=user)
        
        # Filtra as Fontes acessíveis (próprias + públicas)
        self.fields['fontes'].queryset = Fontes.acessiveis_para(user).order_by('-dataCriacao')
        
        # Filtra os Assuntos editáveis pelo usuário logado (coordenador ou editor do assunto)
        self.fields['assunto'].queryset = Assunto.editaveis_por(user).order_by('nome')
        
        self.fields['objetivos'].queryset = ObjetivosAprendizagem.objects.all()
    
class RegerarParteForm(forms.Form):
    parte_ordem = forms.IntegerField(
        label="Número da Parte para Regerar",
        min_value=1,
        required=True
    )
    instrucoes = forms.CharField(
        label="Instruções para Regerar",
        widget=forms.Textarea(attrs={
            'rows': 4,
            'class': 'form-control',
            'placeholder': 'Ex: Adicione mais detalhes sobre os exames...\nMude o desfecho para...\nInclua informações sobre...'
        }),
        required=True,
        help_text="Descreva como você quer que esta parte seja modificada. Seja específico sobre o que mudar, adicionar ou remover."
    )
    
    def __init__(self, *args, **kwargs):
        max_partes = kwargs.pop('max_partes', None)
        super().__init__(*args, **kwargs)
        if max_partes:
            self.fields['parte_ordem'].widget.attrs['max'] = max_partes

class ProblemaForm(forms.ModelForm):
    fontes = forms.ModelMultipleChoiceField(
        queryset=Fontes.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple
    )
    class Meta:
        model = Problema
        fields = ['titulo', 'assunto', 'tema', 'dataAplicacao', 'objetivos', 'fontes','titulo_apresentacao']
        labels = {
            'titulo': 'Título Real (Apenas Professor)',
            'titulo_apresentacao': 'Título de Apresentação (Visão do Aluno)',
        }
        widgets = {
            'dataAplicacao': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'objetivos': forms.CheckboxSelectMultiple(),
        }
    
    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if user:
            self.fields['tema'].queryset = Tema.objects.filter(usuario=user)
            self.fields['fontes'].queryset = Fontes.acessiveis_para(user).order_by('-dataCriacao')
            self.fields['assunto'].queryset = Assunto.editaveis_por(user).order_by('nome')

class SolicitarFeedbackForm(forms.Form):
    """Form para solicitar feedback de especialista"""
    especialista_id = forms.IntegerField(
        widget=forms.HiddenInput(),
        required=True
    )
    mensagem = forms.CharField(
        widget=forms.Textarea(attrs={
            'rows': 3,
            'placeholder': 'Descreva quais aspectos você gostaria que o especialista avalie...'
        }),
        required=False,
        label='Mensagem para o Especialista'
    )

class ResponderFeedbackForm(forms.ModelForm):
    """Form para responder ao feedback recebido"""
    class Meta:
        model = FeedbackEspecialista
        fields = ['resposta_autor']
        widgets = {
            'resposta_autor': forms.Textarea(attrs={
                'rows': 6,
                'placeholder': 'Agradeça o feedback e comente como pretende utilizá-lo nas melhorias...',
                'class': 'form-control'
            }),
        }
        labels = {
            'resposta_autor': 'Sua Resposta'
        }

# forms.py
class AplicacaoProvaForm(forms.ModelForm):
    # Declaramos explicitamente os campos de data para forçar os formatos aceitos (input_formats)
    data_disponivel = forms.DateTimeField(
        label="Data de Início",
        required=True,
        widget=forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local', 'class': 'form-control'}),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S']
    )
    
    data_limite = forms.DateTimeField(
        label="Data Limite",
        required=True,
        widget=forms.DateTimeInput(format='%Y-%m-%dT%H:%M', attrs={'type': 'datetime-local', 'class': 'form-control'}),
        input_formats=['%Y-%m-%dT%H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d %H:%M:%S']
    )

    class Meta:
        model = AplicacaoProva
        fields = ['data_disponivel', 'data_limite', 'tempo_limite', 'disponivel', 'alunos']
        widgets = {
            'tempo_limite': forms.TextInput(attrs={
                'class': 'form-control', 
                'placeholder': '02:00:00'
            }),
            'disponivel': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
    class Meta:
        model = AplicacaoProva
        fields = ['data_disponivel', 'data_limite', 'tempo_limite', 'disponivel', 'alunos']
        widgets = {
            'data_disponivel': forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': 'form-control'}),
            'data_limite': forms.DateTimeInput(attrs={'type': 'datetime-local', 'class': 'form-control'}),
            'tempo_limite': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '02:00:00'}),
            'disponivel': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
    
    def clean(self):
        cleaned_data = super().clean()
        assunto_id = self.data.get('assunto')
        alunos_selecionados = cleaned_data.get('alunos')
        
        # Validar que pelo menos uma forma de seleção foi usada
        if not assunto_id and not alunos_selecionados:
            raise forms.ValidationError(
                "Selecione um assunto para aplicar a prova ou selecione alunos manualmente."
            )
        
        return cleaned_data

class VinculoAlunoAssuntoForm(forms.ModelForm):
    class Meta:
        model = VinculoAlunoAssunto
        fields = ['aluno', 'assunto', 'ano', 'semestre']
        widgets = {
            'aluno': forms.Select(attrs={'class': 'form-select'}),
            'assunto': forms.Select(attrs={'class': 'form-select'}),
            'ano': forms.Select(attrs={'class': 'form-select'}),
            'semestre': forms.Select(attrs={'class': 'form-select'}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Filtrar apenas usuários que são alunos
        self.fields['aluno'].queryset = User.objects.filter(groups__name='Aluno')
        # Filtrar assuntos coordenados pelo usuário atual (professor)
        if 'initial' in kwargs and 'user' in kwargs['initial']:
            user = kwargs['initial']['user']
            self.fields['assunto'].queryset = Assunto.coordenados_por(user).order_by('nome')

class VincularMultiplosAlunosForm(forms.Form):
    assunto = forms.ModelChoiceField(
        queryset=Assunto.objects.none(),
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    ano = forms.ChoiceField(
        choices=VinculoAlunoAssunto.ANO_CHOICES,
        initial=int(datetime.date.today().year),
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    semestre = forms.ChoiceField(
        choices=VinculoAlunoAssunto.SEMESTRE_CHOICES,
        initial=1,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    alunos = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(groups__name='Aluno'),
        widget=forms.SelectMultiple(attrs={'class': 'form-select'}),
        required=True
    )
    
    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if user:
            self.fields['assunto'].queryset = Assunto.coordenados_por(user).order_by('nome')

class TemplateContextoForm(forms.ModelForm):
    class Meta:
        model = TemplateContexto
        fields = ['titulo', 'texto']
        widgets = {
            'titulo': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Ex: Caso Clínico - UBS Padrão'}),
            'texto': forms.Textarea(attrs={'class': 'form-control', 'rows': 8, 'placeholder': 'Digite aqui o esqueleto básico do contexto inicial...'}),
        }

class ObjetivosAprendizagemForm(forms.ModelForm):
    class Meta:
        model = ObjetivosAprendizagem
        fields = ['descricao']
        widgets = {
            'descricao': forms.TextInput(attrs={
                'class': 'form-control', 
                'placeholder': 'Ex: Identificar os principais fatores de risco para a hipertensão arterial sistêmica.'
            }),
        }