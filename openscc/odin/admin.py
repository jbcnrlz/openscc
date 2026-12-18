from django import forms
from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import reverse

from .models import (
    CampaignLead, LeadInteraction, LeadStatusHistory, LeadMessageTemplate, LeadContactMessage, FunnelSettings,
)


# --- Automação do Funil de Candidatos ---

@admin.register(LeadMessageTemplate)
class LeadMessageTemplateAdmin(admin.ModelAdmin):
    """Edição das mensagens automáticas do funil"""
    list_display = ('name', 'trigger_status', 'channel', 'delay_days', 'campaign', 'is_active')
    list_filter = ('trigger_status', 'channel', 'is_active', 'campaign')
    list_editable = ('is_active', 'delay_days')
    search_fields = ('name', 'subject', 'body')
    fieldsets = (
        ('Gatilho', {'fields': ('name', 'trigger_status', 'delay_days', 'channel', 'campaign', 'is_active')}),
        ('Conteúdo', {
            'fields': ('subject', 'body', 'whatsapp_template_name'),
            'description': 'Variáveis: {nome}, {primeiro_nome}, {curso}, {campanha}, {fim_inscricoes}, '
                           '{link_inscricao}, {link_descadastro}',
        }),
    )


@admin.register(LeadContactMessage)
class LeadContactMessageAdmin(admin.ModelAdmin):
    list_display = ('lead', 'channel', 'funnel_status', 'status', 'attempts', 'created_at', 'sent_at')
    list_filter = ('status', 'channel', 'funnel_status')
    search_fields = ('lead__name', 'recipient', 'subject')
    raw_id_fields = ('lead',)


class LeadInteractionInline(admin.TabularInline):
    model = LeadInteraction
    extra = 0
    fields = ('interaction_type', 'description', 'created_by', 'is_automatic', 'created_at')
    readonly_fields = ('created_at',)


class LeadStatusHistoryInline(admin.TabularInline):
    model = LeadStatusHistory
    extra = 0
    can_delete = False
    readonly_fields = ('from_status', 'to_status', 'reason', 'is_automatic', 'changed_by', 'changed_at')


@admin.register(CampaignLead)
class CampaignLeadAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'email', 'campaign', 'status', 'opt_out', 'last_interaction_at')
    list_filter = ('status', 'opt_out', 'campaign')
    search_fields = ('name', 'phone', 'email')
    inlines = [LeadInteractionInline, LeadStatusHistoryInline]


class FunnelSettingsForm(forms.ModelForm):
    """Formulário das Configurações do Funil"""

    # Senha e token não aparecem na tela; se ficarem em branco, o valor salvo é mantido
    email_host_password = forms.CharField(
        label="Senha", required=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'new-password'}),
        help_text="Deixe em branco para manter a senha atual. No Gmail, use uma senha de app "
                  "(criada em myaccount.google.com/apppasswords), e não a senha normal da conta.",
    )
    whatsapp_token = forms.CharField(
        label="Token da WhatsApp Cloud API", required=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'off'}),
        help_text="Deixe em branco para manter o token atual. Você encontra o token no painel de desenvolvedores da Meta "
                  "(developers.facebook.com), dentro do seu app, na parte de configuração da API do WhatsApp.",
    )
    # TLS e SSL em um único campo para não marcar os dois
    email_security = forms.ChoiceField(
        label="Segurança da conexão",
        choices=[
            ('tls', 'TLS'),
            ('ssl', 'SSL'),
            ('none', 'Nenhuma'),
        ],
        widget=forms.RadioSelect,
        initial='tls',
    )
    limpar_senha_email = forms.BooleanField(label="Apagar a senha de e-mail salva", required=False)
    limpar_token_whatsapp = forms.BooleanField(label="Apagar o token do WhatsApp salvo", required=False)

    # Envio de teste ao salvar
    testar_email_para = forms.EmailField(
        label="Enviar e-mail de teste para", required=False,
        help_text="Ao salvar, envia um e-mail de teste com as configurações acima.",
    )
    testar_whatsapp_para = forms.CharField(
        label="Enviar WhatsApp de teste para", required=False,
        help_text="Celular com DDD, por exemplo (14) 99999-8888. Só envia nos modos Automático com Fila de Reserva ou Simulação.",
    )

    class Meta:
        model = FunnelSettings
        exclude = ('email_use_tls', 'email_use_ssl')

    class Media:
        css = {'all': ('odin/css/configuracoes_funil.css',)}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            if self.instance.email_use_ssl:
                self.initial['email_security'] = 'ssl'
            elif self.instance.email_use_tls:
                self.initial['email_security'] = 'tls'
            else:
                self.initial['email_security'] = 'none'
            if self.instance.whatsapp_provider == 'meta':
                self.initial['whatsapp_provider'] = 'meta_fila'

    def save(self, commit=True):
        seguranca = self.cleaned_data.get('email_security')
        self.instance.email_use_tls = seguranca == 'tls'
        self.instance.email_use_ssl = seguranca == 'ssl'
        return super().save(commit)

    def clean_email_host_password(self):
        nova = self.cleaned_data.get('email_host_password')
        if self.cleaned_data.get('limpar_senha_email'):
            return ''
        return nova or (self.instance.email_host_password if self.instance.pk else '')

    def clean_whatsapp_token(self):
        novo = self.cleaned_data.get('whatsapp_token')
        if self.cleaned_data.get('limpar_token_whatsapp'):
            return ''
        return novo or (self.instance.whatsapp_token if self.instance.pk else '')


