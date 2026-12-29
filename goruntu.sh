#!/bin/bash
# Simülatörde uygulamayı açıp ekran görüntüsü alır.
set -x
ID=$(xcrun simctl list devices available -j | python3 -c "import json,sys; d=json.load(sys.stdin)['devices']; l=[x for k,v in d.items() if 'iOS' in k for x in v if x['name'].startswith('iPhone') and 'SE' not in x['name']]; print(l[-1]['udid'])")
xcrun simctl boot $ID; xcrun simctl bootstatus $ID -b
codesign -s - --force build/Sim/RoneyFarm.app || true
xcrun simctl install $ID build/Sim/RoneyFarm.app
mkdir -p shots
xcrun simctl launch $ID com.roney.farm -ornek; sleep 45; xcrun simctl io $ID screenshot shots/2-ornek.png
{ ps aux | grep '[R]oneyFarm.app/RoneyFarm'; ls ~/Library/Logs/DiagnosticReports | grep -i roney; F=$(ls -t ~/Library/Logs/DiagnosticReports/*oney* | head -1); head -c 9000 "$F"; } > shots/calisiyor.txt 2>&1
sleep 15; xcrun simctl io $ID screenshot shots/3-ornek.png
