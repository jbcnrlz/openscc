from django.db import migrations


def seed_default_apps(apps, schema_editor):
    AppAccessConfig = apps.get_model("commons", "AppAccessConfig")
    Group = apps.get_model("auth", "Group")

    def get_groups(names):
        result = []
        for name in names:
            grp = Group.objects.filter(name__iexact=name).first()
            if grp is None:
                grp, _ = Group.objects.get_or_create(name=name)
            result.append(grp)
        return result

    defaults_data = [
        {
            "app_name": "mimir",
            "display_name": "Mimir",
            "description": "Sistema de Gestão do Conhecimento, Provas, PBL e PD&I.",
            "url_prefix": "/mimir/",
            "home_url_name": "mimir:home",
            "icon_class": "fas fa-brain",
            "ativo": True,
            "acesso_publico": False,
            "permitir_qualquer_autenticado": False,
            "mostrar_no_menu": True,
            "ordem_menu": 10,
            "rotas_publicas": "\n".join([
                "mimir:acessoNegado",
                "mimir:scannerMobileProvaFoto",
                "mimir:processarFotoScannerMobileAjax",
                "mimir:baixarConfigSEB",
            ]),
            "groups": ["Professor", "Aluno", "Tutor"],
        },
        {
            "app_name": "odin",
            "display_name": "Odin",
            "description": "Gestão Acadêmica, PPCs, Vestibular e Iniciação Científica.",
            "url_prefix": "/odin/",
            "home_url_name": "odin:dashboard",
            "icon_class": "fas fa-compass",
            "ativo": True,
            "acesso_publico": False,
            "permitir_qualquer_autenticado": False,
            "mostrar_no_menu": True,
            "ordem_menu": 20,
            "rotas_publicas": "\n".join([
                "odin:api_lead_create",
                "odin:campaign_landing",
                "odin:campaign_qrcode",
                "odin:campaign_public_progress",
                "odin:vestibular_public_executive",
            ]),
            "groups": ["Professor", "Coordenador", "Aluno", "CEPE"],
        },
        {
            "app_name": "submission",
            "display_name": "Eventos (OpenSCC)",
            "description": "Portal de eventos, conferências, submissões e certificados.",
            "url_prefix": "",
            "home_url_name": "submission:confList",
            "icon_class": "fas fa-calendar-alt",
            "ativo": True,
            "acesso_publico": True,
            "permitir_qualquer_autenticado": False,
            "mostrar_no_menu": False,
            "ordem_menu": 5,
            "rotas_publicas": "",
            "groups": [],
        },
    ]

    for item in defaults_data:
        group_names = item.pop("groups")
        app_name = item.pop("app_name")
        cfg, created = AppAccessConfig.objects.get_or_create(
            app_name=app_name,
            defaults=item,
        )
        if created and group_names:
            cfg.grupos_autorizados.set(get_groups(group_names))


def unseed_default_apps(apps, schema_editor):
    AppAccessConfig = apps.get_model("commons", "AppAccessConfig")
    AppAccessConfig.objects.filter(app_name__in=["mimir", "odin", "submission"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("commons", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(seed_default_apps, unseed_default_apps),
    ]
