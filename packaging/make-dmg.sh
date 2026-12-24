#!/bin/sh
# dist의 앱을 설치용 DMG로 만든다
set -eu
cd "$(dirname "$0")/.."
stage=$(mktemp -d)
trap 'rm -rf "${stage:?}"' EXIT
cp -R "dist/Lecture Notes.app" "$stage/"
ln -s /Applications "$stage/Applications"
hdiutil create -quiet -volname "Lecture Notes" -srcfolder "$stage" -ov -format UDZO "dist/Lecture-Notes-0.2.0.dmg"
echo "dist/Lecture-Notes-0.2.0.dmg"
