"""Pure per-account retention limits shared with archive validation."""

# Local and imported audit events have independent caps. Receipts and tombstones are
# bounded to keep one account from growing the database without limit.
AUDIT_EVENTS_PER_USER = 5_000
IMPORTED_AUDIT_EVENTS_PER_USER = 5_000
MUTATION_RECEIPTS_PER_USER = 1_000
RUN_TOMBSTONES_PER_USER = 50_000
# Finished races are refused at this cap and are never pruned.
RACE_RESULTS_PER_USER = 200
