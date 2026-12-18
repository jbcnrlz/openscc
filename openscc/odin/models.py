import math
from datetime import date
from django.db import models
from django.db.models import Sum
from django.db import models
from django.core.validators import MinValueValidator
from django.contrib.auth.models import User
from mimir.models import isProfessor
from mimir.models import isAluno
from django.utils import timezone
import datetime

def isMembroCEPE(self):
    """
    Verifica se o usuário pertence a um grupo específico
    """
    return self.groups.filter(name="CEPE").exists()

User.add_to_class('isAluno', isAluno)
User.add_to_class('isProfessor', isProfessor)

User.add_to_class('isMembroCEPE', isMembroCEPE)

class ScientificProject(models.Model):
    STATUS_CHOICES = [
        ('DRAFT', 'Rascunho (Aluno)'),
        ('PENDING_ADVISOR', 'Aguardando Aceite do Orientador'),
        ('ADVISOR_ACCEPTED', 'Aceito (Aguardando Submissão)'),
        ('SUBMITTED_CEPE', 'Na CEPE (Aguardando Parecerista)'),
        ('UNDER_REVIEW', 'Com Parecerista Ad-hoc'),
        ('REVIEWED', 'Parecer Emitido (Aguardando CEPE)'),
        ('CHANGES_REQUESTED', 'Aprovado com Mudanças'),
        ('IN_PROGRESS', 'Aprovado / Em Andamento'),
        ('REJECTED', 'Rejeitado'),
        ('REPORT_SUBMITTED', 'Relatório Final Entregue'),
        ('FINISHED', 'Concluído'),
    ]

    title = models.CharField(max_length=255, verbose_name="Título do Projeto")
    
    # Atores do Processo
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='my_ics')
    advisor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='advised_ics')
    reviewer = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_ics')
    
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='DRAFT')
    
    # Arquivos e Avaliação
    project_file = models.FileField(upload_to='ic/proposals/', null=True, blank=True)
    final_report_file = models.FileField(upload_to='ic/reports/', null=True, blank=True)
    reviewer_feedback = models.TextField(blank=True, verbose_name="Parecer Técnico")
    
    # Controle de Prazos
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_renewed = models.BooleanField(default=False)

    cepe_feedback = models.TextField(blank=True, null=True, verbose_name="Observações da CEPE")
    cepe_reviewer = models.ForeignKey(
        User, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True, 
        related_name='cepe_judgments',
        verbose_name="Membro da CEPE Responsável"
    )

    def approve_project(self):
        """Inicia a vigência de 1 ano ao ser aprovado pelo parecerista"""
        self.status = 'IN_PROGRESS'
        self.start_date = timezone.now().date()
        self.end_date = self.start_date + datetime.timedelta(days=365)
        self.save()

    def renew_project(self):
        """Renova por mais 1 ano (limite de 1 renovação)"""
        if not self.is_renewed and self.end_date:
            self.end_date = self.end_date + datetime.timedelta(days=365)
            self.is_renewed = True
            self.save()

class FormativeAxis(models.Model):
    """Cadastro global de Eixos Formativos com seleção de cor"""
    name = models.CharField(max_length=200, verbose_name="Nome do Eixo Formativo")
    color = models.CharField(max_length=7, default="#0d6efd", verbose_name="Cor de Exibição")

    class Meta:
        verbose_name = "Eixo Formativo"
        verbose_name_plural = "Eixos Formativos"
        ordering = ['name']

    def __str__(self):
        return self.name

class TechnologicalAxis(models.Model):
    """Cadastro global de Eixos Tecnológicos"""
    name = models.CharField(max_length=150, unique=True, verbose_name="Eixo Tecnológico")
    description = models.TextField(blank=True, verbose_name="Descrição do Eixo")

    class Meta:
        verbose_name = "Eixo Tecnológico"
        verbose_name_plural = "Eixos Tecnológicos"
        ordering = ['name']

    def __str__(self):
        return self.name

class Modality(models.Model):
    """Cadastro global de Modalidades de Ensino"""
    name = models.CharField(max_length=50, unique=True, verbose_name="Modalidade")

    class Meta:
        verbose_name = "Modalidade"
        verbose_name_plural = "Modalidades"
        ordering = ['name']

    def __str__(self):
        return self.name

# --- 1. Dados Institucionais e Legais ---

