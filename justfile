# Show available recipes when you run bare `just`
default:
    @just --list

# Install dependencies and git hooks
setup:
    npm install
    lefthook install

# Run the app, e.g. `just run Ada`
run name="world":
    node src/index.js {{name}}

# Format all files in place
fmt:
    npx prettier --write .

# Check formatting without changing files
fmt-check:
    npx prettier --check .

# Run the test suite
test:
    node --test

# Everything CI runs
ci: fmt-check test
