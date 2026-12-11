# Phase 35a — Navigation recovery

Manual navigation advances past images that fail to load, using the existing database ordering and filters. Home starts at the newest history entry and proceeds toward older entries; End starts at the oldest history entry and proceeds toward newer entries. Repeated candidate IDs terminate the search, including the existing history-boundary behavior. Failed attempts restore the original metadata and anniversary flag. No database records are deleted.

Validation: 344 Python tests passed; 3030 statements and 818 branches, none missed. Live GUI and web integration were not tested. A long sequence of unusable images may delay the GUI because navigation remains synchronous.