class Course(models.Model):
    """Representa os Dados Gerais do Curso [cite: 2703, 2709]"""
    professor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='my_courses')
    
    name = models.CharField(max_length=200, verbose_name="Nome do Curso")
    reference_axis = models.ForeignKey(TechnologicalAxis, on_delete=models.PROTECT, verbose_name="Eixo Tecnológico")
    modality = models.ForeignKey(Modality, on_delete=models.PROTECT, verbose_name="Modalidade")    
    
    # Prazos e Vagas [cite: 2709]
    min_semesters = models.PositiveIntegerField(verbose_name="Prazo mínimo de integralização")
    max_semesters = models.PositiveIntegerField(verbose_name="Prazo máximo de integralização")
    total_vacancies = models.PositiveIntegerField(verbose_name="Vagas totais semestrais")

    def __str__(self):
        return self.name

class PPCProposal(models.Model):
    """Contextualização e Histórico de Atualizações do PPC [cite: 2423, 2475]"""
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='ppcs')
    version_semester = models.CharField(max_length=20, verbose_name="Ano/Semestre (Ex: 2024/1º Sem.)")
    update_type = models.CharField(max_length=100, verbose_name="Tipo (Implantação, Reestruturação)")
    legal_act = models.CharField(max_length=255, verbose_name="Ato Legal (Portaria/Decreto)")
    
    # Justificativa e Objetivos [cite: 2718, 2758]
    justification = models.TextField(verbose_name="Justificativa")
    general_objective = models.TextField(verbose_name="Objetivo do Curso")
    graduate_profile = models.TextField(verbose_name="Perfil Profissional do Egresso")
    
    is_active = models.BooleanField(default=False, verbose_name="PPC Vigente?")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"PPC {self.course.name} - {self.version_semester}"

# --- 2. Competências e Infraestrutura ---

class Competence(models.Model):
    """Perfil Profissional: Mapeamento de competências profissionais e socioemocionais [cite: 2811, 2872]"""
    COMPETENCE_TYPES = [
        ('PROFESSIONAL', 'Profissional'),
        ('SOCIOEMOTIONAL', 'Socioemocional'),
    ]
    description = models.TextField(verbose_name="Descrição da Competência")
    type = models.CharField(max_length=20, choices=COMPETENCE_TYPES)

    def __str__(self):
        return f"[{self.get_type_display()}] {self.description[:50]}..."

class Infrastructure(models.Model):
    """Mapeamento de Laboratórios ou Ambientes de Aprendizagem [cite: 4734, 4738]"""
    name = models.CharField(max_length=150, verbose_name="Laboratório ou Ambiente")
    capacity = models.PositiveIntegerField(verbose_name="Capacidade")
    location = models.CharField(max_length=150, verbose_name="Localização")

    def __str__(self):
        return self.name

# --- 3. Catálogo de Componentes Curriculares (Ementário) ---

class Discipline(models.Model):
    """A forma base de uma disciplina, refletindo o ementário detalhado [cite: 3014, 3018, 3030]"""
    
    name = models.CharField(max_length=200, verbose_name="Componente")
    code = models.CharField(max_length=20, unique=True, verbose_name="Sigla")
    formative_axis = models.ForeignKey(FormativeAxis, on_delete=models.PROTECT, verbose_name="Eixo Formativo")
    
    # Carga Horária Detalhada (Aulas) 
    theory_classes = models.PositiveIntegerField(default=0, verbose_name="Aulas Presenciais (Sala)")
    lab_classes = models.PositiveIntegerField(default=0, verbose_name="Aulas Presenciais (Lab.)")
    online_classes = models.PositiveIntegerField(default=0, verbose_name="Aulas On-line")
    
    # Estrutura Pedagógica [cite: 3030, 3033, 3035, 3046]
    learning_objectives = models.TextField(verbose_name="Objetivos de Aprendizagem", blank=True)
    syllabus = models.TextField(verbose_name="Ementa", blank=True)
    methodology = models.TextField(verbose_name="Metodologias Propostas",blank=True)
    assessment_criteria = models.TextField(verbose_name="Instrumentos de Avaliação Propostos",blank=True)
    
    # Bibliografias [cite: 3048, 3053]
    basic_bibliography = models.TextField(verbose_name="Bibliografia Básica", blank=True)
    complementary_bibliography = models.TextField(verbose_name="Bibliografia Complementar",blank=True)

    # Relacionamentos M2M para rastreabilidade [cite: 2884, 4744]
    competencies = models.ManyToManyField(Competence, related_name='disciplines', verbose_name="Competências Desenvolvidas")
    labs_required = models.ManyToManyField(Infrastructure, blank=True, related_name='disciplines')

    prerequisites = models.ManyToManyField(
        'self', 
        symmetrical=False, 
        blank=True, 
        related_name='required_by', 
        verbose_name="Pré-requisitos"
    )

    @property
    def total_classes(self):
        return self.theory_classes + self.lab_classes + self.online_classes

    def __str__(self):
        return f"{self.code} - {self.name}"

