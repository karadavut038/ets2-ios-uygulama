#!/bin/bash
# İmzasız RoneyFarm.ipa üretir (macOS). Sonra kendi sertifikanla imzala.
set -euo pipefail
cd "$(dirname "$0")"; rm -rf build; mkdir -p build
swiftc -o build/test test/main.swift app/Kilit.swift app/Model.swift && ./build/test
yap() { # sdk hedef klasör
  local A="$3/RoneyFarm.app"; mkdir -p "$A"
  xcrun -sdk "$1" swiftc -O -target "$2" -sdk "$(xcrun --sdk "$1" --show-sdk-path)" -module-name RoneyFarm -o "$A/RoneyFarm" app/*.swift
  cp app/Info.plist app/*.png "$A/"; printf 'APPL????' > "$A/PkgInfo"
}
yap iphoneos arm64-apple-ios15.0 build/Payload
plutil -lint build/Payload/RoneyFarm.app/Info.plist; plutil -convert binary1 build/Payload/RoneyFarm.app/Info.plist
( cd build && zip -qry RoneyFarm.ipa Payload )
yap iphonesimulator $(uname -m)-apple-ios15.0-simulator build/Sim
/usr/libexec/PlistBuddy -c "Set :CFBundleSupportedPlatforms:0 iPhoneSimulator" build/Sim/RoneyFarm.app/Info.plist
ls -la build
