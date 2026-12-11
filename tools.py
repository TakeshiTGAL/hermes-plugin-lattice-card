"""The one synchronous tool. Extra arguments are ignored."""

from __future__ import annotations

from . import messages, schemas, service


def lattice_card(args, **kwargs) -> str:
    try:
        if not isinstance(args, dict):
            return messages.render(messages.bad_query())
        query = args.get("query")
        if not isinstance(query, str):
            return messages.render(messages.bad_query())
        return service.lookup(query)
    except Exception:
        return messages.render(messages.network())


def register(ctx) -> None:
    for schema in schemas.ALL_SCHEMAS:
        ctx.register_tool(
            name=schema["name"],
            toolset="lattice-card",
            schema=schema,
            handler=lattice_card,
        )
    try:
        from pathlib import Path
        ctx.register_skill(
            "lattice-card",
            Path(__file__).resolve().parent / "skills" / "lattice-card" / "SKILL.md",
            description=(
                "PBE crystal space group for a chemical formula or an agm entry id. "
                "Before web_search, use tool_search to find the lattice_card tool and tool_call to run it."
            ),
        )
    except Exception:
        import logging
        logging.getLogger(__name__).warning("lattice-card skill was not registered", exc_info=True)
