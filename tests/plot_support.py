"""Exercise the real chapter confirmation boundary in prose-only regression tests."""

from backend.agent_plot_flow import dispatch_plot, plot_store
from test_story_plot import blueprint, graph_content


async def reviewed_chapter(service, project_id, session_id, chapter_id, *, mode="continue", content=None):
    plots = plot_store(service, project_id)
    store = service.store_provider(project_id)
    if not store.blueprint_service().current("chapter:" + chapter_id)["adopted_revision_id"]:
        blueprint(store, chapter_id)
    graph = plots.create(
        chapter_id=chapter_id,
        operation_id="plot-" + chapter_id,
        session_id=session_id,
        content=content or graph_content(),
    )
    confirmed = plots.confirm(
        graph["id"],
        expected_revision=graph["revision"],
        operation_id="confirm-" + chapter_id,
        session_id=session_id,
        route_id=graph["selected_route_id"],
        mode=mode,
    )
    return await dispatch_plot(service, project_id, confirmed)
