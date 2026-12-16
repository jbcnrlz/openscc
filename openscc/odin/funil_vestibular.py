import datetime
import logging

from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .canais_contato import enviar_email, enviar_whatsapp
from .config_funil import obter_config

logger = logging.getLogger(__name__)

SALT_LINK_CANDIDATO = 'odin.funil.lead'


# ==========================================
# REGRAS DO FUNIL
# ==========================================

# Etapa para onde o candidato vai em cada tipo de interação
REGRAS_INTERACAO = {
    'CADASTRO': None,                        # Já entra como 'novo'
    'CONTATO_EMAIL': 'em_contato',
    'CONTATO_WHATSAPP': 'em_contato',
    'LIGACAO': 'em_contato',
    'RESPOSTA': 'em_contato',
    'LINK_CLICADO': 'em_contato',
    'ISENCAO_SOLICITADA': 'isencao',
    'INSCRICAO_REALIZADA': 'inscrito_nao_pago',
    'PAGAMENTO_CONFIRMADO': 'pago',
    'DESISTENCIA': 'desistiu',
    'OPT_OUT': None,                         # Só bloqueia os contatos (LGPD), a etapa não muda
    'OBSERVACAO': None,
}

# Interações que trazem de volta quem tinha desistido
INTERACOES_DE_REENGAJAMENTO = {'RESPOSTA', 'LINK_CLICADO', 'ISENCAO_SOLICITADA', 'INSCRICAO_REALIZADA', 'PAGAMENTO_CONFIRMADO'}

# Mensagens enviadas pelo sistema (não reiniciam a contagem de dias dos lembretes)
INTERACOES_DE_SAIDA = {'CONTATO_EMAIL', 'CONTATO_WHATSAPP'}

# Etapas em que o candidato ainda não se inscreveu
ETAPAS_DE_CAPTACAO = {'novo', 'em_contato'}

# Etapas finais
ETAPAS_FINAIS = {'pago', 'desistiu'}


# ==========================================
# MENSAGENS PADRÃO (criadas se o banco estiver vazio)
# ==========================================

