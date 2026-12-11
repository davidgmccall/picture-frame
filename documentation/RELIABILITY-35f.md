# Phase 35f — Restart failure handling

If execvp raises OSError after cooperative shutdown, log the failure, cancel the pending GUI poll and quit the GUI. Previously the stopped workers could leave the GUI frozen. Successful restart retains the existing absolute script path and arguments. No automatic retry is introduced.

Regression: 348 Python tests passed in 4.441 seconds; 3073 statements and 834 branches, all covered. Live GUI and subprocess restart not tested.
