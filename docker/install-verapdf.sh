#!/bin/sh
# Install veraPDF (the PDF/A validator) into $1 (default /opt/verapdf) and put `verapdf` on the PATH.
# The download is checked against a pinned SHA-256. Needs Java, curl and unzip.
set -eu
dest="${1:-/opt/verapdf}"
version=1.30.4
sum=04415ef3f149526a3048b9889723e81320ddf013bd891bcc7f0f297f3eadcc23
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl -fsSL -o "$work/installer.zip" \
  "https://software.verapdf.org/releases/1.30/verapdf-greenfield-${version}-installer.zip"
echo "${sum}  $work/installer.zip" | sha256sum -c -
unzip -q "$work/installer.zip" -d "$work"
cat > "$work/auto.xml" <<XML
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<AutomatedInstallation langpack="eng">
<com.izforge.izpack.panels.htmlhello.HTMLHelloPanel id="welcome"/>
<com.izforge.izpack.panels.target.TargetPanel id="install_dir"><installpath>${dest}</installpath></com.izforge.izpack.panels.target.TargetPanel>
<com.izforge.izpack.panels.packs.PacksPanel id="sdk_pack_select"><pack index="0" name="veraPDF Runtime" selected="true"/><pack index="1" name="veraPDF Mac and *nix Scripts" selected="true"/><pack index="2" name="veraPDF Validation model" selected="true"/><pack index="3" name="veraPDF Documentation" selected="false"/><pack index="4" name="veraPDF Sample Plugins" selected="false"/></com.izforge.izpack.panels.packs.PacksPanel>
<com.izforge.izpack.panels.install.InstallPanel id="install"/>
<com.izforge.izpack.panels.finish.FinishPanel id="finish"/>
</AutomatedInstallation>
XML
java -Djava.awt.headless=true -jar "$work/verapdf-greenfield-${version}/verapdf-izpack-installer-${version}.jar" "$work/auto.xml"
ln -sf "${dest}/verapdf" /usr/local/bin/verapdf
verapdf --version
