"""Assemble a ccNC test package from a pinned, released HomeRoute patch pack.

The original EV6 deltas and Porter fingerprints come from the binary
release; the K5 deltas were generated offline from reviewed mounted files. The native shim, delta applier, FFmpeg decoder (incl. relink materials),
injected Java classes and signed widget are built from the feature sources.
No original firmware is uploaded to the repository or required by CI.
"""
from __future__ import annotations
import argparse
import base64
import json
import configparser
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zipfile

BASELINE_SHA = "a60e76f8df1dc43aae3dc22e3b5495f2137539ad46595a0cc66baefc6afb206c"
INPUTS = (b"core|ee821de523634a17725305b964b5b3f7|9af54b8e506a67f4756e462c24e835e7\n"
          b"utils|1d5d95d4e71bc82974b16817ab5e8a39|63a5f0d1a8fbf444ddf01397d48fd6ec\n")
# Fail closed if the selected feature branch changes any native patch/gate ABI.
SOURCE_SHA = {
    "native/gates.S": "b6a831be974a00ef01ee16e528909a3ae3cfc9a11e0295aeb56592f9acdddd61",
    "native/receiver.c": "31d4b74cddc27a44dacb59cc46796590faf775fa8ad606233c38de8eec316a23",
    "native/receiver_profile.h": "b9c403e152dea72c9e382043dbd3fe23fe998d7386d27f84a9431b06211bcde4",
    "native/apply.c": "5f8cedd455643f2517c2e68dbc6dc39efa6467e14712b7db2ec15ba8e1fa4910",
    "tools/native_patch.py": "15101bfadb4519138ad4eec62f266837593107abe2e28d61d481127efbf27169",
    "package/bin/patch": "0fee2a41cd66133438e2ec6d04f8c600cab6252c1ab928c17cd20209471050d8"
}
K5_REVIEW_SHA = "70836e2530932eb275b2b3ba63d5503e0a834cd428bdb51b1351e1fb5947df03"
REUSE = ("files/porter/fp/HKMC_DiPO.zip", "files/porter/fp/HKMC_DiPO.ids",
         "files/porter/ref/HKMC_DiPO.res")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_delta(data):
    if len(data) < 20:
        raise ValueError("Truncated receiver delta")
    magic, before, after, records = struct.unpack_from("<8sIII", data)
    if magic != b"EHRD0001" or not 52 <= before <= after <= 8*1024*1024 or records > 1024:
        raise ValueError("Invalid receiver delta header")
    pos, end, size = 20, 0, before
    for _ in range(records):
        if pos + 8 > len(data):
            raise ValueError("Truncated receiver delta record")
        offset, length = struct.unpack_from("<II", data, pos)
        pos += 8
        if not length or not end <= offset <= size or offset+length > after or pos+length > len(data):
            raise ValueError("Invalid delta record")
        end = offset+length
        size = max(size, end)
        pos += length
    if pos != len(data) or size != after:
        raise ValueError("Trailing or incomplete receiver delta")


def stage_baseline(archive, source, package, old_delta):
    if not BASELINE_SHA or digest(archive.read_bytes()) != BASELINE_SHA:
        raise ValueError("HomeRoute baseline does not match pinned public Store package")
    for name, expected in SOURCE_SHA.items():
        if digest((source/name).read_bytes().replace(b"\r\n", b"\n")) != expected:
            raise ValueError(f"{name} changed; updating receiver deltas requires full firmware-backed validation")
    with zipfile.ZipFile(archive) as z:
        meta = configparser.ConfigParser(interpolation=None)
        meta.read_string(z.read("NEMESIS.data").decode("utf8"))
        if meta["nemesis"]["id"] != "homeroute" or meta["nemesis"]["package-version"] != "1.0.1":
            raise ValueError("Wrong Store baseline")
        inputs = z.read("files/inputs")
        if inputs != INPUTS:
            raise ValueError("Official 1.0.1 receiver fingerprints changed")
        print("Verified official EV6 receiver fingerprints:", inputs.decode("ascii"), flush=True)
        review = Path(__file__).with_name("k5-receiver-deltas.json").read_bytes().replace(b"\r\n", b"\n")
        if digest(review) != K5_REVIEW_SHA:
            raise ValueError("Reviewed K5 delta manifest changed")
        k5 = json.loads(review)
        if k5["profile"] != "k5-september-2026" or set(k5["libraries"]) != {"core", "utils"}:
            raise ValueError("Unexpected K5 receiver profile")
        from native_patch import PROFILES
        rows = []
        for kind in ("core", "utils"):
            old = next(row.split(b"|") for row in inputs.splitlines() if row.startswith(kind.encode()+b"|"))
            legacy = z.read("files/"+kind+".delta")
            check_delta(legacy)
            legacy_name = f"files/{kind}.{old[1].decode()}.delta"
            (package/legacy_name).write_bytes(legacy)
            rows.append(old)
            record = k5["libraries"][kind]
            if record["input_sha256"] != PROFILES[k5["profile"]][kind]:
                raise ValueError(f"Reviewed K5 {kind} SHA-256 no longer matches source profile")
            before, after = record["input_md5"], record["output_md5"]
            if any(len(h) != 32 or any(ch not in "0123456789abcdef" for ch in h) for h in (before, after)):
                raise ValueError("Malformed K5 fingerprints")
            if before == after or before.encode() in old[1:] or after.encode() in old[1:]:
                raise ValueError("Ambiguous K5 fingerprints")
            payload = base64.b64decode(record["delta_base64"], validate=True)
            if digest(payload) != record["delta_sha256"]:
                raise ValueError(f"K5 {kind} delta digest mismatch")
            check_delta(payload)
            (package/f"files/{kind}.{before}.delta").write_bytes(payload)
            rows.append([kind.encode(), before.encode(), after.encode()])
            print(f"K5 {kind}: {before} -> {after}, delta SHA-256 {digest(payload)}", flush=True)
        (package/"files/inputs").write_bytes(b"".join(b"|".join(row)+b"\n" for row in rows))
        for name in REUSE:
            dst = package/name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(z.read(name))
        old_delta.parent.mkdir(parents=True, exist_ok=True)
        old_delta.write_bytes(z.read("files/porter/delta/HKMC_DiPO.delta"))
    print("Verified official EV6 and offline-reviewed K5 receiver deltas; preserved stock DiPO fingerprints.", flush=True)


