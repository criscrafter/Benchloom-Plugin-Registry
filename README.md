# Benchloom Plugin Registry

The online plugin list for [Benchloom](https://github.com/criscrafter/benchloom):
what you see under **Plugins → Browse online** in the app.

`index.json` lists the plugins. Each plugin version is a .zip attached to a
[release](../../releases) here, and its entry holds the file's SHA-256 checksum:
Benchloom installs a plugin only when the download has exactly that checksum, so
a listed version never changes.

Plugins are Python code written by their authors. Every listed version was read
by a maintainer before it was listed, but that is a check, not a guarantee.
Install plugins from people you trust.

## Sharing your plugin

In Benchloom (0.3.0 or newer), open **Plugins**, select your plugin and choose
**Share → Submit to the online list**. Benchloom saves the plugin as a .zip and
opens the [submission form](../../issues/new?template=plugin-submission.yml)
in your browser, already filled in. Drag the .zip into the form, say which
instruments you tried it with, and press **Create**. You need a free GitHub
account.

On the command line, `benchloom plugins submit <plugin-id>` does the same and
prints the form's address.

What happens next:

1. An automatic check comments within a minute or two: it unpacks the .zip,
   reads `plugin.toml` and lists the files. If something is wrong, it says so;
   edit the issue and it checks again.
2. A maintainer reads the code. Questions come as comments on the issue.
3. Once it is approved, the plugin is in **Browse online** and the issue is closed.

**A newer version:** submit it the same way, with a higher version number in
`plugin.toml`. Updates from someone other than the first submitter are marked
for the maintainer, and are approved only when the first author agrees.

**Just giving a plugin to a colleague?** **Share → Save as .zip** makes the
file; they install it with **Install from .zip**. No registry needed.

## For maintainers

- Read the code of the .zip linked in the issue. The check comment shows its
  files and SHA-256.
- To publish, comment `/approve <first 12 characters of the checksum>`, as the
  check comment shows. The checksum ties the approval to the file you read: if
  the submitter edits the issue afterwards, a new check runs and the old
  checksum no longer works.
- The `approve` workflow uploads the .zip as release `<id>-v<version>`, adds the
  entry to `index.json`, commits it and closes the issue.

Neither workflow runs plugin code: they only unpack the .zip and read
`plugin.toml` with Benchloom's own installer checks (`tools/registry.py`).

## Your own list

A company can keep its own list in the same format: set `plugin_index` in
`~/.benchloom/config.json` to its https:// address or to a file path.
