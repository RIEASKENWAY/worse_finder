#!/usr/bin/env python3
"""Build the pinned upstream source on macOS, retaining re-signable App Groups.

The result has an ad-hoc signature, not an Apple device provisioning profile.
No Apple account, certificate, private key, or password is used by this recipe.
"""

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile


UPSTREAM_SHA = "ebcae9e92d82c788392b4442bfb36d07c2c7bbb3"
UPSTREAM_URL = "https://github.com/melvinsh/worse_finder"
GROUP_KEY = "com.apple.security.application-groups"
EXPECTED_GROUPS = ["group.com.example.worsefinder"]
BUNDLE_ID = "com.example.worsefinder"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command, log_path, *, cwd=None, capture=False):
    command = [str(item) for item in command]
    line = "$ " + shlex.join(command)
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as log:
        log.write(line + "\n")
        log.flush()
        if capture:
            result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, check=False)
            log.write(result.stdout.decode("utf-8", errors="replace"))
            log.write(result.stderr.decode("utf-8", errors="replace"))
            if result.returncode:
                raise RuntimeError(f"Command failed ({result.returncode}): {line}")
            return result.stdout
        with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True,
                              encoding="utf-8", errors="replace", bufsize=1) as process:
            for output_line in process.stdout:
                log.write(output_line)
                print(output_line, end="", flush=True)
            code = process.wait()
        if code:
            raise RuntimeError(f"Command failed ({code}): {line}")
    return b""


