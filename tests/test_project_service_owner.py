"""Project lifecycle behavior has one application-service owner."""


def test_project_lifecycle_implementation_has_one_service_owner():
    from backend import project_service
    from backend.http.routers import projects

    for route_name, service_name in (
        ("_list_projects", "list_projects"),
        ("_create_project", "create_project"),
        ("_delete_project", "delete_project"),
        ("_claim_project", "claim_project"),
    ):
        assert getattr(projects, route_name) is getattr(project_service, service_name)


def test_project_context_cache_isolated_by_vault_and_discards_one_project(tmp_path):
    from backend.project_context import ProjectContextRegistry

    registry = ProjectContextRegistry(default_project_id="default")
    alpha_vault = tmp_path / "alpha-vault"
    beta_vault = tmp_path / "beta-vault"
    alpha = registry.get(alpha_vault, "shared-id")
    sibling = registry.get(alpha_vault, "sibling")
    other_vault = registry.get(beta_vault, "shared-id")

    assert registry.get(alpha_vault, "shared-id") is alpha
    assert other_vault is not alpha
    assert alpha.story_store.db_path != other_vault.story_store.db_path

    registry.discard(alpha_vault, "shared-id")

    assert registry.get(alpha_vault, "sibling") is sibling
    assert registry.get(beta_vault, "shared-id") is other_vault
    assert registry.get(alpha_vault, "shared-id") is not alpha
