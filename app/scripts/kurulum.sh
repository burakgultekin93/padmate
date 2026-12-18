#!/bin/bash
# PadMate iOS projesini hazirlar ve Xcode'da acar. Mac'te Terminal'den calistir:
#   cd ~/Desktop/PadMate && bash scripts/kurulum.sh
set -e
cd "$(dirname "$0")/.."
command -v node >/dev/null || { echo "Node.js yok: https://nodejs.org adresinden LTS surumu kur."; exit 1; }
command -v xcodebuild >/dev/null || { echo "Xcode yok: App Store'dan Xcode kur."; exit 1; }

echo "1/5 Paketler kuruluyor..."
npm install --no-fund --no-audit
echo "2/5 Uygulama kodu derleniyor..."
npm run build
echo "3/5 iOS projesi olusturuluyor..."
[ -d ios ] || npx cap add ios
npx cap sync ios

APP=ios/App/App
PL="$APP/Info.plist"
pb(){ /usr/libexec/PlistBuddy -c "$1" "$PL" 2>/dev/null || true; }
echo "4/5 Izinler, yon ve ikon ayarlaniyor..."
pb "Delete :NSCameraUsageDescription";        pb "Add :NSCameraUsageDescription string PadMate, bilgisayarındaki QR kodu okumak için kamerayı kullanır."
pb "Delete :NSLocalNetworkUsageDescription";  pb "Add :NSLocalNetworkUsageDescription string PadMate, aynı Wi-Fi ağındaki bilgisayarına bağlanmak için yerel ağı kullanır."
pb "Delete :NSMotionUsageDescription";        pb "Add :NSMotionUsageDescription string Gyro nişan ve sallama özellikleri için hareket sensörü kullanılır."
pb "Delete :NSAppTransportSecurity";          pb "Add :NSAppTransportSecurity dict"; pb "Add :NSAppTransportSecurity:NSAllowsLocalNetworking bool true"
pb "Delete :ITSAppUsesNonExemptEncryption";   pb "Add :ITSAppUsesNonExemptEncryption bool false"
pb "Delete :UIRequiresFullScreen";            pb "Add :UIRequiresFullScreen bool true"
pb "Delete :UIStatusBarHidden";               pb "Add :UIStatusBarHidden bool true"
pb "Delete :UIViewControllerBasedStatusBarAppearance"; pb "Add :UIViewControllerBasedStatusBarAppearance bool false"
pb "Delete :CFBundleDisplayName";             pb "Add :CFBundleDisplayName string PadMate"
for key in UISupportedInterfaceOrientations "UISupportedInterfaceOrientations~ipad"; do
  pb "Delete :$key"; pb "Add :$key array"
  pb "Add :$key:0 string UIInterfaceOrientationLandscapeRight"
  pb "Add :$key:1 string UIInterfaceOrientationLandscapeLeft"
done

# Oyun sirasinda ekran kararmasin
AD="$APP/AppDelegate.swift"
if [ -f "$AD" ] && ! grep -q isIdleTimerDisabled "$AD"; then
  perl -0pi -e 's/(didFinishLaunchingWithOptions[^{]*\{)/$1\n        UIApplication.shared.isIdleTimerDisabled = true/' "$AD"
fi

# Sadece iPhone (iPad ekran goruntusu gerekmesin), surum 1.0 (1)
PBX=ios/App/App.xcodeproj/project.pbxproj
sed -i '' 's/TARGETED_DEVICE_FAMILY = "1,2";/TARGETED_DEVICE_FAMILY = 1;/g' "$PBX"
sed -i '' 's/MARKETING_VERSION = [^;]*;/MARKETING_VERSION = 1.0;/g; s/CURRENT_PROJECT_VERSION = [^;]*;/CURRENT_PROJECT_VERSION = 1;/g' "$PBX"

# Uygulama ikonu
ICON="$APP/Assets.xcassets/AppIcon.appiconset"
mkdir -p "$ICON"
find "$ICON" -name '*.png' -delete
cp assets/icon-1024.png "$ICON/AppIcon-1024.png"
cat > "$ICON/Contents.json" <<'JSON'
{
  "images" : [ { "filename" : "AppIcon-1024.png", "idiom" : "universal", "platform" : "ios", "size" : "1024x1024" } ],
  "info" : { "author" : "xcode", "version" : 1 }
}
JSON

echo "5/5 Xcode aciliyor..."
npx cap sync ios
npx cap open ios
echo
echo "Hazir. Xcode'da: App hedefi > Signing & Capabilities > Team = kendi hesabin."
echo "Sonra ust menuden Product > Archive, ardindan Distribute App > App Store Connect."