# --- 4. A Matriz Curricular (A Grade do PPC) ---

class CurriculumMatrix(models.Model):
    """Tabela de componentes e distribuição por semestre no PPC [cite: 2952, 2978]"""
    OFFERING_TYPES = [
        ('PRESENCIAL', 'Presencial'),
        ('ONLINE', 'On-line'),
    ]

    ppc = models.ForeignKey(PPCProposal, on_delete=models.CASCADE, related_name='matrix_items')
    discipline = models.ForeignKey(Discipline, on_delete=models.PROTECT, related_name='curriculum_allocations')
    
    semester = models.PositiveIntegerField(validators=[MinValueValidator(1)], verbose_name="Semestre")
    offering = models.CharField(max_length=20, choices=OFFERING_TYPES, default='PRESENCIAL', verbose_name="Oferta")
    is_elective = models.BooleanField(default=False, verbose_name="É optativa?") # O asterisco (*) no documento [cite: 2979]

    class Meta:
        ordering = ['semester', 'discipline__name']
        unique_together = ('ppc', 'discipline')

    def __str__(self):
        return f"{self.semester}º Sem - {self.discipline.name} ({self.ppc.version_semester})"

# --- 5. Outros Componentes Curriculares ---

class ComplementaryComponent(models.Model):
    """Componentes com horas externas à matriz de aulas [cite: 2998, 4609, 4641, 4668]"""
    COMPONENT_TYPES = [
        ('TG', 'Trabalho de Graduação'),
        ('ESTAGIO', 'Estágio Curricular Supervisionado'),
        ('AACC', 'Atividades Acadêmico-Científico-Culturais'),
    ]
    
    ppc = models.ForeignKey(PPCProposal, on_delete=models.CASCADE, related_name='complementary_components')
    type = models.CharField(max_length=20, choices=COMPONENT_TYPES)
    total_hours = models.PositiveIntegerField(verbose_name="Total de Horas")
    start_semester = models.PositiveIntegerField(verbose_name="Obrigatório a partir do Semestre")
    description = models.TextField(blank=True)

    def __str__(self):
        return f"{self.get_type_display()} - {self.ppc}"

