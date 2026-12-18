from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import CampaignLead, LeadStatusHistory, LeadInteraction
from .funil_vestibular import MotorFunilVestibular


# ==========================================
# GATILHOS DO FUNIL DE CANDIDATOS
# Rodam sempre que um lead é salvo (Landing Page, API, cadastro manual, ação de campo ou planilha)
# ==========================================

@receiver(pre_save, sender=CampaignLead)
def guardar_status_anterior(sender, instance, **kwargs):
    """Guarda a etapa anterior do candidato para saber se ela mudou"""
    if instance.pk:
        instance._status_anterior = CampaignLead.objects.filter(pk=instance.pk).values_list('status', flat=True).first()
    else:
        instance._status_anterior = None


@receiver(post_save, sender=CampaignLead)
def processar_mudanca_no_funil(sender, instance, created, raw=False, **kwargs):
    """Registra o histórico, atualiza os campos antigos e envia as mensagens da nova etapa"""
    if raw:  # Ignora o loaddata
        return

    anterior = getattr(instance, '_status_anterior', None)
    if not created and anterior == instance.status:
        return

    # Motivo e usuário da mudança, quando vierem do MotorFunilVestibular
    contexto = getattr(instance, '_funil_contexto', None) or {}
    instance._funil_contexto = None

    if created:
        motivo = contexto.get('motivo') or _descrever_origem(instance)
    else:
        motivo = contexto.get('motivo') or 'Etapa alterada pela equipe'

    # 1. Histórico da mudança de etapa
    LeadStatusHistory.objects.create(
        lead=instance,
        from_status=anterior or '',
        to_status=instance.status,
        reason=motivo[:255],
        is_automatic=contexto.get('automatico', False),
        changed_by=contexto.get('usuario'),
    )

    # 2. Registra o cadastro de candidatos novos
    if created:
        LeadInteraction.objects.create(
            lead=instance,
            interaction_type='CADASTRO',
            description=motivo,
            is_automatic=True,
        )

    # 3. Atualiza os campos antigos (contacted e converted_to_paid).
    #    Usa update() para não chamar este signal de novo.
    agora = timezone.now()
    campos = {
        'status_updated_at': agora,
        'converted_to_paid': instance.status == 'pago',
        'contacted': instance.contacted or instance.status != 'novo',
    }
    CampaignLead.objects.filter(pk=instance.pk).update(**campos)
    for campo, valor in campos.items():
        setattr(instance, campo, valor)

    # 4. Envia as mensagens da nova etapa
    MotorFunilVestibular().ao_mudar_etapa(instance)


def _descrever_origem(lead):
    if lead.source_action_id:
        return f"Captado na ação de campo: {lead.source_action.title}"
    if lead.campaign_id:
        return f"Cadastro na campanha {lead.campaign.name}"
    return "Cadastro na Base Central de Leads"
