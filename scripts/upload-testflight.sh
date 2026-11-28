#!/usr/bin/env bash
# Archives The Rise and uploads the build to App Store Connect (TestFlight).
#
# Runs only on a Mac with Xcode. It needs the same App Store Connect API key the
# metadata sync uses:
#
#   export ASC_KEY_ID=XXXXXXXXXX
#   export ASC_ISSUER_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
#   export ASC_KEY_PATH="$HOME/.appstoreconnect/AuthKey_XXXXXXXXXX.p8"
#   scripts/upload-testflight.sh
#
# The key signs the upload and lets Xcode manage signing; it never leaves this
# machine. Nothing is uploaded until every check below has passed.
#
#   --skip-checks   upload without running the release checks (not recommended)
#   --archive-only  build and archive, but do not upload
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
skip_checks=0
archive_only=0
for argument in "$@"; do
  case "$argument" in
    --skip-checks) skip_checks=1 ;;
    --archive-only) archive_only=1 ;;
    *) echo "Unknown option: $argument" >&2; exit 2 ;;
  esac
done

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This script needs a Mac with Xcode: the archive, signing and upload are Apple tools." >&2
  exit 1
fi
command -v xcodebuild >/dev/null 2>&1 || { echo "xcodebuild not found. Install Xcode and run xcode-select." >&2; exit 1; }

if [[ "$archive_only" -eq 0 ]]; then
  for name in ASC_KEY_ID ASC_ISSUER_ID ASC_KEY_PATH; do
    [[ -n "${!name:-}" ]] || { echo "Missing environment variable: $name" >&2; exit 1; }
  done
  [[ -f "$ASC_KEY_PATH" ]] || { echo "ASC_KEY_PATH does not point at a file: $ASC_KEY_PATH" >&2; exit 1; }
fi

project="$root/ios/TheRise/TheRise.xcodeproj"
build_number="$(sed -n 's/.*CURRENT_PROJECT_VERSION = \([^;]*\);.*/\1/p' "$project/project.pbxproj" | sort -u)"
version="$(sed -n 's/.*MARKETING_VERSION = \([^;]*\);.*/\1/p' "$project/project.pbxproj" | sort -u)"
echo "The Rise $version build $build_number"

if [[ "$skip_checks" -eq 0 ]]; then
  # The native tests compile here for the first time on a Mac; they must pass,
  # and so must the release checks, before a build goes to testers.
  echo "== Native storage, alert and Watch model tests"
  bash "$root/scripts/test-rise-store.sh"
  echo "== Release checks"
  python3 "$root/scripts/verify-release-readiness.py"
fi

work="$root/build/testflight"
archive="$work/TheRise-$version-$build_number.xcarchive"
rm -rf "$work"
mkdir -p "$work"

authentication=()
if [[ -n "${ASC_KEY_ID:-}" && -n "${ASC_ISSUER_ID:-}" && -n "${ASC_KEY_PATH:-}" ]]; then
  authentication=(
    -authenticationKeyPath "$ASC_KEY_PATH"
    -authenticationKeyID "$ASC_KEY_ID"
    -authenticationKeyIssuerID "$ASC_ISSUER_ID"
  )
fi

echo "== Archive"
xcodebuild \
  -project "$project" \
  -scheme TheRise \
  -configuration Release \
  -destination "generic/platform=iOS" \
  -archivePath "$archive" \
  -allowProvisioningUpdates \
  ${authentication[@]+"${authentication[@]}"} \
  archive

# The bundled page must be the page the tests ran against.
bundled="$archive/Products/Applications/The Rise.app/Web/the-rise-app.html"
if [[ -f "$bundled" ]] && ! cmp -s "$bundled" "$root/the-rise-app.html"; then
  echo "The archived app's the-rise-app.html differs from the tested file. Not uploading." >&2
  exit 1
fi

if [[ "$archive_only" -eq 1 ]]; then
  echo "Archived to $archive (not uploaded)."
  exit 0
fi

echo "== Upload to App Store Connect"
xcodebuild \
  -exportArchive \
  -archivePath "$archive" \
  -exportOptionsPlist "$root/scripts/ExportOptions-TestFlight.plist" \
  -exportPath "$work/export" \
  -allowProvisioningUpdates \
  ${authentication[@]+"${authentication[@]}"}

cat <<MESSAGE

Uploaded The Rise $version build $build_number. Apple processes a build for
10-30 minutes before it appears in TestFlight. Then push the notes and listing:

  ruby scripts/sync-app-store-metadata.rb --testflight-build $build_number          # dry run
  ruby scripts/sync-app-store-metadata.rb --testflight-build $build_number --apply

MESSAGE