def embedded_entitlements(app, log_path):
    raw = run(["codesign", "--display", "--entitlements", ":-", app],
              log_path, capture=True)
    parsed = plistlib.loads(raw)
    require(parsed.get(GROUP_KEY) == EXPECTED_GROUPS,
            f"Missing or unexpected embedded App Groups: {parsed.get(GROUP_KEY)!r}")
    require(set(parsed) == {GROUP_KEY}, "Unexpected entitlement in pre-signature")
    return parsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    output = args.output.resolve()
    require(output != source and source not in output.parents,
            "Output must be outside the pinned source checkout")
    output.mkdir(parents=True, exist_ok=True)
    require(not any(output.iterdir()), "Output directory must be empty; previous builds are retained")
    log_path = output / "build.log"
    log_path.touch()
    report_path = output / "verification.json"
    report = {
        "status": "building",
        "source_repository": UPSTREAM_URL,
        "source_commit": UPSTREAM_SHA,
        "recipe_commit": os.environ.get("GITHUB_SHA"),
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "created_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "signing": "ad-hoc only; requires local Apple account re-signing",
        "device_install_tested": False,
        "app_group_provisioning_tested": False,
        "bilibili_export_tested": False,
    }
    try:
        require(platform.system() == "Darwin", "Compilation requires macOS with Xcode 27")
        preferred_xcode = Path("/Applications/Xcode_27.2.app/Contents/Developer")
        if preferred_xcode.exists():
            os.environ["DEVELOPER_DIR"] = str(preferred_xcode)
        version = run(["xcodebuild", "-version"], log_path, capture=True).decode().strip()
        require(re.search(r"^Xcode 27(?:\.|$)", version, re.MULTILINE),
                f"Expected Xcode 27, found {version}")
        report["xcode"] = version
        report["iphoneos_sdk"] = run(
            ["xcrun", "--sdk", "iphoneos", "--show-sdk-version"],
            log_path, capture=True).decode().strip()
        actual_sha = run(["git", "rev-parse", "HEAD"], log_path,
                         cwd=source, capture=True).decode().strip()
        require(actual_sha == UPSTREAM_SHA, f"Unexpected upstream commit: {actual_sha}")
        require(not run(["git", "status", "--porcelain"], log_path,
                        cwd=source, capture=True).strip(), "Source checkout is not clean")
        entitlements = source / "worse_finder/worse_finder.entitlements"
        with entitlements.open("rb") as stream:
            expected = plistlib.load(stream)
        require(expected == {GROUP_KEY: EXPECTED_GROUPS}, "Upstream entitlements differ from review")

        with tempfile.TemporaryDirectory(prefix="worse-finder-build-") as tmp:
            staging = Path(tmp)
            products = staging / "Products"
            run([
                "xcodebuild", "-project", source / "worse_finder.xcodeproj",
                "-target", "worse_finder", "-configuration", "Release",
                "-sdk", "iphoneos", "ARCHS=arm64", "ONLY_ACTIVE_ARCH=NO",
                "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO",
                "CODE_SIGN_IDENTITY=", "DEVELOPMENT_TEAM=",
                f"SYMROOT={staging / 'Build'}", f"OBJROOT={staging / 'Intermediates'}",
                f"CONFIGURATION_BUILD_DIR={products}", "build",
            ], log_path, cwd=source)
            compiled_app = products / "worse_finder.app"
            require(compiled_app.is_dir(), "Xcode did not produce worse_finder.app")
            payload = staging / "package/Payload"
            payload.mkdir(parents=True)
            app = payload / compiled_app.name
            run(["ditto", compiled_app, app], log_path)
            require(not list(app.rglob("*.appex")), "Unexpected extension requires separate signing review")
            require(not list(app.rglob("embedded.mobileprovision")), "Unexpected personal provisioning profile")
            # Sign nested libraries before the main bundle, without inventing entitlements.
            nested = list(app.rglob("*.dylib")) + list(app.rglob("*.framework"))
            for code in sorted(nested, key=lambda item: len(item.parts), reverse=True):
                run(["codesign", "--force", "--sign", "-", "--timestamp=none", code], log_path)
            run(["codesign", "--force", "--sign", "-", "--timestamp=none",
                 "--generate-entitlement-der", "--entitlements", entitlements, app], log_path)
            embedded_entitlements(app, log_path)
            run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app], log_path)

            ipa = output / f"worse_finder-{UPSTREAM_SHA[:7]}-resign.ipa"
            run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", payload, ipa], log_path)
            # Inspect the final ZIP and then check signatures/entitlements from its extracted app.
            with zipfile.ZipFile(ipa) as archive:
                require(archive.testzip() is None, "IPA ZIP CRC check failed")
                require("Payload/worse_finder.app/Info.plist" in archive.namelist(),
                        "IPA has the wrong Payload layout")
                require(not any(name.endswith("embedded.mobileprovision") for name in archive.namelist()),
                        "IPA unexpectedly contains a provisioning profile")
            unpacked = staging / "verify-final-ipa"
            run(["ditto", "-x", "-k", ipa, unpacked], log_path)
            final_app = unpacked / "Payload/worse_finder.app"
            run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", final_app], log_path)
            actual_entitlements = embedded_entitlements(final_app, log_path)
            with (output / "embedded-entitlements.plist").open("wb") as stream:
                plistlib.dump(actual_entitlements, stream)
            with (final_app / "Info.plist").open("rb") as stream:
                info = plistlib.load(stream)
            require(info.get("CFBundleIdentifier") == BUNDLE_ID, "Unexpected bundle identifier")
            require(info.get("CFBundleSupportedPlatforms") == ["iPhoneOS"], "Not an iPhoneOS bundle")
            executable = info.get("CFBundleExecutable")
            require(isinstance(executable, str) and Path(executable).name == executable,
                    "Invalid executable name")
            binary = final_app / executable
            archs = run(["xcrun", "lipo", "-archs", binary], log_path, capture=True).decode().strip()
            require(archs.split() == ["arm64"], f"Unexpected architectures: {archs}")
            build_version = run(["xcrun", "vtool", "-show-build", binary], log_path, capture=True).decode()
            require(re.search(r"platform\s+IOS\s", build_version), "Mach-O is not built for iOS devices")
            report.update({
                "bundle_identifier": info["CFBundleIdentifier"],
                "minimum_os_version": info.get("MinimumOSVersion"),
                "architectures": archs.split(),
                "embedded_entitlements": actual_entitlements,
                "final_ipa_signature_verified": True,
                "final_ipa_zip_crc_verified": True,
                "ipa": ipa.name,
                "ipa_sha256": sha256(ipa),
                "ipa_bytes": ipa.stat().st_size,
                "mach_o_build_version": build_version,
            })

        require(not run(["git", "status", "--porcelain"], log_path,
                        cwd=source, capture=True).strip(), "Build unexpectedly changed the source")
        source_zip = output / f"worse_finder-source-{UPSTREAM_SHA[:7]}.zip"
        run(["git", "archive", "--format=zip", f"--output={source_zip}", UPSTREAM_SHA],
            log_path, cwd=source)
        shutil.copy2(source / "LICENSE", output / "LICENSE")
        (output / "INSTALL-NOTE.txt").write_text(
            "This IPA is ad-hoc signed for local re-signing, NOT directly installable.\n"
            "No Apple account or provisioning profile was used in the cloud build.\n"
            "AltServer must create a valid App Group, associate it with the App ID, and re-sign\n"
            "with a matching Apple provisioning profile. Installation alone is not acceptance.\n"
            "Verify launch, absence of 'no accessible App Group', Bilibili directory access,\n"
            "and one small export on the owner's iPhone. Keep the existing Bilibili app and cache.\n"
            f"Source: {UPSTREAM_URL}/tree/{UPSTREAM_SHA}\n", encoding="utf-8")
        report["source_archive_sha256"] = sha256(source_zip)
        report["status"] = "verified_for_local_resigning"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        deliverables = [ipa, source_zip, report_path, output / "embedded-entitlements.plist",
                        output / "LICENSE", output / "INSTALL-NOTE.txt"]
        (output / "SHA256SUMS.txt").write_text(
            "".join(f"{sha256(file)}  {file.name}\n" for file in deliverables), encoding="utf-8")
        print(f"Verified IPA for local re-signing: {ipa}")
        return 0
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"ERROR: {exc}\n")
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
