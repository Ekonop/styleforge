# Contributing

Use Python 3.9 or newer for the core. Keep platform-specific paths behind
adapters and exercise them with temporary home directories. Never include real
agent configuration, credentials, or backups in fixtures.

```sh
python3 -m unittest discover -s tests -v
cd desktop
npm ci
npm run build
cargo fmt --manifest-path src-tauri/Cargo.toml --check
cargo clippy --manifest-path src-tauri/Cargo.toml --release --locked --all-targets -- -D warnings
cargo test --manifest-path src-tauri/Cargo.toml --release --locked
```

`npm run build` packages the Linux release as an AppImage. For frontend-only
verification, use `npm run build:frontend`.

Update STATUS.md with the flow you exercised, its failure case, and the commands
and outcomes you observed. Include harness versions for any live pickup claims.

See the [Linux desktop prerequisites](README.md#linux-desktop) for native packages.