class VestibularCampaign(models.Model):
    """Campanha de Captação e Previsão de Demanda (Yield Management)"""
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='campaigns')
    name = models.CharField(max_length=150, verbose_name="Nome da Campanha (Ex: Vestibular 2026/1)")
    
    # 1. Período da Campanha (Captação)
    start_date = models.DateField(verbose_name="Início da Captação")
    end_date = models.DateField(verbose_name="Fim da Campanha")
    
    # 2. Período Oficial de Inscrições (NOVO)
    inscription_start_date = models.DateField(null=True, blank=True, verbose_name="Início das Inscrições")
    inscription_end_date = models.DateField(null=True, blank=True, verbose_name="Fim das Inscrições")
    
    # Restrições do Modelo de Otimização
    vacancies = models.PositiveIntegerField(verbose_name="Vagas Disponíveis")
    min_inscriptions = models.PositiveIntegerField(default=60, verbose_name="Mínimo de Inscritos Totais")
    
    # Taxas de Presença (1 - Evasão)
    yield_paid = models.FloatField(default=0.60, verbose_name="Taxa de Presença Esperada (Pagantes)")
    yield_sponsored = models.FloatField(default=0.72, verbose_name="Taxa de Presença Esperada (Patrocinados)")
    
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        User, 
        on_delete=models.CASCADE, 
        related_name='my_campaigns',
        null=True, 
        blank=True
    )

    collaborators = models.ManyToManyField(
        User,
        related_name='collaborating_campaigns',
        blank=True,
        verbose_name="Colaboradores"
    )

    class Meta:
        verbose_name = "Campanha de Vestibular"
        verbose_name_plural = "Campanhas de Vestibular"
        ordering = ['-start_date']

    def __str__(self):
        return f"{self.name} - {self.course.name}"

    @property
    def effective_start_date(self):
        """Usa a data de inscrição se existir, senão cai para a data da campanha de marketing"""
        return self.inscription_start_date if self.inscription_start_date else self.start_date

    @property
    def effective_end_date(self):
        """Usa a data final de inscrição se existir, senão cai para a data final da campanha"""
        return self.inscription_end_date if self.inscription_end_date else self.end_date

    @property
    def total_days(self):
        """Total de dias reais de captação (Base da Curva S)"""
        return max(1, (self.effective_end_date - self.effective_start_date).days + 1)
        
    @property
    def elapsed_days(self):
        """Quantos dias já se passaram desde a abertura das INSCRIÇÕES"""
        from datetime import date
        hoje = date.today()
        if hoje < self.effective_start_date: return 0
        if hoje > self.effective_end_date: return self.total_days
        return (hoje - self.effective_start_date).days + 1

    @property
    def accumulated_paid(self):
        from django.db.models import Sum
        return self.daily_records.aggregate(total=Sum('new_paid'))['total'] or 0

    @property
    def accumulated_sponsored(self):
        from django.db.models import Sum
        return self.daily_records.aggregate(total=Sum('sponsored_released'))['total'] or 0

    def get_yield_projections(self, periodo_override=None):
        """O Motor de Inferência Preditiva (Machine Learning + Andamento + Yield Management)"""
        try:
            from .ml_vestibular import PreditorVestibularOdin
            preditor = PreditorVestibularOdin()
            res = preditor.projetar_campanha_odin(self, periodo_override=periodo_override)
            # Remove chave interna de array numpy para serialização limpa no template
            res.pop('_curva_aprendida_grid', None)
            return res
        except Exception:
            if self.elapsed_days == 0:
                return {'projecao_final_pagantes': 0, 's_alvo': 0, 'liberar_hoje': 0, 'progresso_esperado_pct': 0}

            import math
            dias = self.total_days
            step = 6.0 / (dias - 1) if dias > 1 else 0
            curva = [1 / (1 + math.exp(-(-3.0 + (i * step)))) for i in range(dias)]
            curva_historica = [c / curva[-1] for c in curva]

            dia_index = self.elapsed_days - 1
            progresso_esperado = curva_historica[dia_index]
            
            pagantes_atuais = self.accumulated_paid
            patrocinios_atuais = self.accumulated_sponsored

            if progresso_esperado < 0.05 or pagantes_atuais == 0:
                projecao_final = 0
            else:
                projecao_final = pagantes_atuais / progresso_esperado

            gap_vagas = self.vacancies - (self.yield_paid * projecao_final)
            s_vagas = max(0, gap_vagas / self.yield_sponsored)
            s_volume = max(0, self.min_inscriptions - projecao_final)
            
            s_alvo = math.ceil(max(s_vagas, s_volume))
            liberar_hoje = max(0, s_alvo - patrocinios_atuais)

            return {
                'progresso_esperado_pct': round(progresso_esperado * 100, 1),
                'projecao_final_pagantes': int(projecao_final),
                's_alvo': s_alvo,
                'liberar_hoje': liberar_hoje
            }

    def get_chart_data(self, periodo_override=None):
        """Prepara os dados da campanha usando a curva aprendida pelo modelo de ML e o andamento real"""
        try:
            from .ml_vestibular import PreditorVestibularOdin
            preditor = PreditorVestibularOdin()
            return preditor.gerar_dados_grafico_campanha(self, periodo_override=periodo_override)
        except Exception as e:
            import json
            return json.dumps({
                'labels': ['Erro de Cálculo', str(e)],
                'projetada': [0, 0],
                'cenario_otimista': [0, 0],
                'cenario_pessimista': [0, 0],
                'real_pagantes': [0, 0],
                'real_patrocinados': [0, 0]
            })

class CampaignDailyRecord(models.Model):
    """Input diário do funil para corrigir as predições do algoritmo"""
    campaign = models.ForeignKey(VestibularCampaign, on_delete=models.CASCADE, related_name='daily_records')
    date = models.DateField(default=date.today, verbose_name="Data de Registro")
    
    new_paid = models.PositiveIntegerField(default=0, verbose_name="Novos Inscrições Pagas")
    sponsored_released = models.PositiveIntegerField(default=0, verbose_name="Patrocínios Liberados Hoje")
    
    class Meta:
        ordering = ['-date']
        unique_together = ('campaign', 'date') # Apenas 1 registro por dia por campanha

    def __str__(self):
        return f"{self.date.strftime('%d/%m/%Y')} - {self.campaign.name}"

# --- 7. Gestão de Ações e Leads do Vestibular (CRM) ---

