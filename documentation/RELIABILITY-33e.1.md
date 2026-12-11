# Phase 33e.1 — Web command diagnostics

Each forwarded command now carries a UUID and a tab before the existing command string. Install the Python and Node changes together and restart the application. Python also accepts legacy untagged commands. The HTTP response and browser behavior are unchanged. The web log records receipt and pipe write completion/failure; the Python log records dispatch entry, return or exception using the same ID. Query values are omitted from the new diagnostic messages. A dispatch return does not prove that the image changed, and pipe completion does not prove receipt by Python. No automatic retries or acknowledgments are introduced.

Validation: 336 Python tests passed; coverage 2966 statements and 798 branches, 100% both. 18 standalone Node tests passed; syntax check passed. Express unavailable, so updated HTTP integration test was not executed. Live browser and hardware not tested.