def run(source, *args):
    subprocess.run([str(a) for a in args], cwd=source, check=True)


def build(args):
    root = args.source.resolve()
    helpers = Path(__file__).resolve().parent
    sys.path.insert(0, str(root/"tools"))
    from build import stage_package, stage_ccnc_variant, pinned_access_source
    from build_widget import verify_widget

    work = root/".local/build"
    staging = work/"package"
    work.mkdir(parents=True, exist_ok=True)
    stage_package(root/"package", staging, root)
    # stage_package uses the strict profile-aware wrapper from the integration source.
    cert = verify_widget(args.widget, args.sdk)
    stage_ccnc_variant(staging, cert, args.version)
    # Declare the companion using NEMESIS's native APK lifecycle, not a
    # custom package-manager script. The certificate pin was read from this
    # exact APK, which is also included as a standalone build artifact.
    descriptor = staging/"NEMESIS.data"
    text = descriptor.read_text(encoding="utf8")
    if "[app.1]" in text or text.count("[patch.1]") != 1:
        raise ValueError("Unexpected app or patch section")
    text = text.replace("[patch.1]", "[app.1]\nkind=apk\npath=files/homeroute-widget.apk\n"
                        "package=dev.nyx.homeroute\n\n[patch.1]")
    # Test suite depends on the first widget-SDK build of ccNC, not a stock release.
    prefix = "depends="
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith(prefix):
            if "ccnc.gen5w" in line:
                raise ValueError("Unexpected existing ccNC dependency")
            lines[index] += ",ccnc.gen5w@>=2.1.2.1001"
            break
    else:
        raise ValueError("Missing package dependencies")
    descriptor.write_text("\n".join(lines)+"\n", encoding="utf8", newline="\n")
    shutil.copyfile(args.widget, staging/"files/homeroute-widget.apk")
    old_delta = work/"released-HKMC_DiPO.delta"
    stage_baseline(args.baseline, root, staging, old_delta)

    clang = args.ndk/"bin/clang.exe"
    arm = ["--target=armv7a-linux-androideabi19", "-mthumb", "-Os", "-Wall", "-Wextra", "-Werror", "-fno-stack-protector"]
    link = ["-Wl,--hash-style=sysv", "-Wl,-z,max-page-size=4096", "-Wl,--no-undefined"]
    run(root, clang, *arm, "-shared", "-fPIC", "-fvisibility=hidden", *link,
        root/"native/receiver.c", "-o", staging/"files/libhomeroutes.so", "-llog", "-ldl")
    run(root, clang, *arm, "-fPIE", "-pie", *link, root/"native/apply.c", "-o", staging/"bin/apply")
    run(root, sys.executable, root/"tools/build_codec.py", "--ndk", args.ndk,
        "--output", staging/"files/libhomeroutes_codec.so", "--ffmpeg-archive", args.ffmpeg)
    run(root, sys.executable, root.parent/"projection.carplay-aa/native/livepatch/strip_gnu_dynamic.py",
        staging/"files/libhomeroutes.so", staging/"bin/apply")

    android = args.sdk/"platforms/android-30/android.jar"
    classes, dex, smali, porter = (work/name for name in ("classes", "dex", "smali", "porter"))
    for directory in (classes, dex, smali, porter):
        if directory.exists():
            shutil.rmtree(directory)
        directory.mkdir()
    java = sorted((root/"native/java").rglob("*.java"))
    pin_source = root/"native/java/ev/homeroutes/CcncAccess.java"
    pinned = work/"CcncAccess.java"
    pinned.write_text(pinned_access_source(pin_source, cert), encoding="utf8")
    java = [pinned if path == pin_source else path for path in java]
    run(root, "javac", "--release", "8", "-cp", android, "-d", classes, *java)
    jar = work/"homeroutes.jar"
    run(root, "jar", "cf", jar, "-C", classes, ".")
    d8 = args.sdk/"build-tools/35.0.0/lib/d8.jar"
    run(root, "java", "-cp", d8, "com.android.tools.r8.D8", "--release", "--min-api", "17",
        "--lib", android, "--output", dex, jar)
    run(root, "java", "-jar", args.bak/"baksmali.jar", "d", "-a", "17", "-o", smali, dex/"classes.dex")
    deps = os.pathsep.join(str(p) for p in sorted((args.bak/"jars").glob("*.jar")))
    run(root, "javac", "--release", "8", "-cp", deps, "-d", porter,
        *sorted((args.nemesis/"NEMESIS Source/porter/src").rglob("*.java")), helpers/"ReleaseDelta.java")
    dest = staging/"files/porter/delta/HKMC_DiPO.delta"
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(root, "java", "-cp", str(porter)+os.pathsep+deps, "porter.ReleaseDelta", old_delta,
        staging/"files/porter/fp/HKMC_DiPO.zip", smali, dest)
    (staging/"files/HomeRoute-build-provenance.txt").write_text(
        "Base: HomeRoute 1.0.1 public NEMESIS Store package (pinned SHA-256 "+BASELINE_SHA+")\n"
        "Preserved: DiPO stock fingerprints and lifecycle hooks, original EV6 deltas. Added offline-reviewed K5 deltas; exact input and output MD5 required.\n"
        "Rebuilt: native shim and patch applier, Java classes, FFmpeg codec, signed ccNC APK.\n"
        "K5 native deltas were generated and byte-verified offline against the mounted pair using LLVM 17 gates. Actual target-port, ARM execution and vehicle testing remain required.\n",
        encoding="utf8", newline="\n")
    output = root/"dist"/f"homeroute-{args.version}.zip"
    output.parent.mkdir(exist_ok=True)
    candidate = work/output.name
    run(root, sys.executable, args.nemesis/"NEMESIS Source/tools/make_nemesis_package.py", staging, "-o", candidate)
    with zipfile.ZipFile(args.baseline) as base, zipfile.ZipFile(candidate) as rebuilt:
        if rebuilt.read("bin/patch") != (root/"package/bin/patch").read_bytes():
            raise ValueError("Strict profile-aware patch wrapper missing from package")
        if rebuilt.read("files/inputs") != (staging/"files/inputs").read_bytes():
            raise ValueError("Packaged receiver fingerprints changed")
        for row in (staging/"files/inputs").read_bytes().splitlines():
            kind, before, _ = row.decode("ascii").split("|")
            name = f"files/{kind}.{before}.delta"
            if rebuilt.read(name) != (staging/name).read_bytes():
                raise ValueError(f"Packaged receiver delta changed: {name}")
        for name in REUSE:
            if rebuilt.read(name) != base.read(name):
                raise ValueError(f"Packaged reviewed data changed: {name}")
        meta = configparser.ConfigParser(interpolation=None)
        meta.read_string(rebuilt.read("NEMESIS.data").decode("utf8"))
        if any("Launcher_WP3" in n for n in rebuilt.namelist()) or any(
                "Launcher_WP3" in v for section in meta.sections() for v in meta[section].values()):
            raise ValueError("Stock Launcher patch slipped into ccNC package")
        if meta["patch.1"]["target"] != "/system/app/HKMC_DiPO.odex" or "!projection.carplay-ultra" not in meta["nemesis"]["depends"]:
            raise ValueError("ccNC package gates not preserved")
        if (meta["app.1"].get("kind") != "apk" or meta["app.1"].get("package") != "dev.nyx.homeroute"
                or meta["app.1"].get("path") != "files/homeroute-widget.apk"
                or rebuilt.read("files/homeroute-widget.apk") != args.widget.read_bytes()
                or "ccnc.gen5w@>=2.1.2.1001" not in meta["nemesis"]["depends"]):
            raise ValueError("Packaged widget or ccNC dependency does not match test build")
    candidate.replace(output)
    shutil.copyfile(work/"codec/ffmpeg-source-and-relink.zip", output.with_name(output.stem+"-ffmpeg-source-and-relink.zip"))
    shutil.copyfile(args.widget, output.with_name(output.stem+"-widget.apk"))
    print("Packaged release-derived ccNC test build:", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "baseline", "sdk", "ndk", "bak", "ffmpeg", "widget", "nemesis"):
        parser.add_argument("--"+name, type=lambda value: Path(value).resolve(), required=True)
    parser.add_argument("--version", required=True)
    build(parser.parse_args())