MENSAGENS_PADRAO = [
    {
        'name': 'Boas-vindas (E-mail)',
        'trigger_status': 'novo', 'channel': 'EMAIL', 'delay_days': 0,
        'subject': 'Fatec Marília: que bom ter você por aqui, {primeiro_nome}!',
        'body': (
            "Olá, {primeiro_nome}!\n\n"
            "Recebemos o seu interesse no curso de {curso} da Fatec Marília ({campanha}).\n\n"
            "O ensino na Fatec é público e gratuito. Para garantir a sua vaga, faça a sua inscrição no vestibular "
            "pelo link abaixo (inscrições até {fim_inscricoes}):\n{link_inscricao}\n\n"
            "Se tiver qualquer dúvida, é só responder este e-mail.\n\n"
            "Equipe de Vestibular - Fatec Marília\n\n"
            "Não quer mais receber nossos contatos? {link_descadastro}"
        ),
    },
    {
        'name': 'Boas-vindas (WhatsApp)',
        'trigger_status': 'novo', 'channel': 'WHATSAPP', 'delay_days': 0,
        'subject': '',
        'body': (
            "Olá, {primeiro_nome}! Aqui é da Fatec Marília 👋 Vimos que você se interessou pelo curso de {curso}. "
            "As inscrições do vestibular vão até {fim_inscricoes}. Faça a sua aqui: {link_inscricao}"
        ),
    },
    {
        'name': 'Follow-up: ainda pensando? (WhatsApp)',
        'trigger_status': 'em_contato', 'channel': 'WHATSAPP', 'delay_days': 3,
        'subject': '',
        'body': (
            "Oi, {primeiro_nome}! Tudo bem? Ficou alguma dúvida sobre o curso de {curso} ou sobre o vestibular da Fatec? "
            "Estamos aqui para ajudar. Link da inscrição: {link_inscricao}"
        ),
    },
    {
        'name': 'Follow-up: prazo das inscrições (E-mail)',
        'trigger_status': 'em_contato', 'channel': 'EMAIL', 'delay_days': 7,
        'subject': '{primeiro_nome}, as inscrições do vestibular Fatec estão chegando ao fim',
        'body': (
            "Olá, {primeiro_nome}!\n\n"
            "Passando para lembrar que as inscrições para o curso de {curso} vão até {fim_inscricoes}.\n"
            "Não deixe para a última hora: {link_inscricao}\n\n"
            "Equipe de Vestibular - Fatec Marília\n\n"
            "Não quer mais receber nossos contatos? {link_descadastro}"
        ),
    },
    {
        'name': 'Orientações de Isenção/Redução (E-mail)',
        'trigger_status': 'isencao', 'channel': 'EMAIL', 'delay_days': 0,
        'subject': 'Sua solicitação de isenção/redução - Vestibular Fatec',
        'body': (
            "Olá, {primeiro_nome}!\n\n"
            "Registramos que você está no processo de isenção/redução da taxa do vestibular para {curso}.\n"
            "Fique atento(a) ao resultado e aos prazos no site oficial do vestibular. Assim que o resultado sair, "
            "conclua a sua inscrição: {link_inscricao}\n\n"
            "Equipe de Vestibular - Fatec Marília"
        ),
    },
    {
        'name': 'Inscrição registrada: lembrete do boleto (E-mail)',
        'trigger_status': 'inscrito_nao_pago', 'channel': 'EMAIL', 'delay_days': 0,
        'subject': 'Falta pouco, {primeiro_nome}! Não esqueça de pagar o boleto',
        'body': (
            "Olá, {primeiro_nome}!\n\n"
            "Sua inscrição para {curso} foi registrada. Ela só é confirmada após o pagamento do boleto, "
            "então não deixe passar o vencimento.\n\n"
            "Equipe de Vestibular - Fatec Marília"
        ),
    },
    {
        'name': 'Lembrete do boleto (WhatsApp)',
        'trigger_status': 'inscrito_nao_pago', 'channel': 'WHATSAPP', 'delay_days': 2,
        'subject': '',
        'body': (
            "Oi, {primeiro_nome}! Lembrete da Fatec Marília: sua inscrição para {curso} só é confirmada após o "
            "pagamento do boleto. Precisa de ajuda? É só responder aqui."
        ),
    },
    {
        'name': 'Inscrição confirmada (E-mail)',
        'trigger_status': 'pago', 'channel': 'EMAIL', 'delay_days': 0,
        'subject': 'Inscrição confirmada! Boa prova, {primeiro_nome}',
        'body': (
            "Olá, {primeiro_nome}!\n\n"
            "Sua inscrição no vestibular para {curso} está confirmada. Acompanhe o local e o horário da prova "
            "no site oficial do vestibular. Boa sorte, esperamos você na Fatec Marília!\n\n"
            "Equipe de Vestibular - Fatec Marília"
        ),
    },
]


def etapas_compativeis(etapa_da_mensagem, etapa_atual):
    """Verifica se a mensagem ainda vale para a etapa atual ('novo' e 'em_contato' contam como a mesma)"""
    if etapa_da_mensagem == etapa_atual:
        return True
    return etapa_da_mensagem in ETAPAS_DE_CAPTACAO and etapa_atual in ETAPAS_DE_CAPTACAO


