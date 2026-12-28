# Homebrew tap

Homebrew packages for [Equicord](https://github.com/Equicord) and [Nuvio](https://nuvio.tv) on macOS.

| Package | Description |
| --- | --- |
| `discord+equicord` | Discord with Equicord installed. |
| `equilotl-cli` | Command-line installer for Equicord. Installed automatically with the cask. |
| `nuvio` | Nuvio media client (beta). |

## Install

To install Discord with Equicord:

```sh
brew install --cask kingdave100/tap/discord+equicord
```

The cask conflicts with the standard `discord` cask. If you already have it installed, uninstall it first with `brew uninstall --cask discord`.

To install only the command-line tool:

```sh
brew install kingdave100/tap/equilotl-cli
```

To install Nuvio:

```sh
brew install --cask kingdave100/tap/nuvio
```

Nuvio is not notarised by its developer, so the cask removes the macOS quarantine flag to let it open. If you already installed Nuvio by hand, add `--force` to replace that copy; your settings are kept.

Homebrew documentation: [docs.brew.sh](https://docs.brew.sh).
