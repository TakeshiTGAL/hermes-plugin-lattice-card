"""Tool schema. The description is one string so the catalog reader can see it."""

LATTICE_CARD = {
    "name": "lattice_card",
    "description": "Crystal space group for one formula. Send a chemical formula or a nine-digit agm id for PBE lattice structure lookup. The reply lists at most three PBE lattice cards with space group number, hull distance, site count, and elements. The total is shown when the server sends it, or when the server says the page holds every match.",
    "annotations": {"readOnlyHint": True},
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "A chemical formula or an entry id of agm and nine digits.",
            }
        },
        "required": ["query"],
    },
}

ALL_SCHEMAS = [LATTICE_CARD]