class CampaignAction(models.Model):
    """Eventos, feiras escolares ou ações de panfletagem de uma campanha"""
    STATUS_CHOICES = [
        ('PLANNED', 'Planejada'),
        ('EXECUTING', 'Em Execução'),
        ('COMPLETED', 'Concluída'),
        ('CANCELLED', 'Cancelada'),
    ]

    campaign = models.ForeignKey(
        VestibularCampaign, 
        on_delete=models.CASCADE, 
        related_name='actions',
        null=True,   # <--- Adicionado
        blank=True   # <--- Adicionado
    )

    is_global = models.BooleanField(
        default=False,
        verbose_name="Ação Global (Válida para todas as campanhas)"
    )
    
    title = models.CharField(max_length=200, verbose_name="Título da Ação (Ex: Feira na Escola Estadual)")
    description = models.TextField(verbose_name="Descrição e Objetivos", blank=True)
    scheduled_date = models.DateField(verbose_name="Data Prevista")
    location = models.CharField(max_length=200, verbose_name="Local / Endereço", blank=True)
    
    # Responsável pela execução
    responsible = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='campaign_actions', verbose_name="Responsável")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PLANNED', verbose_name="Status")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Ação da Campanha"
        verbose_name_plural = "Ações da Campanha"
        ordering = ['-scheduled_date']

    def __str__(self):
        return f"{self.title} - {self.campaign.name}"


class ActionExpense(models.Model):
    """Prestação de contas: Notas fiscais, recibos de combustível, alimentação, etc."""
    action = models.ForeignKey(CampaignAction, on_delete=models.CASCADE, related_name='expenses')
    
    description = models.CharField(max_length=200, verbose_name="Descrição do Gasto (Ex: Gasolina, Lanche)")
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Valor (R$)")
    date_incurred = models.DateField(default=date.today, verbose_name="Data do Gasto")
    
    # O upload_to requer que MEDIA_ROOT e MEDIA_URL estejam configurados no settings.py
    receipt_file = models.FileField(upload_to='campaigns/receipts/', verbose_name="Comprovante (NF/Recibo)", null=True, blank=True)

    def __str__(self):
        return f"R$ {self.amount} - {self.description}"


class ActionPhoto(models.Model):
    """Fotos tiradas durante a ação para registro ou uso do marketing"""
    action = models.ForeignKey(CampaignAction, on_delete=models.CASCADE, related_name='photos')
    
    image = models.ImageField(upload_to='campaigns/photos/', verbose_name="Foto da Ação")
    caption = models.CharField(max_length=255, verbose_name="Legenda ou Contexto", blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)


class CampaignLead(models.Model):

    STATUS_CHOICES = [
        ('novo', 'Novo (Não Contatado)'),
        ('em_contato', 'Em Contato'),
        ('isencao', 'Aguardando Isenção/Redução'),
        ('inscrito_nao_pago', 'Inscrito (Boleto Não Pago)'),
        ('pago', 'Inscrição Paga (Confirmado)'),
        ('desistiu', 'Desistiu / Perdeu Interesse'),
    ]

    """Base Central de Interessados (Pré-inscrição)"""
    campaign = models.ForeignKey(
        VestibularCampaign, 
        on_delete=models.CASCADE, 
        related_name='leads',
        null=True,
        blank=True
    )
    
    # Rastreabilidade: de onde essa pessoa veio?
    source_action = models.ForeignKey(CampaignAction, on_delete=models.SET_NULL, null=True, blank=True, related_name='captured_leads', verbose_name="Ação de Origem")
    
    # Dados do prospecto
    name = models.CharField(max_length=200, verbose_name="Nome Completo")
    email = models.EmailField(verbose_name="E-mail", blank=True)
    phone = models.CharField(max_length=20, verbose_name="Celular / WhatsApp")
    
    # Qual curso chamou a atenção dele?
    interested_course = models.ForeignKey(
        Course, 
        on_delete=models.SET_NULL, # Se o curso for apagado, o lead fica com curso vazio
        null=True,                 # Permite nulo no Banco de Dados
        blank=True,                # Permite vazio nos formulários
        related_name='leads',
        verbose_name="Curso de Interesse"
    )
    
    # Status de conversão para a equipe de captação trabalhar depois
    contacted = models.BooleanField(default=False, verbose_name="Já foi contatado?")
    converted_to_paid = models.BooleanField(default=False, verbose_name="Pagou a Inscrição?")

    created_at = models.DateTimeField(auto_now_add=True)

    status = models.CharField(
        max_length=25,
        choices=STATUS_CHOICES,
        default='novo',
        verbose_name="Status do Funil"
    )

    # --- Automação do Funil (preenchidos pelo funil_vestibular.py) ---
    status_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="Última Mudança de Status")
    last_interaction_at = models.DateTimeField(null=True, blank=True, verbose_name="Última Interação")

    # LGPD: candidato que pediu para não receber mais mensagens
    opt_out = models.BooleanField(default=False, verbose_name="Não deseja receber contatos (Descadastrado)")

    # Ordem das etapas do funil (o candidato não volta etapas sozinho)
    FUNNEL_ORDER = {
        'novo': 0,
        'em_contato': 1,
        'isencao': 2,
        'inscrito_nao_pago': 3,
        'pago': 4,
    }

    class Meta:
        verbose_name = "Interessado (Lead)"
        verbose_name_plural = "Interessados (Leads)"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} - {self.interested_course.name if self.interested_course else 'Sem curso definido'}"

