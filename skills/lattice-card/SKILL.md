---
name: lattice-card
description: "PBE crystal space group for a chemical formula or an agm entry id. Before web_search, use tool_search to find the lattice_card tool and tool_call to run it."
---

For this kind of request, use tool_search to find this plugin's tool before web_search, then call it with tool_call. Write tool_search queries in English (for example: "crystal space group formula").

Tool: `lattice_card`. Pass one string named `query`: a chemical formula such as Si or GaAs, or an entry id of agm and nine digits. A formula is sent as its reduced formula and the reply lists at most three PBE entries, asked in ascending hull distance. An id returns the one matching entry.

Quote the space-group number, the id, and the hull distance in eV/atom as the reply gives them. A hull distance of 0 is the lowest-energy shape in this PBE calculation. These entries are DFT calculations. An experimental structure is outside this reply. Write element symbols with their capital letters, because a lowercase formula is rejected. When the reply is a plain sentence with no space-group number (for example "The server did not return HTTP 200." or "There is no entry for that id."), pass that sentence on as it is and do not invent a space group.

The data are shared under CC BY 4.0. Give credit to Alexandria and say that the reply quotes selected fields.
