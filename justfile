# List available recipes.
default:
    just --list

# Run the opt-in Playwright browser tests.
[positional-arguments]
test-browser *flags:
    uv run --group browser pytest tests/crit_app/e2e --run-browser "$@"

# Create the database tables and blob directories if they are missing.
db-setup:
    uv run python -m crit_app.db.setup

# Delete the database and all cached blob data after interactive confirmation.
db-delete:
    uv run python -m crit_app.db.setup --delete

# Create potencies.csv from job potencies
write-potencies:
    uv run python -m fflogs_rotation.job_data.potencies.potency compile-potencies

# Copy potencies to a new patch; append --dry-run to preview.
[positional-arguments]
new-patch-copy new_patch reference_patch *flags:
    uv run python -m fflogs_rotation.job_data.potencies.potency create-new-patch "$@"