@admin.register(FunnelSettings)
class FunnelSettingsAdmin(admin.ModelAdmin):
    """Página de configurações do funil (E-mail, WhatsApp e links)"""
    form = FunnelSettingsForm

    fieldsets = (
        ('E-mail', {
            'description': 'Se for usar Gmail ou Microsoft 365, escolha a segurança TLS e a porta 587. '
                           'No Gmail, o servidor é smtp.gmail.com, o usuário é o seu endereço do Gmail e a senha é uma senha de app. '
                           'No Microsoft 365, o servidor é smtp.office365.com. '
                           'Sem servidor preenchido, os e-mails só aparecem no terminal do servidor.',
            'fields': ('email_enabled', 'email_host', 'email_port', 'email_security',
                       'email_host_user', 'email_host_password', 'limpar_senha_email', 'default_from_email'),
        }),
        ('WhatsApp', {
            'description': 'No modo Manual, a equipe envia as mensagens pela Fila de WhatsApp. '
                           'No modo Automático com Fila de Reserva, o sistema envia pela API oficial da Meta e, '
                           'se der erro, a mensagem vai para a Fila. No modo Simulação, as mensagens só aparecem no terminal.',
            'fields': ('whatsapp_provider', 'whatsapp_token', 'limpar_token_whatsapp', 'whatsapp_phone_number_id',
                       'whatsapp_api_version', 'whatsapp_template_lang'),
        }),
        ('Funil e Links', {
            'fields': ('site_url', 'vestibular_inscricao_url', 'immediate_dispatch', 'closing_tolerance_days'),
        }),
        ('Testar Configurações', {
            'description': 'Preencha e clique em Salvar para enviar uma mensagem de teste.',
            'fields': ('testar_email_para', 'testar_whatsapp_para'),
        }),
    )

    # --- Registro único: abre direto a página de edição ---
    def has_add_permission(self, request):
        return not FunnelSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        from .config_funil import obter_config
        obter_config()  # Cria o registro na primeira visita
        return redirect(reverse('admin:odin_funnelsettings_change', args=[1]))

    def change_view(self, request, object_id, form_url='', extra_context=None):
        # Mostra só o botão Salvar
        extra_context = extra_context or {}
        extra_context['show_save_and_continue'] = False
        return super().change_view(request, object_id, form_url, extra_context)

    def response_change(self, request, obj):
        # Continua na mesma página depois de salvar
        super().response_change(request, obj)
        return redirect(reverse('admin:odin_funnelsettings_change', args=[obj.pk]))

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        self._executar_testes(request, form)

    def _executar_testes(self, request, form):
        from .canais_contato import enviar_email, enviar_whatsapp
        from .config_funil import ConfigFunil

        config = ConfigFunil(FunnelSettings.objects.get(pk=1))

        email = form.cleaned_data.get('testar_email_para')
        if email:
            resultado = enviar_email(
                email,
                "Teste do Funil do Vestibular - OpenSCC",
                "Se você recebeu este e-mail, as configurações de envio do Odin estão funcionando.",
                config=config,
            )
            if resultado.sucesso and not config.usa_smtp_do_admin:
                messages.warning(request, f"E-mail de teste gerado, mas sem servidor SMTP configurado ele só aparece no terminal do servidor.")
            elif resultado.sucesso:
                messages.success(request, f"E-mail de teste enviado para {email}. Confira a caixa de entrada (e o spam).")
            else:
                messages.error(request, f"Falha no e-mail de teste: {resultado.detalhe}")

        telefone = form.cleaned_data.get('testar_whatsapp_para')
        if telefone:
            resultado = enviar_whatsapp(
                telefone,
                "Teste do Funil do Vestibular (OpenSCC): se você recebeu esta mensagem, o WhatsApp automático está funcionando.",
                config=config,
            )
            if resultado.sucesso:
                messages.success(request, f"WhatsApp de teste: {resultado.detalhe}")
            elif resultado.pendente_manual and config.whatsapp_provider == 'manual':
                messages.info(request, "No modo Manual o sistema não envia sozinho. Troque o modo para testar o envio automático.")
            else:
                messages.error(request, f"Falha no WhatsApp de teste: {resultado.detalhe}")
