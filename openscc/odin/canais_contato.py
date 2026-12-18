import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from django.core.mail import send_mail

from .config_funil import obter_config

logger = logging.getLogger(__name__)


class ResultadoEnvio:
    """Resultado do envio por qualquer canal (E-mail ou WhatsApp)"""

    def __init__(self, sucesso: bool, detalhe: str = "", pendente_manual: bool = False):
        self.sucesso = sucesso
        self.detalhe = detalhe
        # True quando a equipe precisa enviar a mensagem manualmente
        self.pendente_manual = pendente_manual


def normalizar_telefone_br(telefone: str) -> str:
    """Converte o celular para o formato do WhatsApp (ex: '(14) 99999-8888' vira '5514999998888')"""
    digitos = re.sub(r"\D", "", telefone or "")
    if not digitos:
        return ""
    # Remove o zero do DDD (ex: 014)
    if digitos.startswith("0"):
        digitos = digitos.lstrip("0")
    # Adiciona o código do Brasil quando o número tem só DDD e telefone
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    return digitos


def gerar_link_whatsapp(telefone: str, texto: str = "") -> str:
    """Gera o link do WhatsApp (wa.me) com a mensagem já preenchida"""
    numero = normalizar_telefone_br(telefone)
    if not numero:
        return ""
    if texto:
        return f"https://wa.me/{numero}?text={urllib.parse.quote(texto)}"
    return f"https://wa.me/{numero}"


# ==========================================
# 1. E-MAIL
# ==========================================

def enviar_email(destinatario: str, assunto: str, corpo: str, config=None) -> ResultadoEnvio:
    """Envia o e-mail pelo servidor configurado no Admin (ou pelo settings.py, se não houver)"""
    if not destinatario:
        return ResultadoEnvio(False, "Candidato sem e-mail cadastrado.")
    config = config or obter_config()
    try:
        enviados = send_mail(
            subject=assunto,
            message=corpo,
            from_email=config.remetente,
            recipient_list=[destinatario],
            fail_silently=False,
            connection=config.conexao_email(),
        )
        if enviados:
            return ResultadoEnvio(True, "E-mail entregue ao servidor SMTP.")
        return ResultadoEnvio(False, "O servidor de e-mail não aceitou a mensagem.")
    except Exception as e:
        logger.exception("Falha ao enviar e-mail para %s", destinatario)
        return ResultadoEnvio(False, f"Erro SMTP: {e}")


# ==========================================
# 2. WHATSAPP
# ==========================================

def enviar_whatsapp(telefone: str, corpo: str, template_name: str = "", parametros_template=None, config=None) -> ResultadoEnvio:
    """Envia o WhatsApp conforme o modo escolhido no Admin (manual, automático ou simulação)"""
    numero = normalizar_telefone_br(telefone)
    if not numero:
        return ResultadoEnvio(False, "Candidato sem celular válido cadastrado.")

    config = config or obter_config()
    provedor = config.whatsapp_provider

    if provedor == 'meta_fila':
        resultado = _enviar_whatsapp_meta(numero, corpo, template_name, parametros_template or [], config)
        if not resultado.sucesso:
            # Se a API falhar, a mensagem vai para a Fila de WhatsApp
            return ResultadoEnvio(
                False,
                f"Envio automático falhou, aguardando envio manual na Fila de WhatsApp. Motivo: {resultado.detalhe}",
                pendente_manual=True,
            )
        return resultado

    if provedor == 'console':
        print(f"\n[Odin WhatsApp - SIMULAÇÃO] Para: +{numero}\n{corpo}\n")
        return ResultadoEnvio(True, "Envio simulado no console (modo Simulação).")

    # Modo manual: a mensagem fica na Fila de WhatsApp para a equipe enviar
    return ResultadoEnvio(False, "Aguardando envio manual pela equipe (Fila de WhatsApp).", pendente_manual=True)


def _enviar_whatsapp_meta(numero: str, corpo: str, template_name: str, parametros: list, config) -> ResultadoEnvio:
    """Envia pela WhatsApp Cloud API da Meta (fora da janela de 24h, só com template aprovado)"""
    token = config.whatsapp_token
    phone_number_id = config.whatsapp_phone_number_id
    versao_api = config.whatsapp_api_version

    if not token or not phone_number_id:
        return ResultadoEnvio(False, "Token / ID do número da WhatsApp Cloud API não configurados (Admin > Configurações do Funil).")

    # 1. Monta a mensagem (template aprovado ou texto livre)
    if template_name:
        payload = {
            "messaging_product": "whatsapp",
            "to": numero,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": config.whatsapp_template_lang},
                "components": [{
                    "type": "body",
                    "parameters": [{"type": "text", "text": str(p)} for p in parametros],
                }] if parametros else [],
            },
        }
    else:
        payload = {
            "messaging_product": "whatsapp",
            "to": numero,
            "type": "text",
            "text": {"preview_url": True, "body": corpo},
        }

    # 2. Envia a requisição (com urllib, para não adicionar dependências ao projeto)
    url = f"https://graph.facebook.com/{versao_api}/{phone_number_id}/messages"
    requisicao = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(requisicao, timeout=15) as resposta:
            dados = json.loads(resposta.read().decode("utf-8") or "{}")
            msg_id = (dados.get("messages") or [{}])[0].get("id", "")
            return ResultadoEnvio(True, f"Aceito pela API do WhatsApp (id: {msg_id}).")
    except urllib.error.HTTPError as e:
        detalhe = e.read().decode("utf-8", errors="ignore")[:500]
        logger.error("WhatsApp Cloud API recusou o envio para %s: %s", numero, detalhe)
        return ResultadoEnvio(False, f"API do WhatsApp recusou (HTTP {e.code}): {detalhe}")
    except Exception as e:
        logger.exception("Falha de conexão com a WhatsApp Cloud API")
        return ResultadoEnvio(False, f"Erro de conexão com a API do WhatsApp: {e}")
