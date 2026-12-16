from django.urls import path
from . import admin_panel, views

app_name = "commons"

urlpatterns = [
    # Controle de Acesso por Aplicativo
    path("acesso-negado/", views.acesso_negado_app, name="acesso_negado"),
    path("acesso-apps/", views.gerenciar_acesso_apps, name="gerenciar_acesso_apps"),
    path("acesso-apps/salvar/", views.salvar_app_config, name="salvar_app_config"),
    path("acesso-apps/<int:pk>/excluir/", views.excluir_app_config, name="excluir_app_config"),
    path("acesso-apps/grupos/criar/", views.criar_grupo_rapido, name="criar_grupo_rapido"),

    # Central Administrativa Unificada do Sistema (Substitui necessidade de usar /admin/)
    path("painel-admin/", admin_panel.admin_hub, name="admin_hub"),

    # Usuários, Grupos e Solicitações
    path("painel-admin/usuarios/", admin_panel.admin_usuarios, name="admin_usuarios"),
    path("painel-admin/usuarios/salvar/", admin_panel.admin_usuario_salvar, name="admin_usuario_salvar"),
    path("painel-admin/usuarios/<int:pk>/alternar-ativo/", admin_panel.admin_usuario_toggle_ativo, name="admin_usuario_toggle_ativo"),
    path("painel-admin/grupos/", admin_panel.admin_grupos, name="admin_grupos"),
    path("painel-admin/solicitacoes/", admin_panel.admin_solicitacoes, name="admin_solicitacoes"),

    # Mimir: Modelos LLM e Editais PD&I
    path("painel-admin/llm/", admin_panel.admin_modelos_llm, name="admin_modelos_llm"),
    path("painel-admin/llm/salvar/", admin_panel.admin_modelo_llm_salvar, name="admin_modelo_llm_salvar"),
    path("painel-admin/llm/<int:pk>/ativar/", admin_panel.admin_modelo_llm_ativar, name="admin_modelo_llm_ativar"),
    path("painel-admin/llm/<int:pk>/excluir/", admin_panel.admin_modelo_llm_excluir, name="admin_modelo_llm_excluir"),
    path("painel-admin/editais/", admin_panel.admin_editais, name="admin_editais"),
    path("painel-admin/editais/<int:pk>/", admin_panel.admin_edital_detalhe, name="admin_edital_detalhe"),

    # Eventos: Atividades, Presenças, Certificados e Layouts
    path("painel-admin/atividades/", admin_panel.admin_atividades, name="admin_atividades"),
    path("painel-admin/atividades/<int:pk>/editar/", admin_panel.admin_atividade_editar, name="admin_atividade_editar"),
    path("painel-admin/atividades/<int:pk>/relatorio-presencas/", admin_panel.admin_relatorio_presencas, name="admin_relatorio_presencas"),
    path("painel-admin/certificados/", admin_panel.admin_certificados, name="admin_certificados"),
    path("painel-admin/certificados/novo/", admin_panel.admin_certificado_form, name="admin_certificado_novo"),
    path("painel-admin/certificados/<int:pk>/editar/", admin_panel.admin_certificado_form, name="admin_certificado_editar"),
    path("painel-admin/layouts-certificado/", admin_panel.admin_layouts_certificado, name="admin_layouts_certificado"),
    path("painel-admin/layouts-certificado/novo/", admin_panel.admin_layout_certificado_form, name="admin_layout_certificado_novo"),
    path("painel-admin/layouts-certificado/<int:pk>/editar/", admin_panel.admin_layout_certificado_form, name="admin_layout_certificado_editar"),

    # Catálogo CRUD Genérico (Conferências, Palestrantes, Instituições, Artigos, Assuntos, Fontes, etc.)
    path("painel-admin/catalogo/<slug:slug>/", admin_panel.admin_catalogo_lista, name="admin_catalogo_lista"),
    path("painel-admin/catalogo/<slug:slug>/novo/", admin_panel.admin_catalogo_form, name="admin_catalogo_novo"),
    path("painel-admin/catalogo/<slug:slug>/<int:pk>/editar/", admin_panel.admin_catalogo_form, name="admin_catalogo_editar"),
]
