cask "nuvio" do
  arch arm: "arm64", intel: "x86_64"

  version "0.1.45-beta"
  sha256 arm:   "6348276e2c3e82c3c893469f8aa75342cbd0845e26829f22694996003dc30226",
         intel: "abe8ee0f0b33ef693b2743758cbdd7d3c1345e4dba33836d3c7d06a77e5c9858"

  url "https://github.com/NuvioMedia/NuvioDesktop/releases/download/#{version}/Nuvio-macOS-#{arch}-#{version}.dmg"
  name "Nuvio"
  desc "Media client for browsing, collecting, downloading and streaming"
  homepage "https://nuvio.tv/"

  # Upstream tags carry an `-alpha` or `-beta` suffix that is part of the
  # download URL, so it has to be kept in the version.
  livecheck do
    url :url
    regex(/^v?(\d+(?:\.\d+)+(?:-[a-z0-9.]+)?)$/i)
    strategy :github_latest
  end

  depends_on macos: :monterey

  app "Nuvio.app"

  # Upstream only ad-hoc signs the app and does not notarise it, so Gatekeeper
  # refuses to open it while it is quarantined.
  postflight_steps do
    run "/usr/bin/xattr",
        args: ["-dr", "com.apple.quarantine", "{{appdir}}/Nuvio.app"]
  end

  uninstall quit: "com.nuvio.media.desktop"

  zap trash: [
    "~/Library/Application Support/Nuvio",
    "~/Library/Caches/com.nuvio.media.desktop",
    "~/Library/Caches/Nuvio",
    "~/Library/HTTPStorages/com.nuvio.media.desktop",
    "~/Library/Preferences/com.nuvio.media.desktop.plist",
    "~/Library/WebKit/com.nuvio.media.desktop",
  ]
end
