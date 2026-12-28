# HomeRoute for ccNC (experimental)

This optional companion is for the live-surface API in ccNC Gen5W's
`feature/expandable-live-widgets` branch. The normal factory-Home HomeRoute
package remains unchanged. No receiver protocol or native hooks are modified.

## Build and pair

Use your own Android signing key. A locally owned widget APK can be signed
independently of ccNC itself; do not ask for or distribute the ccNC release key.
On Android 4.4, v1 signing is required. Keep the same widget key for updates.
The HomeRoute package builder verifies the actual APK and embeds only its public
certificate SHA-256 into the DiPO bridge. Do not commit the keystore or passwords.

With the SDK, JDK and existing HomeRoute build prerequisites available, set
`HOMEROUTE_WIDGET_STORE_PASS` and `HOMEROUTE_WIDGET_KEY_PASS` locally:

```text
python tools/build_widget.py --sdk <Android-SDK> --keystore <private-keystore> --alias <alias>
python tools/build.py --stock <decoded-system> --receiver <loaded-receiver-inputs> --sdk <Android-SDK> --ccnc-apk dist/homeroute-ccnc-widget.apk
```

To sign the companion yourself, build an aligned unsigned APK instead:

```text
python tools/build_widget.py --sdk <Android-SDK> --unsigned
apksigner sign --ks <private-keystore> --ks-key-alias <alias> --v1-signing-enabled true --v2-signing-enabled true --out dist/homeroute-ccnc-widget.apk dist/homeroute-ccnc-widget-unsigned.apk
apksigner verify --min-sdk-version 19 --print-certs dist/homeroute-ccnc-widget.apk
```

Then pass that signed APK to `tools/build.py --ccnc-apk` as above. The builder
needs the APK/public certificate only, not the signing key. The ccNC suite
can use the same test certificate or a different one; the companion pin is
independent of the ccNC Home signer. Never put the private key into Git.

The Windows native build continues to use **all** upstream receiver, DiPO,
Porter, exact-input binary patch and FFmpeg compatibility gates. The ccNC build
does not need the stock Launcher odex or APK. It still requires the reviewed
CarPlay/AA receiver files; do not override the checks. The regular HomeRoute
build (without `--ccnc-apk`) remains the stock launcher variant and does not trust
the companion. The two variants use the same NEMESIS package ID so they cannot
be installed alongside one another. Uninstall the old variant before swapping.

The ccNC variant outputs `homeroute-1.0.2-ccnc.1.zip`, a matching
`-widget.apk`, and the FFmpeg source and relink archive required for distribution.
Install the matching APK separately using an authorized ADB/package install
workflow. The APK itself does not patch DiPO and will not work without the
matched NEMESIS package. The patch does not silently install or uninstall APKs.
Keep the existing HomeRoute/CarPlay Ultra conflict restrictions.

## Test on the car (parked)

- Install the matching branch of ccNC (including the live surface API).
- Install the companion APK, then the HomeRoute ccNC NEMESIS package.
- In ccNC, long-press a welcome card and choose **HomeRoute Map · Both Cards**,
  or use Add Widget on any app page. The clock column stays unchanged.
- Connect CarPlay, start navigation, and confirm the real secondary phone view
  appears. Check the map's full content; the 832x720 negotiation is unchanged,
  so other widget aspect ratios are fitted with black bars, not stretched or cropped.
- Swipe to another page, return, resize, edit, lock/unlock or leave Home.
  The video session stays alive even when the widget's surface is detached.
- Open CarPlay by tapping the map, disconnect/reconnect the phone, confirm the
  fallback and camera priority, wireless stability, audio, and no stale frames.
- Kill/restart the widget process and DiPO separately; check surface recovery.
- Collect `sys.ehr.status`, `sys.ehr.codec`, `sys.ehr.render`, `sys.ehr.home`
  and `sys.ehr.java` without capturing personal route images.
- Reinstall with a different test signer only after removing the APK and
  rebuilding the NEMESIS package for the new certificate.

These are hardware gates, not claims of tested vehicle support.

## Transport and security

ccNC owns the TextureView. The SDK copies its Surface lease to the companion,
which keeps a separate parcelled reference and passes it to DiPO's existing
`homeroutes` Binder service. The companion never decodes or copies video pixels.
DiPO accepts only the exact dedicated companion UID/package and pinned signing
certificate in ccNC mode. A callback from UID 1000 makes the widget visible
only after the current target receives a rendered frame. Detaching the target
does not stop CarPlay; the existing decoder continues off-screen. Stale callbacks
and dropped Binder connections are ignored, and lookup retries back off.

A map tap forwards only the existing fixed OEM DiPO shortcut, not arbitrary
intents. Factory mode retains its original system-UID-only binder authorization.
No pairing, encryption or native receiver gates are changed.

The vendored ccNC SDK is licensed under MIT; see `CCNC-SDK-LICENSE` and
the upstream commit referenced in the file. HomeRoute's license and notice
apply to the remaining code.
