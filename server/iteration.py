"""Authorized per-iteration budgets; never infer permission from an arbitrary number."""
import os
ITERATION=os.getenv('AVS_ITERATION','V2')
LIMITS={'V2':40,'V3':200}
if ITERATION not in LIMITS:raise RuntimeError('Unknown iteration; explicitly configure an authorized ledger first.')
DEVELOPMENT_LIMIT=LIMITS[ITERATION]
