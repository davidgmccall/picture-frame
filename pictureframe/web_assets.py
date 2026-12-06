"""Shared runtime asset scope for deployment and source-change monitoring."""

ASSET_DIRECTORIES = ('icons', 'favicon')
# Literal lowercase suffixes, matching SourceMonitor's selection semantics.
ASSET_SUFFIXES = ('.png', '.svg', '.ico', '.gif', '.jpg', '.jpeg', '.webp',
                  '.avif', '.bmp', '.json', '.xml')
# Match SourceMonitor 1.0.0's ignored generated/development directory names.
ASSET_EXCLUDED_NAMES = frozenset({'.git', '__pycache__', 'node_modules', 'tests',
                                  'benchmarks', 'documentation', 'htmlcov',
                                  'coverage', 'dist', 'build', 'venv', '.venv',
                                  'pushover_secrets.py'})
