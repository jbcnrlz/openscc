import datetime
from unittest import mock

from django.contrib.auth.models import User, Group
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .canais_contato import normalizar_telefone_br, gerar_link_whatsapp
from .funil_vestibular import MotorFunilVestibular, gerar_token_candidato
from .models import (
    TechnologicalAxis, Modality, Course, VestibularCampaign, CampaignLead,
    LeadInteraction, LeadStatusHistory, LeadContactMessage, LeadMessageTemplate, FunnelSettings,
)
from .canais_contato import ResultadoEnvio
from .config_funil import obter_config


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    ODIN_WHATSAPP_PROVIDER='manual',
    ODIN_FUNIL_ENVIO_IMEDIATO=True,
    ODIN_SITE_URL='http://testserver',
)
class FunilVestibularTests(TestCase):
    """Testes da automação do funil de candidatos do vestibular"""

    def setUp(self):
        self.professor = User.objects.create_user('coord', 'coord@fatec.sp.gov.br', 'senha123')
        self.professor.groups.add(Group.objects.create(name='Professor'))

        eixo = TechnologicalAxis.objects.create(name='Informação e Comunicação')
        modalidade = Modality.objects.create(name='Presencial')
        self.curso = Course.objects.create(
            professor=self.professor, name='Desenvolvimento de Software Multiplataforma',
            reference_axis=eixo, modality=modalidade, min_semesters=6, max_semesters=10, total_vacancies=40,
        )
        hoje = timezone.localdate()
        self.campanha = VestibularCampaign.objects.create(
            course=self.curso, name='Vestibular 2027/1',
            start_date=hoje - datetime.timedelta(days=10), end_date=hoje + datetime.timedelta(days=30),
            vacancies=40, created_by=self.professor,
        )
        self.motor = MotorFunilVestibular()
        self.motor.instalar_mensagens_padrao()

    def _novo_lead(self, **kwargs):
        dados = dict(name='Maria Souza', phone='(14) 99876-5432', email='maria@email.com',
                     campaign=self.campanha, interested_course=self.curso)
        dados.update(kwargs)
        with self.captureOnCommitCallbacks(execute=True):
            lead = CampaignLead.objects.create(**dados)
        lead.refresh_from_db()
        return lead

    # --- 1. Cadastro ---

    def test_cadastro_registra_historico_e_envia_boas_vindas(self):
        lead = self._novo_lead()

        self.assertTrue(LeadInteraction.objects.filter(lead=lead, interaction_type='CADASTRO').exists())
        self.assertTrue(LeadStatusHistory.objects.filter(lead=lead, from_status='', to_status='novo').exists())

        # E-mail de boas-vindas enviado com link rastreável de inscrição
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Maria', mail.outbox[0].subject)
        self.assertIn('/odin/vestibular/c/', mail.outbox[0].body)

        # O envio automático conta como contato e o candidato passa para 'em_contato'
        self.assertEqual(lead.status, 'em_contato')
        self.assertTrue(lead.contacted)

        # WhatsApp de boas-vindas continua na fila manual (não foi descartado ao mudar de etapa)
        whats = LeadContactMessage.objects.get(lead=lead, channel='WHATSAPP')
        self.assertEqual(whats.status, 'PENDING')

    def test_lead_sem_email_fica_novo_ate_equipe_enviar_whatsapp(self):
        lead = self._novo_lead(email='')
        self.assertEqual(lead.status, 'novo')
        self.assertEqual(LeadContactMessage.objects.get(lead=lead, channel='EMAIL').status, 'SKIPPED')

        whats = LeadContactMessage.objects.get(lead=lead, channel='WHATSAPP')
        self.motor.marcar_enviada_manualmente(whats, self.professor)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'em_contato')

    # --- 2. Progressão por interações ---

    def test_interacoes_avancam_o_funil_sem_regredir(self):
        lead = self._novo_lead()
        with self.captureOnCommitCallbacks(execute=True):
            self.motor.registrar_interacao(lead, 'INSCRICAO_REALIZADA', usuario=self.professor)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'inscrito_nao_pago')

        # Uma ligação depois da inscrição não pode fazer o candidato voltar para "Em Contato"
        self.motor.registrar_interacao(lead, 'LIGACAO', usuario=self.professor)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'inscrito_nao_pago')

        with self.captureOnCommitCallbacks(execute=True):
            self.motor.registrar_interacao(lead, 'PAGAMENTO_CONFIRMADO', usuario=self.professor)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'pago')
        self.assertTrue(lead.converted_to_paid)
        self.assertTrue(any('confirmada' in m.subject for m in mail.outbox))

    def test_desistente_volta_ao_funil_se_clicar_no_link(self):
        lead = self._novo_lead()
        self.motor.registrar_interacao(lead, 'DESISTENCIA', usuario=self.professor)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'desistiu')

        resposta = self.client.get(reverse('odin:lead_tracked_link', kwargs={'token': gerar_token_candidato(lead)}))
        self.assertEqual(resposta.status_code, 302)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'em_contato')
        self.assertTrue(LeadInteraction.objects.filter(lead=lead, interaction_type='LINK_CLICADO').exists())

    def test_mudanca_manual_de_status_dispara_mensagem_da_etapa(self):
        lead = self._novo_lead()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            lead.status = 'inscrito_nao_pago'
            lead.save(update_fields=['status'])  # mesmo caminho da importação por planilha XLS
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('boleto', mail.outbox[0].subject.lower())
        # O WhatsApp de boas-vindas pendente perdeu o sentido e foi descartado
        self.assertFalse(LeadContactMessage.objects.filter(lead=lead, funnel_status='novo', status='PENDING').exists())

    # --- 3. Rotina periódica ---

    def test_follow_up_por_inatividade(self):
        lead = self._novo_lead()
        daqui_8_dias = timezone.now() + datetime.timedelta(days=8)
        resumo = self.motor.processar(agora=daqui_8_dias)
        self.assertGreaterEqual(resumo['mensagens_agendadas'], 2)  # WhatsApp (+3d) e E-mail (+7d)
        self.assertTrue(LeadContactMessage.objects.filter(
            lead=lead, template__trigger_status='em_contato', template__delay_days=7, status='SENT'
        ).exists())

        # Rodar de novo não duplica os lembretes
        resumo = self.motor.processar(agora=daqui_8_dias)
        self.assertEqual(resumo['mensagens_agendadas'], 0)

    def test_encerramento_apos_fim_das_inscricoes(self):
        lead = self._novo_lead()
        pago = self._novo_lead(name='João Pago', email='joao@email.com', status='pago')
        hoje = timezone.localdate()
        self.campanha.end_date = hoje - datetime.timedelta(days=10)
        self.campanha.save()

        self.motor.processar()
        lead.refresh_from_db()
        pago.refresh_from_db()
        self.assertEqual(lead.status, 'desistiu')
        self.assertEqual(pago.status, 'pago')

    def test_leads_importados_em_lote_entram_na_regua(self):
        CampaignLead.objects.bulk_create([CampaignLead(name='Ana Lote', phone='14 99999-0000',
                                                       email='ana@email.com', status='isencao')])
        self.assertEqual(self.motor.sincronizar_leads_sem_historico(), 1)
        lead = CampaignLead.objects.get(name='Ana Lote')
        self.assertTrue(LeadContactMessage.objects.filter(lead=lead, template__trigger_status='isencao').exists())

    # --- 4. LGPD ---

    def test_descadastro_bloqueia_novos_disparos(self):
        lead = self._novo_lead()
        url = reverse('odin:lead_opt_out', kwargs={'token': gerar_token_candidato(lead)})
        self.assertEqual(self.client.get(url).status_code, 200)
        lead.refresh_from_db()
        self.assertFalse(lead.opt_out)  # GET só mostra a confirmação

        self.client.post(url)
        lead.refresh_from_db()
        self.assertTrue(lead.opt_out)
        self.assertEqual(lead.status, 'em_contato')  # descadastro não tira o candidato do funil
        self.assertFalse(LeadContactMessage.objects.filter(lead=lead, status='PENDING').exists())
        self.assertEqual(self.motor.agendar_mensagens(lead, somente_imediatas=False,
                                                      agora=timezone.now() + datetime.timedelta(days=30)), [])

    def test_token_adulterado_nao_identifica_candidato(self):
        resposta = self.client.get(reverse('odin:lead_opt_out', kwargs={'token': 'token-falso'}))
        self.assertEqual(resposta.status_code, 404)

    # --- 5. Telas da equipe ---

    def test_telas_da_equipe(self):
        lead = self._novo_lead()
        self.client.force_login(self.professor)
        self.assertEqual(self.client.get(reverse('odin:lead_timeline', args=[lead.id])).status_code, 200)
        self.assertContains(self.client.get(reverse('odin:whatsapp_queue')), 'wa.me/5514998765432')

        resposta = self.client.post(reverse('odin:lead_interaction_create', args=[lead.id]),
                                    {'interaction_type': 'ISENCAO_SOLICITADA', 'description': 'Pediu redução'})
        self.assertEqual(resposta.status_code, 302)
        lead.refresh_from_db()
        self.assertEqual(lead.status, 'isencao')
        self.assertEqual(lead.status_history.first().changed_by, self.professor)

    # --- 6. Utilitários ---

    def test_normalizacao_de_telefone(self):
        self.assertEqual(normalizar_telefone_br('(14) 99876-5432'), '5514998765432')
        self.assertEqual(normalizar_telefone_br('014 3456-7890'), '551434567890')
        self.assertEqual(normalizar_telefone_br('+55 14 99876-5432'), '5514998765432')
        self.assertTrue(gerar_link_whatsapp('14998765432', 'Olá!').endswith('?text=Ol%C3%A1%21'))


    # --- 7. Configurações do Funil pelo Django Admin ---

    def test_configuracao_inicial_herda_o_settings(self):
        config = obter_config()
        self.assertEqual(config.whatsapp_provider, 'manual')
        self.assertEqual(config.site_url, 'http://testserver')
        self.assertFalse(config.usa_smtp_do_admin)
        self.assertIsNone(config.conexao_email())  # sem servidor no Admin = conexão padrão do Django

    def test_smtp_do_admin_monta_conexao_propria(self):
        cfg = FunnelSettings.load()
        cfg.email_host, cfg.email_host_user, cfg.email_host_password = 'smtp.gmail.com', 'vestibular@gmail.com', 'abcd'
        cfg.save()
        config = obter_config()
        conexao = config.conexao_email()
        self.assertEqual((conexao.host, conexao.port, conexao.use_tls), ('smtp.gmail.com', 587, True))
        self.assertEqual(config.remetente, 'vestibular@gmail.com')

    def test_emails_pausados_ficam_pendentes(self):
        cfg = FunnelSettings.load()
        cfg.email_enabled = False
        cfg.save()
        lead = self._novo_lead()
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(LeadContactMessage.objects.get(lead=lead, channel='EMAIL').status, 'PENDING')

        cfg.email_enabled = True
        cfg.save()
        self.motor.despachar_pendentes(lead)
        self.assertEqual(len(mail.outbox), 1)

    def test_modo_automatico_com_fila_de_reserva(self):
        cfg = FunnelSettings.load()
        cfg.whatsapp_provider = 'meta_fila'
        cfg.save()
        falha = ResultadoEnvio(False, "Token expirado")
        with mock.patch('odin.canais_contato._enviar_whatsapp_meta', return_value=falha) as api:
            lead = self._novo_lead()
            self.assertTrue(api.called)
        whats = LeadContactMessage.objects.get(lead=lead, channel='WHATSAPP')
        self.assertEqual(whats.status, 'PENDING')       # foi para a Fila de WhatsApp
        self.assertEqual(whats.attempts, 1)
        self.assertIn('Token expirado', whats.error_message)

        sucesso = ResultadoEnvio(True, "Aceito pela API")
        with mock.patch('odin.canais_contato._enviar_whatsapp_meta', return_value=sucesso):
            self.motor.despachar_pendentes(lead)
        whats.refresh_from_db()
        self.assertEqual(whats.status, 'SENT')

    def test_pagina_de_configuracoes_no_admin(self):
        admin_user = User.objects.create_superuser('admin', 'admin@fatec.sp.gov.br', 'senha123')
        self.client.force_login(admin_user)

        resposta = self.client.get(reverse('admin:odin_funnelsettings_changelist'))
        self.assertRedirects(resposta, reverse('admin:odin_funnelsettings_change', args=[1]))
        pagina = self.client.get(reverse('admin:odin_funnelsettings_change', args=[1]))
        self.assertContains(pagina, 'smtp.gmail.com')

        dados = {
            'email_enabled': 'on', 'email_host': '', 'email_port': 587, 'email_security': 'ssl',
            'email_host_user': '', 'email_host_password': '', 'default_from_email': 'Vestibular <v@fatec.br>',
            'whatsapp_provider': 'console', 'whatsapp_token': 'tok-123', 'whatsapp_phone_number_id': '999',
            'whatsapp_api_version': 'v21.0', 'whatsapp_template_lang': 'pt_BR',
            'site_url': 'https://openscc.exemplo.br', 'vestibular_inscricao_url': '',
            'immediate_dispatch': 'on', 'closing_tolerance_days': 3,
            'testar_email_para': 'eu@exemplo.com', 'testar_whatsapp_para': '',
        }
        resposta = self.client.post(reverse('admin:odin_funnelsettings_change', args=[1]), dados)
        self.assertEqual(resposta.status_code, 302)
        cfg = FunnelSettings.objects.get(pk=1)
        self.assertEqual((cfg.whatsapp_provider, cfg.whatsapp_token, cfg.closing_tolerance_days), ('console', 'tok-123', 3))
        self.assertEqual((cfg.email_use_tls, cfg.email_use_ssl), (False, True))  # nunca os dois ao mesmo tempo
        self.assertEqual(mail.outbox[-1].to, ['eu@exemplo.com'])  # e-mail de teste disparado ao salvar

        # Salvar de novo com o token em branco mantém o token atual
        dados.update({'whatsapp_token': '', 'testar_email_para': ''})
        self.client.post(reverse('admin:odin_funnelsettings_change', args=[1]), dados)
        self.assertEqual(FunnelSettings.objects.get(pk=1).whatsapp_token, 'tok-123')
