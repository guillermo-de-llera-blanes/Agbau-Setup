# Agbau Setup GUI releases

This repository holds the browser interface and signed-release tools. Bela projects, audio samples, firmware and device settings stay outside GUI releases.

## Browser-assisted updates

The musician’s browser downloads `updates/agbau-gui.zip` from the public
`main` branch, then uploads it to the connected Bela. Bela verifies the
signature, hashes, model and version before installing. No GitHub token or
Bela internet route is needed for this path.

After building a signed release, copy the versioned ZIP to
`updates/agbau-gui.zip`, commit it with the GUI source and push to `main`.
The repository must be public for unauthenticated browser downloads. Review
its entire Git history for secrets and private material before changing
visibility. Never publish the signing key. GitHub raw caching can delay
availability briefly.

The first browser-assisted version must be installed using the existing
**Check signed ZIP** button. Later versions can use **Check for updates**.
Keep the existing signed ZIP fallback available for offline use.

## Release files

The instrument downloads `manifest.json`, `manifest.sig` and `agbau-gui-VERSION.zip` from the latest GitHub Release. The ZIP contains only the allowlisted GUI files and signed metadata. The updater checks the signature, file hashes, model and version before switching the app. Each instrument must first have the matching updater and public key installed.

The private GitHub downloader uses a separate fine-grained token on each instrument, with Contents read access to this repository only. Tokens are entered interactively on the instrument and stored root-only outside the web app. Never commit tokens.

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

## Provision an instrument

Back up the instrument first. Install the matching signed baseline with `updater/install.sh` as root on the Bela, passing the model, public key, baseline ZIP and `guillermo-de-llera-blanes/Agbau-Setup`. The installer requires the existing hosted app and preserves its backend integrations.

After installation, run `sudo python3 -B /opt/agbau-updater/set_github_token.py` in an interactive terminal on that Bela. Paste that instrument's fine-grained token at the hidden prompt. Run the same command to rotate it. Tokens expire according to the settings chosen in GitHub.

Use Setup → App Updates → Check for updates. Verify audio and MIDI after initial provisioning. The signed updater restarts the web app only during later GUI updates.
