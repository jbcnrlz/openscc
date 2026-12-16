import logging

from django.conf import settings
from django.db.utils import OperationalError, ProgrammingError

logger = logging.getLogger(__name__)


class ConfigFunil:
    """Configurações do funil: usa o que estiver no Admin e, nos campos em branco, o settings.py"""

    def __init__(self, registro=None):
        self.registro = registro

    def _texto(self, campo, setting, padrao=''):
        valor = getattr(self.registro, campo, '') if self.registro else ''
        return valor or getattr(settings, setting, padrao)

    def _flag(self, campo, setting, padrao):
        if self.registro is not None:
            return getattr(self.registro, campo)
        return getattr(settings, setting, padrao)

    # --- E-mail ---
    @property
    def email_ativo(self):
        return self.registro.email_enabled if self.registro else True

    @property
    def usa_smtp_do_admin(self):
        """Verifica se o servidor de e-mail foi preenchido no Admin"""
        return bool(self.registro and self.registro.email_host)

    def conexao_email(self):
        """Monta a conexão SMTP com os dados do Admin (ou None para usar a padrão do Django)"""
        if not self.usa_smtp_do_admin:
            return None
        from django.core.mail import get_connection
        r = self.registro
        return get_connection(
            backend='django.core.mail.backends.smtp.EmailBackend',
            host=r.email_host,
            port=r.email_port,
            username=r.email_host_user or None,
            password=r.email_host_password or None,
            use_tls=r.email_use_tls and not r.email_use_ssl,
            use_ssl=r.email_use_ssl,
            timeout=20,
        )

    @property
    def remetente(self):
        if self.registro and self.registro.default_from_email:
            return self.registro.default_from_email
        if self.usa_smtp_do_admin and self.registro.email_host_user:
            return self.registro.email_host_user
        return getattr(settings, 'DEFAULT_FROM_EMAIL', None)

    # --- WhatsApp ---
    @property
    def whatsapp_provider(self):
        provedor = self._texto('whatsapp_provider', 'ODIN_WHATSAPP_PROVIDER', 'manual').lower()
        return 'meta_fila' if provedor == 'meta' else provedor

    @property
    def whatsapp_token(self):
        return self._texto('whatsapp_token', 'ODIN_WHATSAPP_TOKEN')

    @property
    def whatsapp_phone_number_id(self):
        return self._texto('whatsapp_phone_number_id', 'ODIN_WHATSAPP_PHONE_NUMBER_ID')

    @property
    def whatsapp_api_version(self):
        return self._texto('whatsapp_api_version', 'ODIN_WHATSAPP_API_VERSION', 'v21.0')

    @property
    def whatsapp_template_lang(self):
        return self._texto('whatsapp_template_lang', 'ODIN_WHATSAPP_TEMPLATE_LANG', 'pt_BR')

    # --- Funil ---
    @property
    def site_url(self):
        return self._texto('site_url', 'ODIN_SITE_URL', 'http://localhost:8000').rstrip('/')

    @property
    def vestibular_inscricao_url(self):
        return self._texto('vestibular_inscricao_url', 'ODIN_VESTIBULAR_INSCRICAO_URL', 'https://www.vestibularfatec.com.br/')

    @property
    def envio_imediato(self):
        return self._flag('immediate_dispatch', 'ODIN_FUNIL_ENVIO_IMEDIATO', True)

    @property
    def dias_tolerancia_encerramento(self):
        return int(self._flag('closing_tolerance_days', 'ODIN_FUNIL_DIAS_TOLERANCIA_ENCERRAMENTO', 5))


def obter_config():
    """Carrega as configurações do Admin (na primeira vez, cria o registro com os valores do settings.py)"""
    from .models import FunnelSettings
    try:
        registro, _ = FunnelSettings.objects.get_or_create(pk=1, defaults={
            'whatsapp_provider': getattr(settings, 'ODIN_WHATSAPP_PROVIDER', 'manual'),
            'whatsapp_token': getattr(settings, 'ODIN_WHATSAPP_TOKEN', ''),
            'whatsapp_phone_number_id': getattr(settings, 'ODIN_WHATSAPP_PHONE_NUMBER_ID', ''),
            'immediate_dispatch': getattr(settings, 'ODIN_FUNIL_ENVIO_IMEDIATO', True),
            'closing_tolerance_days': getattr(settings, 'ODIN_FUNIL_DIAS_TOLERANCIA_ENCERRAMENTO', 5),
        })
        return ConfigFunil(registro)
    except (OperationalError, ProgrammingError):
        logger.warning("Tabela de Configurações do Funil ainda não existe (rode o migrate). Usando o settings.py.")
        return ConfigFunil(None)
