# MusiKata's cask in its tap, MojoKata/homebrew-musikata (A6.5.2). MusiKata's scripts/publish.sh
# cask writes it from packaging/homebrew/musikata.rb, setting only the version and the SHA-256s.
cask "musikata" do
  arch arm: "arm64", intel: "x86_64"

  version "0.0.0"
  sha256 arm:   "0000000000000000000000000000000000000000000000000000000000000000",
         intel: "0000000000000000000000000000000000000000000000000000000000000000"

  url "https://github.com/MojoKata/MusiKata/releases/download/v#{version}/MusiKata-#{version}-#{arch}.dmg"
  name "MusiKata"
  desc "Music player and organizer"
  homepage "https://github.com/MojoKata/MusiKata"

  depends_on macos: :sonoma

  app "MusiKata.app"

  zap trash: [
    "~/Library/Application Support/MusiKata",
    "~/Library/Caches/MusiKata",
    "~/Library/Logs/MusiKata",
  ]

  caveats <<~EOS
    MusiKata isn't notarized by Apple yet, so macOS blocks its first start.
    To allow it, run this once after installing or upgrading:
      xattr -dr com.apple.quarantine "#{appdir}/MusiKata.app"
    Or open it, then System Settings › Privacy & Security › Open Anyway.
  EOS
end
