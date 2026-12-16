import hashlib
import plistlib
import re
from urllib.parse import urlsplit, urlunsplit

from django.core.signing import BadSignature, Signer
from django.urls import reverse

SEB_SIGNER_SALT = "mimir-safe-exam-browser-config-v1"
SEB_UA_REGEX = re.compile(r"(?:\bSEB\b|SafeExamBrowser|SEB/)", re.IGNORECASE)


def is_seb_user_agent(request):
    """Verifica se o User-Agent da requisição pertence ao Safe Exam Browser."""
    ua = (request.META.get("HTTP_USER_AGENT") or "").strip()
    if not ua:
        return False
    return bool(SEB_UA_REGEX.search(ua))


def get_seb_header_hashes(request):
    """Extrai os cabeçalhos criptográficos enviados pelo Safe Exam Browser."""
    request_hash = (
        request.META.get("HTTP_X_SAFEEXAMBROWSER_REQUESTHASH")
        or request.headers.get("X-SafeExamBrowser-RequestHash")
        or ""
    ).strip().lower()
    config_key_hash = (
        request.META.get("HTTP_X_SAFEEXAMBROWSER_CONFIGKEYHASH")
        or request.headers.get("X-SafeExamBrowser-ConfigKeyHash")
        or ""
    ).strip().lower()
    return request_hash, config_key_hash


def is_seb_request_basic(request):
    """Identifica se a requisição foi originada por um cliente Safe Exam Browser."""
    if is_seb_user_agent(request):
        return True
    req_hash, cfg_hash = get_seb_header_hashes(request)
    return bool(req_hash or cfg_hash)


def _candidate_request_urls(request):
    """
    Gera variações da URL absoluta (http/https e com/sem porta padrão) para validação
    do hash SEB mesmo atrás de proxies reversos (Nginx/Apache/PythonAnywhere).
    """
    full_url = request.build_absolute_uri()
    candidates = {full_url}

    parts = urlsplit(full_url)
    alt_scheme = "https" if parts.scheme == "http" else "http"
    candidates.add(urlunsplit((alt_scheme, parts.netloc, parts.path, parts.query, "")))

    if parts.fragment:
        candidates.add(urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, "")))

    return candidates


def parse_seb_keys(raw_keys):
    """Extrai lista limpa de Browser Exam Keys / Config Keys (uma por linha)."""
    if not raw_keys:
        return []
    return [line.strip() for line in str(raw_keys).splitlines() if line.strip()]


def validate_seb_request(request, prova):
    """
    Valida no servidor se a requisição atual tem permissão para abrir/responder
    digitalmente a prova especificada.

    Retorna tupla (autorizado: bool, mensagem_erro: str).
    """
    if not prova or not getattr(prova, "requer_seb", False):
        return True, ""

    if not is_seb_request_basic(request):
        return (
            False,
            "Esta prova está configurada para ser realizada exclusivamente pelo Safe Exam Browser (SEB) "
            "e não pode ser aberta em navegadores tradicionais (Chrome, Edge, Firefox, Safari, etc.).",
        )

    configured_keys = parse_seb_keys(getattr(prova, "seb_config_keys", ""))
    if not configured_keys:
        return True, ""

    req_hash, cfg_hash = get_seb_header_hashes(request)
    if not req_hash and not cfg_hash:
        return (
            False,
            "Esta prova exige validação criptográfica do Safe Exam Browser (Config Key / Browser Exam Key), "
            "mas o navegador não enviou os cabeçalhos de verificação do SEB. Utilize o arquivo .seb oficial da prova.",
        )

    candidate_urls = _candidate_request_urls(request)
    for key in configured_keys:
        for url in candidate_urls:
            expected = hashlib.sha256(f"{url}{key}".encode("utf-8")).hexdigest().lower()
            if (cfg_hash and cfg_hash == expected) or (req_hash and req_hash == expected):
                return True, ""

    return (
        False,
        "A chave de configuração do seu Safe Exam Browser (Config Key / Browser Exam Key) não corresponde "
        "à configuração autorizada pelo professor para esta prova.",
    )


def gerar_token_seb(prova_id, prova_aluno_id=None):
    """Gera token assinado para download/abertura do arquivo .seb sem depender de cookies de sessão."""
    signer = Signer(salt=SEB_SIGNER_SALT)
    payload = f"{int(prova_id)}:{int(prova_aluno_id) if prova_aluno_id else 0}"
    return signer.sign(payload)


def ler_token_seb(token):
    """Valida token assinado e retorna (prova_id, prova_aluno_id_ou_None) ou (None, None)."""
    signer = Signer(salt=SEB_SIGNER_SALT)
    try:
        raw = signer.unsign(token)
        parts = raw.split(":")
        if len(parts) != 2:
            return None, None
        prova_id = int(parts[0])
        pa_id = int(parts[1]) or None
        return prova_id, pa_id
    except (BadSignature, ValueError, TypeError):
        return None, None


def construir_urls_seb(request, prova, prova_aluno=None):
    """
    Constrói URLs para download direto do arquivo .seb e abertura via protocolo seb:// ou sebs://.
    """
    token = gerar_token_seb(prova.id, prova_aluno.id if prova_aluno else None)
    path = reverse("mimir:baixarConfigSEB", kwargs={"token": token})
    absolute_url = request.build_absolute_uri(path)

    if absolute_url.startswith("https://"):
        seb_launch_url = "sebs://" + absolute_url[len("https://"):]
    elif absolute_url.startswith("http://"):
        seb_launch_url = "seb://" + absolute_url[len("http://"):]
    else:
        seb_launch_url = "sebs://" + absolute_url.lstrip("/")

    return {
        "download_url": f"{path}?download=1",
        "seb_config_url": absolute_url,
        "seb_launch_url": seb_launch_url,
    }


def gerar_arquivo_seb_xml(start_url, prova):
    """
    Gera o conteúdo binário (XML Plist oficial) de um arquivo .seb pronto para abrir
    a prova diretamente no Safe Exam Browser (Windows, macOS e iOS).
    """
    config_dict = {
        "originatorVersion": "SEB_OpenSCC_Mimir_1.0",
        "startURL": start_url,
        "sendBrowserExamKey": True,
        "browserExamKey": "",
        "examSessionClearCookiesOnStart": False,
        "examSessionClearCookiesOnEnd": True,
        "allowQuit": True,
        "ignoreExitKeys": False,
        "hashedQuitPassword": "",
        "allowSwitchToApplications": False,
        "allowFlashFullscreen": False,
        "allowPdfPlugIn": True,
        "allowScreenSharing": False,
        "enablePrintScreen": False,
        "allowSpellCheck": False,
        "allowDictionaryLookup": False,
        "allowBrowsingBackForward": False,
        "newBrowserWindowByLinkPolicy": 2,
        "newBrowserWindowByScriptPolicy": 2,
        "allowReloading": True,
        "showReloadButton": True,
        "showTaskBar": True,
        "showTime": True,
        "showInputLanguage": True,
        "browserViewMode": 1,
        "mainBrowserWindowWidth": "100%",
        "mainBrowserWindowHeight": "100%",
        "mainBrowserWindowPositioning": 1,
        "enableUrlFilter": False,
        "enableUrlContentFilter": False,
        "browserUserAgentWinDesktopMode": 0,
        "browserUserAgentMac": 0,
        "sebMode": 0,
    }
    return plistlib.dumps(config_dict, fmt=plistlib.FMT_XML, sort_keys=True)
