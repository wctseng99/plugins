# plugins

Claude Code plugins by [wctseng99](https://github.com/wctseng99). Each plugin is a standalone directory at the repository root with its own `.claude-plugin/plugin.json` manifest.

## Plugins

| `name` | Plugin | Description |
|:-------|:-------|:------------|
| `seatmate` | [Seatmate](seatmate/) | A companion for meetings, seminars, lectures and talks: while the speaker is still talking, ask Claude about what is being said. It records on your Mac, shows live captions, and writes a transcript and a summary. Apple silicon only. |

## Install

In Claude Code:

```
/plugin marketplace add wctseng99/plugins
/plugin install <name>@plugins
```

To update a plugin later:

```bash
claude plugin marketplace update plugins
claude plugin update <name>@plugins
```

Or turn on auto-update: run `/plugin`, open the **Marketplaces** tab, select `plugins` and choose **Enable auto-update**.

## Repository structure

The root `.claude-plugin/marketplace.json` lists all plugins, and each plugin has its own manifest:

```
plugins/
├── .claude-plugin/
│   └── marketplace.json       # Marketplace manifest (lists all plugins)
├── plugin-name/
│   ├── .claude-plugin/
│   │   └── plugin.json        # Per-plugin manifest (name, version, description)
│   ├── skills/                # Agent skills (SKILL.md with frontmatter)
│   ├── commands/              # Slash commands
│   ├── hooks/hooks.json       # Hooks
│   ├── README.md
│   ├── CHANGELOG.md
│   └── LICENSE
└── ...
```

## Contributing

1. Add a folder at the root, laid out as above, with `name`, `version` and `description` in its `plugin.json`.
2. List the plugin in `.claude-plugin/marketplace.json` (`name`, `source` and `description`; no `version`), in the table above, and in `.github/CODEOWNERS`.
3. Run `python3 scripts/validate.py` and `claude plugin validate .`, then open a pull request. The [validate](.github/workflows/validate.yml) workflow runs both checks again, and the plugin's owners review the rest.

To release a new version, bump `version` in the plugin's `plugin.json`. Installed copies update only when the version changes.

## License

[MIT](LICENSE)
