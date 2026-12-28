# Nyx HomeRoute ccNC test package

This fork-only automation remains separate from the upstream feature PR.
Run **Actions → Nyx HomeRoute ccNC test package → Run workflow**. It also
runs on build-automation pushes to `stable` and checks for new integration
branch commits twice an hour (set `AUTO_BUILD=false` to disable the scheduled
checks). The dispatch event `build-homeroute-test` always rebuilds.

## Required secrets

Use the same dedicated PKCS12 Android test key as the ccNC fork. Set
repository Actions secrets `ANDROID_KEYSTORE_BASE64`,
`ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`, and
`ANDROID_KEY_PASSWORD`. Never commit the signing key or use the original
developer's signing key. No firmware files, separate repository, private
download token, or additional secrets are necessary for this test workflow.

## Verified public package dependency

The workflow downloads the exact public HomeRoute 1.0.0 package from the
official NEMESIS Store, SHA-256
`ec1ea61a084b3c50eb62e57ace7906918f5754cfd7899de0d4e41514365aacce`.
It preserves the two published native receiver deltas, their input/output
fingerprints, and the released DiPO fingerprint pack and three lifecycle
hook records. The stock launcher patch is excluded. A change to the reviewed
native gate sources or package checksum fails the build.

Our own native shim, patch applier, decoder, injected Java classes and signed
widget are built using the feature source. Porter's own fingerprint-delta
writer, parser and API-17 assembler generate and check the replacement
classes; the released OEM hook records remain byte-identical. The new
NEMESIS ZIP includes provenance and checks the reused data after packaging.
The normal runtime receiver fingerprint and Porter compatibility checks
still apply; this is not a compatibility bypass.

## Outputs and validation

The install ZIP declares the verified widget APK as a native NEMESIS APK app entry.
Install ccNC test version 2.1.2.1001 or later first, then the HomeRoute package;
NEMESIS manages the embedded companion APK installation and removal. A separate
widget APK is also included for debugging.

The workflow uploads the install ZIP, widget APK, rebuilt FFmpeg source and
relink ZIP, SHA256SUMS and source commit from a pinned toolchain. Versions
increase with the run number, and test artifacts are retained for 14 days.
The source and relink bundle must accompany distribution of the install ZIP.

The released-store route is useful for widget tests. It cannot reproduce
the exact target ODEX or execute ARM gate tests against original receiver
images without firmware. Full firmware-backed validation is still necessary
before claiming expanded vehicle compatibility. Use the ordinary upstream
`tools/build.py --stock ... --receiver ...` for that validation. HomeRoute
continues to conflict with CarPlay Ultra and needs compatible CarPlay/AA
1.0.27 receiver inputs. Do not bypass these guards.

These builds are fork test artifacts, not official releases from HomeRoute.