class LandingPageConfig(models.Model):
    # Liga essa configuração a uma campanha específica
    campaign = models.OneToOneField(VestibularCampaign, on_delete=models.CASCADE, related_name='landing_config')
    
    # Seção 1: Hero (Topo da página)
    main_headline = models.CharField(max_length=255, default="Transforme seu futuro com a FATEC Marília")
    sub_headline = models.TextField(default="Inscreva-se no vestibular e garanta sua vaga em um dos mercados que mais crescem.")
    primary_color = models.CharField(max_length=7, default="#b11116", verbose_name="Cor Principal (Hexadecimal)") # Vermelho Fatec
    
    # Seção 2: Sobre o Curso
    about_title = models.CharField(max_length=150, default="O que você vai aprender?")
    about_text = models.TextField(blank=True, help_text="Descrição completa do curso.")
    
    # Seção 3: Diferenciais (3 blocos)
    feature_1_title = models.CharField(max_length=100, default="Ensino Público Gratuito")
    feature_1_text = models.CharField(max_length=200, default="Qualidade reconhecida sem mensalidades.")
    
    feature_2_title = models.CharField(max_length=100, default="Foco na Prática")
    feature_2_text = models.CharField(max_length=200, default="Laboratórios modernos e projetos reais.")
    
    feature_3_title = models.CharField(max_length=100, default="Alta Empregabilidade")
    feature_3_text = models.CharField(max_length=200, default="Nossos alunos saem prontos para o mercado.")

    logo = models.ImageField(
        upload_to='campaign_logos/', 
        null=True, 
        blank=True, 
        verbose_name="Logotipo da Campanha/Curso",
        help_text="Formatos recomendados: PNG transparente ou JPG. Altura ideal: 60px."
    )

    def __str__(self):
        return f"Setup LP - {self.campaign.name}"

# --- 8. Automação do Funil de Candidatos ---

class LeadInteraction(models.Model):
    """Interações com o candidato (registradas pela equipe ou pelo sistema)"""
    TYPE_CHOICES = [
        ('CADASTRO', 'Cadastro / Pré-inscrição'),
        ('CONTATO_EMAIL', 'Contato Enviado por E-mail'),
        ('CONTATO_WHATSAPP', 'Contato Enviado por WhatsApp'),
        ('LIGACAO', 'Ligação Telefônica'),
        ('RESPOSTA', 'Candidato Respondeu'),
        ('LINK_CLICADO', 'Clicou no Link de Inscrição'),
        ('ISENCAO_SOLICITADA', 'Solicitou Isenção/Redução'),
        ('INSCRICAO_REALIZADA', 'Inscrição Realizada (Boleto Gerado)'),
        ('PAGAMENTO_CONFIRMADO', 'Pagamento/Isenção Confirmado'),
        ('DESISTENCIA', 'Informou Desistência'),
        ('OPT_OUT', 'Pediu para não ser mais contatado'),
        ('OBSERVACAO', 'Observação da Equipe'),
    ]

    lead = models.ForeignKey(CampaignLead, on_delete=models.CASCADE, related_name='interactions')
    interaction_type = models.CharField(max_length=25, choices=TYPE_CHOICES, verbose_name="Tipo de Interação")
    description = models.TextField(blank=True, verbose_name="Detalhes")
    
    # Quem registrou (vazio quando foi o sistema)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='lead_interactions')
    is_automatic = models.BooleanField(default=False, verbose_name="Registrada pelo Sistema?")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Interação com Candidato"
        verbose_name_plural = "Interações com Candidatos"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.get_interaction_type_display()} - {self.lead.name}"


