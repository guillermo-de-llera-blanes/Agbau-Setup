# Agbau Setup GUI releases

This repository holds the browser interface and signed-release tools. Bela projects, audio samples, firmware and device settings stay outside GUI releases.

## Release files

The instrument downloads `manifest.json`, `manifest.sig` and `agbau-gui-VERSION.zip` from the latest GitHub Release. The ZIP contains only the allowlisted GUI files and signed metadata. The updater checks the signature, file hashes, model and version before switching the app. Each instrument must first have the matching updater and public key installed.

The updater currently fetches public GitHub release assets without credentials. A private repository requires manual signed-ZIP installation or a separately designed authenticated download mechanism.

## Build a signed release

Keep the RSA 3072-bit private signing key outside this repository and backed up securely. Never upload it. Use the matching public key when provisioning each instrument.

From the repository root, with Python 3 and OpenSSL installed:

```sh
python3 -B tools/package_gui.py 1.0.0 --models agbau-1 \
  --key /secure/path/private.pem --public /secure/path/public.pem \
  --notes /path/to/release-notes.txt --out dist/1.0.0
```

For later releases, increase the version and set `--minimum` to the oldest supported installed version. Test the interface on each model before including it in `--models`.

Create a GitHub Release tagged `v1.0.0` and attach all three files from `dist/1.0.0`. Mark the release as latest. Instruments can then use Setup → App Updates → Check for updates once provisioned. The updater also accepts a signed ZIP manually.

## Editing

`gui/` is the deployed browser bundle from Agbau 1. The development TypeScript tree in the main Agbau workspace still needs reconciliation with this bundle before it can safely replace it. Keep the deployed bundle as the baseline until that comparison is complete. Avoid publishing instrument projects, samples, credentials or signing keys.
