# Nyx HomeRoute ccNC test package

This fork-only workflow is separate from the upstream integration PR. In the
fork, enable Actions and run **Nyx HomeRoute ccNC test package → Run workflow**.
Set the repository variable `AUTO_BUILD=true` to check for new integration
branch commits twice an hour and automatically package them. Manual builds
and repository dispatch (`build-homeroute-test`) always rebuild.

Use the same dedicated PKCS12 Android test key as the ccNC fork. Add the
repository Actions secrets `ANDROID_KEYSTORE_BASE64`,
`ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and
`ANDROID_KEY_PASSWORD`. Never commit the signing key or use the original
developer's signing key.

## Firmware inputs

HomeRoute's ordinary native builder creates receiver deltas from exact
known, compatible original files, and Porter creates DiPO smali patches.
The workflow deliberately does not guess or bypass the hash/Porter gates.
Provide your authorized files in a ZIP named `homeroute-inputs.zip`:

```
stock/
  app/
    HKMC_DiPO.apk
    HKMC_DiPO.odex
  framework/
    ... original firmware's matching framework files ...
receiver/
  HKMC_DiPO.odex
  libCarPlayCore.so
  libCarPlayUtils.so
```

The receiver folder must contain the actual loaded receiver inputs for
reviewed projection.carplay-aa 1.0.27, not the already HomeRoute-patched
versions. The verified SHA-256 values are:

- Core: `1132fd7348ffe3d32352b1f4f91e3e80ebe3c9773efb7f4e77d2ca03ae030755`
- Utils: `6a033458fbba03471a32d3e55800f9da2cbf198cbfd42bb6af17cb0add8f13a5`

Compute the ZIP SHA-256 and set Actions repository variable
`HOMEROUTE_INPUTS_SHA256` to that value. Provide either a private
download URL as Actions secret `HOMEROUTE_INPUTS_URL`, or a private GitHub
release containing that ZIP, with repository variables
`HOMEROUTE_INPUT_REPOSITORY` (owner/repo) and `HOMEROUTE_INPUT_TAG`
(tag), plus a read-only release access token as secret
`HOMEROUTE_INPUT_TOKEN`. No private build repository is needed if the URL
is used. Keep the original firmware inputs out of the public source tree.

## Outputs

The Windows runner uses the normal HomeRoute build scripts, with pinned
NEMESIS, projection.carplay-aa, Android tooling, FFmpeg and smali inputs.
It runs host tests, signs the companion APK, builds the ccNC variant's
NEMESIS package (no factory Home patch), runs native gate tests, and uploads
only the install ZIP, widget APK, FFmpeg source/relink ZIP, source SHA and
checksums. No raw input archive or signing key is uploaded. The unique
numeric test version increases with each workflow run. Test artifact
retention is 14 days. These are not official HomeRoute releases.

Use the matching ccNC test build and the companion APK with the same test
key. This build does not change HomeRoute's existing receiver compatibility
constraints; do not stack receiver patch packages on an unverified receiver.