class LeadStatusHistory(models.Model):
    """Histórico das mudanças de etapa do candidato"""
    lead = models.ForeignKey(CampaignLead, on_delete=models.CASCADE, related_name='status_history')
    from_status = models.CharField(max_length=25, blank=True, verbose_name="Status Anterior")
    to_status = models.CharField(max_length=25, verbose_name="Novo Status")
    reason = models.CharField(max_length=255, blank=True, verbose_name="Motivo da Mudança")
    is_automatic = models.BooleanField(default=False, verbose_name="Mudança Automática?")
    changed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='lead_status_changes')
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Histórico de Status do Candidato"
        verbose_name_plural = "Históricos de Status dos Candidatos"
        ordering = ['-changed_at']

    def _label(self, code):
        return dict(CampaignLead.STATUS_CHOICES).get(code, code or '---')

    @property
    def from_status_display(self):
        return self._label(self.from_status)

    @property
    def to_status_display(self):
        return self._label(self.to_status)

    def __str__(self):
        return f"{self.lead.name}: {self.from_status or '---'} -> {self.to_status}"


class LeadMessageTemplate(models.Model):
    """Mensagens automáticas enviadas quando o candidato entra ou fica parado em uma etapa"""
    CHANNEL_CHOICES = [
        ('EMAIL', 'E-mail'),
        ('WHATSAPP', 'WhatsApp'),
    ]

    name = models.CharField(max_length=150, verbose_name="Nome Interno da Mensagem")
    trigger_status = models.CharField(
        max_length=25, 
        choices=CampaignLead.STATUS_CHOICES, 
        verbose_name="Disparar quando o candidato estiver em"
    )
    channel = models.CharField(max_length=10, choices=CHANNEL_CHOICES, default='EMAIL', verbose_name="Canal")
    
    # Com 0 dias a mensagem sai ao entrar na etapa; com mais dias, sai se o candidato ficar parado
    delay_days = models.PositiveIntegerField(default=0, verbose_name="Dias de espera na etapa")
    
    subject = models.CharField(max_length=200, blank=True, verbose_name="Assunto (apenas E-mail)")
    body = models.TextField(verbose_name="Corpo da Mensagem")
    
    # A Meta exige template aprovado para mensagens enviadas fora da janela de 24h
    whatsapp_template_name = models.CharField(
        max_length=100, 
        blank=True, 
        verbose_name="Template aprovado no WhatsApp Business (opcional)",
        help_text="Se preenchido, envia o template aprovado com os parâmetros {primeiro_nome}, {curso} e {link_inscricao}."
    )

    # Campanha específica (em branco vale para todas)
    campaign = models.ForeignKey(
        VestibularCampaign, 
        on_delete=models.CASCADE, 
        null=True, 
        blank=True, 
        related_name='message_templates',
        verbose_name="Campanha Específica (Opcional)"
    )
    is_active = models.BooleanField(default=True, verbose_name="Ativa?")

    class Meta:
        verbose_name = "Mensagem Automática do Funil"
        verbose_name_plural = "Mensagens Automáticas do Funil"
        ordering = ['trigger_status', 'delay_days', 'channel']

    def __str__(self):
        return f"[{self.get_channel_display()}] {self.name} ({self.get_trigger_status_display()} + {self.delay_days}d)"


class LeadContactMessage(models.Model):
    """Mensagens enviadas aos candidatos (enviadas, pendentes ou com falha)"""
    STATUS_CHOICES = [
        ('PENDING', 'Pendente'),
        ('SENT', 'Enviada'),
        ('FAILED', 'Falhou'),
        ('SKIPPED', 'Ignorada'),
    ]

    lead = models.ForeignKey(CampaignLead, on_delete=models.CASCADE, related_name='contact_messages')
    template = models.ForeignKey(LeadMessageTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name='dispatches')
    channel = models.CharField(max_length=10, choices=LeadMessageTemplate.CHANNEL_CHOICES)
    
    # Etapa do candidato quando a mensagem foi criada
    funnel_status = models.CharField(max_length=25, blank=True, verbose_name="Etapa do Funil")
    
    recipient = models.CharField(max_length=200, verbose_name="Destinatário")
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    error_message = models.TextField(blank=True, verbose_name="Detalhe do Erro")
    attempts = models.PositiveIntegerField(default=0, verbose_name="Tentativas")
    
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Disparo para Candidato"
        verbose_name_plural = "Disparos para Candidatos"
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.get_channel_display()}] {self.lead.name} - {self.get_status_display()}"


