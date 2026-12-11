# Lattice Card

Look up the space-group number of a PBE-relaxed crystal from a chemical formula or an agm entry id. Disclosure — sends the reduced formula or the id over HTTPS to alexandria.icams.rub.de on the path /pbe/v1 only, with no API key, and is built on the Alexandria database. A formula is sent as its reduced formula, at most three entries are returned, and the request asks the server to sort by ascending hull distance. Each entry shows the descriptive formula, the space-group number, the id, the elements, the element count, the site count, the XC functional, and the hull distance in eV/atom as stored. A hull distance of 0 is the lowest-energy shape in this PBE calculation. The reply keeps that server order only when the distances ascend. The total is shown when the server sends it, or when the server says the page holds every match. The database-size field is not the match count. An id returns the one matching entry. These entries are DFT calculations. An experimental structure is outside this reply. The data are shared under CC BY 4.0. Give credit to Alexandria, link https://creativecommons.org/licenses/by/4.0/, and note that this reply quotes selected fields and omits the rest. Cite https://doi.org/10.1088/2515-7639/ae6620. The tool is on for every surface, including anyone allowed on the Hermes gateway. Turn it off with hermes tools. A successful reply stays under <HERMES_HOME>/plugin-data/lattice-card until the next UTC day. There is no cron job and no other host. Asking runs the read, and cron, yolo, and approvals off can run it too, because the call does not change a remote record. Each request stops when the server sends no data for 30 seconds, and the run has no second deadline. A redirect is not followed, and links.next is not requested. Environment proxy settings are not used. Saved replies remain after uninstall until that data folder is deleted.

## Install and call

Run these three commands from this directory.

```
hermes plugins install --no-enable "file://$PWD"
hermes plugins enable lattice-card
python -c 'import model_tools; print(model_tools.handle_function_call("lattice_card", {"query": "Si"}))'
```

The tool name is lattice_card. Pass one string named query. A chemical formula is sent as its reduced formula with page_limit 3, sorted by ascending hull distance. An id is the letters agm and nine digits, and that request asks for one entry.

## Reply

A formula page lists at most three cards. Each card quotes the descriptive formula, the reduced formula, the space-group number, the id, the elements, the element count, the site count, the XC functional, and the hull distance in eV/atom. A hull distance of 0 is the lowest-energy shape in this PBE calculation. The page is shown in the server order only when those distances ascend. The total is shown when the server sends it, or when the server says the page holds every match. The database-size field is not the match count. One card is not called the only crystal. An id reply is the one matching entry. These entries are DFT calculations. An experimental structure is outside this reply.

## What was not verified

- HTTP 429 was not received. No numeric rate limit is stated.
- Formulas typed in lowercase are rejected. "SI" is read as sulfur and iodine and sent as IS.
- Counts, ids, and space-group numbers can change by the day and are not pinned.