class MotorFunilVestibular:
    """Automação do funil de candidatos: interações, mudança de etapa e envio das mensagens"""

    MAX_TENTATIVAS = 3

    # --- 1. Interações e Etapas ---

    def registrar_interacao(self, lead, tipo, descricao="", usuario=None, automatico=False):
        """Registra a interação do candidato e muda a etapa quando for o caso"""
        from .models import LeadInteraction, CampaignLead

        interacao = LeadInteraction.objects.create(
            lead=lead,
            interaction_type=tipo,
            description=descricao,
            created_by=usuario,
            is_automatic=automatico,
        )

        # Mensagens enviadas pelo próprio sistema não contam como interação do candidato
        if tipo not in INTERACOES_DE_SAIDA or not automatico:
            agora = timezone.now()
            CampaignLead.objects.filter(pk=lead.pk).update(last_interaction_at=agora)
            lead.last_interaction_at = agora

        # Descadastro (LGPD): cancela os envios pendentes
        if tipo == 'OPT_OUT' and not lead.opt_out:
            CampaignLead.objects.filter(pk=lead.pk).update(opt_out=True)
            lead.opt_out = True
            self.cancelar_pendentes(lead, "Candidato pediu para não ser mais contatado.")

        destino = REGRAS_INTERACAO.get(tipo)
        if destino:
            motivo = f"Interação: {interacao.get_interaction_type_display()}"
            self.avancar_etapa(lead, destino, motivo=motivo, usuario=usuario,
                               automatico=usuario is None, reengajamento=tipo in INTERACOES_DE_REENGAJAMENTO)
        return interacao

    def avancar_etapa(self, lead, novo_status, motivo="", usuario=None, automatico=True, reengajamento=False):
        """Avança o candidato de etapa, sem voltar etapas e sem marcar como desistente quem já pagou"""
        atual = lead.status
        if novo_status == atual:
            return False

        ordem = lead.FUNNEL_ORDER

        if novo_status == 'desistiu':
            if atual == 'pago':
                return False
        elif atual == 'desistiu':
            if not reengajamento:
                return False
        elif ordem.get(novo_status, -1) <= ordem.get(atual, -1):
            return False

        self.mudar_etapa(lead, novo_status, motivo=motivo, usuario=usuario, automatico=automatico)
        return True

    @staticmethod
    def mudar_etapa(lead, novo_status, motivo="", usuario=None, automatico=True):
        """Salva a nova etapa (o histórico e as mensagens ficam por conta do signals.py)"""
        lead._funil_contexto = {'motivo': motivo, 'usuario': usuario, 'automatico': automatico}
        lead.status = novo_status
        lead.save(update_fields=['status'])

    # --- 2. Agendamento das Mensagens ---

    @staticmethod
    def instalar_mensagens_padrao(forcar=False):
        """Cria as mensagens padrão se nenhuma tiver sido cadastrada"""
        from .models import LeadMessageTemplate
        if LeadMessageTemplate.objects.exists() and not forcar:
            return 0
        criadas = 0
        for dados in MENSAGENS_PADRAO:
            _, criada = LeadMessageTemplate.objects.get_or_create(
                name=dados['name'], trigger_status=dados['trigger_status'], channel=dados['channel'],
                campaign=None, defaults=dados,
            )
            criadas += int(criada)
        return criadas

    @staticmethod
    def _templates_da_etapa(lead, status):
        from .models import LeadMessageTemplate
        return LeadMessageTemplate.objects.filter(
            is_active=True, trigger_status=status
        ).filter(Q(campaign__isnull=True) | Q(campaign=lead.campaign_id))

    @staticmethod
    def _campanha_encerrada(lead, hoje=None):
        campanha = lead.campaign
        if not campanha:
            return False
        hoje = hoje or timezone.localdate()
        return campanha.effective_end_date < hoje

    def pode_receber_contato(self, lead, hoje=None):
        """Verifica se o candidato pode receber mensagens (descadastro, desistência e prazo encerrado)"""
        if lead.opt_out or lead.status == 'desistiu':
            return False
        if lead.status in ETAPAS_DE_CAPTACAO and self._campanha_encerrada(lead, hoje):
            return False
        return True

    def agendar_mensagens(self, lead, somente_imediatas=True, agora=None):
        """Cria os envios pendentes da etapa atual do candidato (cada mensagem uma vez por etapa)"""
        from .models import LeadContactMessage

        agora = agora or timezone.now()
        if not self.pode_receber_contato(lead, hoje=timezone.localdate(agora)):
            return []

        entrada_na_etapa = lead.status_updated_at or lead.created_at or agora
        # A contagem de dias dos lembretes recomeça a cada interação da equipe ou do candidato
        referencia = max(filter(None, [entrada_na_etapa, lead.last_interaction_at]))

        criados = []
        for template in self._templates_da_etapa(lead, lead.status):
            if somente_imediatas and template.delay_days > 0:
                continue
            if template.delay_days > 0 and agora < referencia + datetime.timedelta(days=template.delay_days):
                continue

            ja_gerado = LeadContactMessage.objects.filter(
                lead=lead, template=template, created_at__gte=entrada_na_etapa
            ).exists()
            if ja_gerado:
                continue

            destinatario = lead.email if template.channel == 'EMAIL' else lead.phone
            variaveis = self.montar_variaveis(lead)
            mensagem = LeadContactMessage.objects.create(
                lead=lead,
                template=template,
                channel=template.channel,
                funnel_status=lead.status,
                recipient=destinatario or '',
                subject=self._formatar(template.subject, variaveis),
                body=self._formatar(template.body, variaveis),
                status='PENDING' if destinatario else 'SKIPPED',
                error_message='' if destinatario else 'Candidato sem contato cadastrado para este canal.',
            )
            criados.append(mensagem)
        return criados

    @staticmethod
    def _formatar(texto, variaveis):
        """Substitui as variáveis do texto, mantendo as desconhecidas como estão"""
        class _Seguro(dict):
            def __missing__(self, chave):
                return '{' + chave + '}'
        return (texto or '').format_map(_Seguro(variaveis))

    def montar_variaveis(self, lead):
        """Variáveis disponíveis nos textos das mensagens automáticas"""
        campanha = lead.campaign
        curso = lead.interested_course or (campanha.course if campanha else None)
        fim = campanha.effective_end_date.strftime('%d/%m/%Y') if campanha else 'o fim do período de inscrições'
        primeiro_nome = (lead.name or '').strip().split(' ')[0].title() if lead.name else ''
        return {
            'nome': lead.name,
            'primeiro_nome': primeiro_nome,
            'curso': curso.name if curso else 'Fatec Marília',
            'campanha': campanha.name if campanha else 'Vestibular Fatec',
            'fim_inscricoes': fim,
            'link_inscricao': self.url_absoluta('odin:lead_tracked_link', gerar_token_candidato(lead)),
            'link_descadastro': self.url_absoluta('odin:lead_opt_out', gerar_token_candidato(lead)),
        }

    @staticmethod
    def url_absoluta(nome_rota, token):
        base = obter_config().site_url
        return base + reverse(nome_rota, kwargs={'token': token})

    # --- 3. Envio das Mensagens ---

    def despachar(self, mensagem):
        """Envia uma mensagem pendente pelo canal dela e registra o resultado"""
        # 1. Recarrega do banco para não enviar duas vezes
        mensagem.refresh_from_db()
        if mensagem.status not in ('PENDING', 'FAILED') or mensagem.attempts >= self.MAX_TENTATIVAS:
            return mensagem

        lead = mensagem.lead
        lead.refresh_from_db()

        # 2. Verifica se a mensagem ainda pode ser enviada
        motivo_bloqueio = ''
        if not self.pode_receber_contato(lead):
            motivo_bloqueio = 'Candidato descadastrado ou fora do prazo de captação.'
        elif not etapas_compativeis(mensagem.funnel_status, lead.status):
            motivo_bloqueio = 'Candidato mudou de etapa antes do envio.'
        if motivo_bloqueio:
            mensagem.status = 'SKIPPED'
            mensagem.error_message = motivo_bloqueio
            mensagem.save(update_fields=['status', 'error_message'])
            return mensagem

        # 3. Envia pelo canal configurado no Admin
        config = obter_config()
        if mensagem.channel == 'EMAIL':
            if not config.email_ativo:
                # E-mails pausados no Admin: a mensagem fica pendente até serem reativados
                aviso = 'Envio de e-mails pausado nas Configurações do Funil.'
                if mensagem.error_message != aviso:
                    mensagem.error_message = aviso
                    mensagem.save(update_fields=['error_message'])
                return mensagem
            resultado = enviar_email(mensagem.recipient, mensagem.subject, mensagem.body, config=config)
        else:
            variaveis = self.montar_variaveis(lead)
            template = mensagem.template
            resultado = enviar_whatsapp(
                mensagem.recipient,
                mensagem.body,
                template_name=template.whatsapp_template_name if template else '',
                parametros_template=[variaveis['primeiro_nome'], variaveis['curso'], variaveis['link_inscricao']],
                config=config,
            )

        if resultado.pendente_manual:
            # Fica pendente na Fila de WhatsApp para a equipe enviar.
            # No modo automático, conta a tentativa para não chamar a API sem limite.
            campos = []
            if config.whatsapp_provider == 'meta_fila':
                mensagem.attempts += 1
                campos.append('attempts')
            if mensagem.error_message != resultado.detalhe:
                mensagem.error_message = resultado.detalhe
                campos.append('error_message')
            if campos:
                mensagem.save(update_fields=campos)
            return mensagem

        mensagem.attempts += 1
        mensagem.error_message = '' if resultado.sucesso else resultado.detalhe
        if resultado.sucesso:
            mensagem.status = 'SENT'
            mensagem.sent_at = timezone.now()
        else:
            mensagem.status = 'FAILED'
        mensagem.save(update_fields=['attempts', 'error_message', 'status', 'sent_at'])

        if resultado.sucesso:
            self.confirmar_envio(mensagem, automatico=True)
        return mensagem

    def confirmar_envio(self, mensagem, usuario=None, automatico=False):
        """Registra o envio no histórico do candidato"""
        tipo = 'CONTATO_EMAIL' if mensagem.channel == 'EMAIL' else 'CONTATO_WHATSAPP'
        nome = mensagem.template.name if mensagem.template else 'Mensagem avulsa'
        self.registrar_interacao(
            mensagem.lead, tipo,
            descricao=f"{nome} enviada para {mensagem.recipient}.",
            usuario=usuario, automatico=automatico,
        )

    def marcar_enviada_manualmente(self, mensagem, usuario):
        """Marca como enviada uma mensagem que a equipe mandou pela Fila de WhatsApp"""
        mensagem.status = 'SENT'
        mensagem.sent_at = timezone.now()
        mensagem.attempts += 1
        mensagem.error_message = f"Enviada manualmente por {usuario.get_full_name() or usuario.username}."
        mensagem.save(update_fields=['status', 'sent_at', 'attempts', 'error_message'])
        self.confirmar_envio(mensagem, usuario=usuario, automatico=False)

    def despachar_pendentes(self, lead=None):
        """Envia as mensagens pendentes e as que falharam e ainda têm tentativas"""
        from .models import LeadContactMessage

        fila = LeadContactMessage.objects.filter(
            Q(status='PENDING') | Q(status='FAILED', attempts__lt=self.MAX_TENTATIVAS)
        ).select_related('lead', 'lead__campaign', 'lead__interested_course', 'template')
        if lead is not None:
            fila = fila.filter(lead=lead)

        stats = {'enviadas': 0, 'falhas': 0, 'aguardando_equipe': 0}
        for mensagem in fila.order_by('created_at'):
            self.despachar(mensagem)
            if mensagem.status == 'SENT':
                stats['enviadas'] += 1
            elif mensagem.status == 'FAILED':
                stats['falhas'] += 1
            elif mensagem.status == 'PENDING':
                stats['aguardando_equipe'] += 1
        return stats

    def cancelar_pendentes(self, lead, motivo):
        from .models import LeadContactMessage
        return LeadContactMessage.objects.filter(lead=lead, status__in=['PENDING', 'FAILED']).update(
            status='SKIPPED', error_message=motivo
        )

    def ao_mudar_etapa(self, lead):
        """Chamado pelo signal sempre que o candidato muda de etapa"""
        if lead.status == 'desistiu':
            self.cancelar_pendentes(lead, 'Candidato saiu do funil (desistiu).')
        else:
            # Descarta mensagens pendentes de outra etapa (ex: lembrete de boleto para quem já pagou)
            from .models import LeadContactMessage
            obsoletas = [
                m.pk for m in LeadContactMessage.objects.filter(lead=lead, status__in=['PENDING', 'FAILED'])
                if not etapas_compativeis(m.funnel_status, lead.status)
            ]
            LeadContactMessage.objects.filter(pk__in=obsoletas).update(
                status='SKIPPED', error_message='Candidato mudou de etapa antes do envio.'
            )

        self.instalar_mensagens_padrao()
        criadas = self.agendar_mensagens(lead, somente_imediatas=True)

        # Envia na hora só as mensagens criadas agora (as antigas ficam para o Processar Funil)
        if criadas and obter_config().envio_imediato:
            ids = [m.pk for m in criadas]
            transaction.on_commit(lambda: self._despachar_seguro(ids))

    def _despachar_seguro(self, ids_mensagens):
        """Envia as mensagens sem deixar um erro de envio quebrar a tela"""
        from .models import LeadContactMessage
        for mensagem in LeadContactMessage.objects.filter(pk__in=ids_mensagens).order_by('created_at'):
            try:
                self.despachar(mensagem)
            except Exception:
                logger.exception("Falha ao despachar a mensagem %s do candidato %s", mensagem.pk, mensagem.lead_id)

    # --- 4. Rotina Periódica (Processar Funil) ---

    def sincronizar_leads_sem_historico(self):
        """Registra no funil os leads importados em lote (o bulk_create não dispara o signal)"""
        from .models import CampaignLead, LeadStatusHistory, LeadInteraction

        sincronizados = 0
        for lead in CampaignLead.objects.filter(status_history__isnull=True):
            LeadStatusHistory.objects.create(
                lead=lead, from_status='', to_status=lead.status,
                reason='Cadastro importado em lote', is_automatic=True,
            )
            if not LeadInteraction.objects.filter(lead=lead, interaction_type='CADASTRO').exists():
                LeadInteraction.objects.create(
                    lead=lead, interaction_type='CADASTRO', is_automatic=True,
                    description='Candidato importado em lote (planilha).',
                )
            CampaignLead.objects.filter(pk=lead.pk).update(status_updated_at=lead.created_at or timezone.now())
            lead.refresh_from_db()
            self.agendar_mensagens(lead, somente_imediatas=True)
            sincronizados += 1
        return sincronizados

    def encerrar_candidatos_fora_do_prazo(self, hoje=None):
        """Marca como desistente quem não pagou até o fim das inscrições (mais os dias de tolerância)"""
        from .models import CampaignLead

        hoje = hoje or timezone.localdate()
        tolerancia = obter_config().dias_tolerancia_encerramento
        encerrados = 0
        candidatos = CampaignLead.objects.filter(campaign__isnull=False).exclude(
            status__in=ETAPAS_FINAIS
        ).select_related('campaign')
        for lead in candidatos:
            limite = lead.campaign.effective_end_date + datetime.timedelta(days=tolerancia)
            if hoje > limite:
                self.mudar_etapa(
                    lead, 'desistiu',
                    motivo=f"Inscrições encerradas em {lead.campaign.effective_end_date.strftime('%d/%m/%Y')} sem confirmação de pagamento",
                    automatico=True,
                )
                encerrados += 1
        return encerrados

    def processar(self, agora=None, enviar=True):
        """Executa a rotina completa do funil e retorna um resumo"""
        from .models import CampaignLead

        agora = agora or timezone.now()
        resumo = {'mensagens_padrao_instaladas': self.instalar_mensagens_padrao()}
        resumo['leads_sincronizados'] = self.sincronizar_leads_sem_historico()
        resumo['leads_encerrados'] = self.encerrar_candidatos_fora_do_prazo(hoje=timezone.localdate(agora))

        agendadas = 0
        ativos = CampaignLead.objects.exclude(status='desistiu').filter(opt_out=False).select_related(
            'campaign', 'campaign__course', 'interested_course'
        )
        for lead in ativos:
            agendadas += len(self.agendar_mensagens(lead, somente_imediatas=False, agora=agora))
        resumo['mensagens_agendadas'] = agendadas

        if enviar:
            resumo.update(self.despachar_pendentes())
        return resumo


# ==========================================
# LINKS PÚBLICOS (INSCRIÇÃO E DESCADASTRO)
# ==========================================

def gerar_token_candidato(lead):
    return signing.dumps({'lead': lead.pk}, salt=SALT_LINK_CANDIDATO, compress=True)


def ler_token_candidato(token):
    """Retorna o id do candidato ou None se o token for inválido"""
    try:
        return signing.loads(token, salt=SALT_LINK_CANDIDATO).get('lead')
    except signing.BadSignature:
        return None