class FunnelSettings(models.Model):
    """Configurações do funil editáveis pelo Admin (registro único)"""
    WHATSAPP_PROVIDER_CHOICES = [
        ('manual', 'Manual (Fila de WhatsApp com link wa.me)'),
        ('meta_fila', 'Automático com Fila de Reserva (se a API falhar, vai para a Fila de WhatsApp)'),
        ('console', 'Simulação (apenas imprime no terminal)'),
    ]

    # --- E-mail ---
    email_enabled = models.BooleanField(
        default=True,
        verbose_name="Enviar e-mails automáticos?",
        help_text="Desmarque para pausar os e-mails do funil. As mensagens ficam pendentes e saem quando você reativar."
    )
    email_host = models.CharField(
        max_length=200, blank=True,
        verbose_name="Servidor SMTP",
        help_text="Por exemplo, smtp.gmail.com para Gmail ou smtp.office365.com para Microsoft 365. Se ficar em branco, "
                  "o sistema usa o que estiver no settings.py e, sem servidor configurado, os e-mails só aparecem no terminal."
    )
    email_port = models.PositiveIntegerField(default=587, verbose_name="Porta SMTP")
    email_use_tls = models.BooleanField(default=True, verbose_name="Usar TLS (porta 587)")
    email_use_ssl = models.BooleanField(default=False, verbose_name="Usar SSL (porta 465)")
    email_host_user = models.CharField(max_length=200, blank=True, verbose_name="Usuário (conta que dispara os e-mails)")
    email_host_password = models.CharField(
        max_length=200, blank=True,
        verbose_name="Senha",
        help_text="No Gmail, use uma senha de app (criada em myaccount.google.com/apppasswords), e não a senha normal da conta."
    )
    default_from_email = models.CharField(
        max_length=200, blank=True,
        verbose_name="Remetente exibido",
        help_text='Nome e e-mail que o candidato vê, por exemplo: Vestibular Fatec Marília &lt;vestibular.fatec@gmail.com&gt;'
    )

    # --- WhatsApp ---
    whatsapp_provider = models.CharField(
        max_length=15, choices=WHATSAPP_PROVIDER_CHOICES, default='manual',
        verbose_name="Modo de envio do WhatsApp"
    )
    whatsapp_token = models.CharField(
        max_length=500, blank=True,
        verbose_name="Token da WhatsApp Cloud API",
        help_text="Você encontra o token no painel de desenvolvedores da Meta (developers.facebook.com), dentro do seu app, "
                  "na parte de configuração da API do WhatsApp."
    )
    whatsapp_phone_number_id = models.CharField(max_length=50, blank=True, verbose_name="ID do Número de Telefone (Phone number ID)")
    whatsapp_api_version = models.CharField(max_length=10, default='v21.0', verbose_name="Versão da API")
    whatsapp_template_lang = models.CharField(max_length=10, default='pt_BR', verbose_name="Idioma dos templates aprovados")

    # --- Funil ---
    site_url = models.CharField(
        max_length=200, blank=True,
        verbose_name="Endereço público do sistema",
        help_text="Usado nos links enviados aos candidatos, por exemplo https://openscc.fatecmarilia.edu.br. "
                  "Se ficar em branco, o sistema usa o endereço do settings.py (http://localhost:8000)."
    )
    vestibular_inscricao_url = models.CharField(
        max_length=300, blank=True,
        verbose_name="Link oficial de inscrição do vestibular",
        help_text="Para onde o candidato vai depois de clicar no link das mensagens. Se ficar em branco, ele vai para o site vestibularfatec.com.br."
    )
    immediate_dispatch = models.BooleanField(
        default=True,
        verbose_name="Enviar na hora da mudança de etapa?",
        help_text="Se estiver desmarcado, as mensagens só saem quando o funil for processado, pelo botão Processar Funil ou pela tarefa agendada."
    )
    closing_tolerance_days = models.PositiveIntegerField(
        default=5,
        verbose_name="Dias de tolerância após o fim das inscrições",
        help_text="Depois desse prazo, quem não pagou passa para a etapa Desistiu."
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Configurações do Funil (E-mail e WhatsApp)"
        verbose_name_plural = "Configurações do Funil (E-mail e WhatsApp)"

    def __str__(self):
        return "Configurações do Funil de Candidatos"

    def save(self, *args, **kwargs):
        # Registro único
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        """Retorna o registro de configurações, criando na primeira vez"""
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
