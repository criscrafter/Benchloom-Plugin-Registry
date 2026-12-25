"""Checks plugin submissions and lists approved ones. Run by the workflows in
.github/workflows; never run a submitted plugin's code here.

    python tools/registry.py check      # on a new or edited submission issue
    python tools/registry.py approve    # on a maintainer's "/approve <checksum>" comment

Both read the issue from the environment: ISSUE_NUMBER, ISSUE_BODY, ISSUE_AUTHOR,
and for approve COMMENT_BODY and COMMENT_AUTHOR. GH_TOKEN and GITHUB_REPOSITORY
are set by GitHub Actions. The plugin's .zip is only unpacked and its plugin.toml
read (benchloom.plugin_install.peek); its Python files are never imported.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from benchloom import plugin_index, plugin_install
from benchloom.plugin import BUILTIN_PLUGIN_DIR, PluginError, read_manifest

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "index.json"
MAX_BYTES = 25 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024  # all files in the .zip together, unpacked
MARKER = re.compile(r"<!-- registry-check (\{.*?\}) -->")
ATTACHMENT = re.compile(
    r"https://github\.com/(?:user-attachments/files|[\w.-]+/[\w.-]+/files)/\d+/[^\s)\]]+\.zip")
# as the plugin creator allows: the id becomes part of device ids ("acme.ps3005")
# and of a Python module name, so no "." or "-"
PLUGIN_ID = re.compile(r"[a-z][a-z0-9_]{0,63}")
HARDWARE_LOG = "hardware-log.jsonl"  # the plugin creator's log of tries on instruments
VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,31}")


# --- the issue -------------------------------------------------------------------
def form_fields(body: str) -> dict[str, str]:
    """An issue form's answers by heading: "### Plugin file" -> "plugin file"."""
    fields, name, lines = {}, None, []
    for line in body.replace("\r\n", "\n").split("\n"):
        heading = re.match(r"^### (.+?)\s*$", line)
        if heading:
            if name:
                fields[name] = "\n".join(lines).strip()
            name, lines = heading.group(1).strip().lower(), []
        else:
            lines.append(line)
    if name:
        fields[name] = "\n".join(lines).strip()
    return {k: ("" if v == "_No response_" else v) for k, v in fields.items()}


def attachment(fields: dict[str, str]) -> str:
    links = ATTACHMENT.findall(fields.get("plugin file", ""))
    if len(links) != 1:
        raise PluginError("attach exactly one .zip in the Plugin file box "
                          f"(found {len(links)}); drag the file in, don't paste a link")
    return links[0]


def download(url: str, folder: Path) -> Path:
    request = urllib.request.Request(url, headers={"User-Agent": "Benchloom-Plugin-Registry"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise PluginError("the .zip is larger than 25 MB")
    path = folder / re.sub(r"[^\w.-]", "_", url.rsplit("/", 1)[-1])
    path.write_bytes(data)
    return path


def archive_name(plugin_id: str, version: str) -> str:
    """``<id>-<version>.zip``, as Benchloom names a shared plugin (written out here:
    Benchloom 0.2.2 has no plugin_install.archive_name)."""
    return re.sub(r"[^\w.-]", "_", f"{plugin_id}-{version}") + ".zip"


def md(text: str) -> str:
    """Text from a submission, safe inside a comment: no code spans, tables or
    @mentions broken out of."""
    return (str(text).replace("`", "'").replace("|", "\\|").replace("@", "@​")
            .replace("<", "&lt;").replace("\n", " "))


# --- the list ----------------------------------------------------------------------
def load_index() -> dict:
    return json.loads(INDEX.read_text(encoding="utf-8"))


def built_in_ids() -> set[str]:
    ids = set()
    for folder in BUILTIN_PLUGIN_DIR.iterdir():
        if (folder / "plugin.toml").is_file():
            try:
                ids.add(read_manifest(folder).id)
            except PluginError:
                pass
    return ids


def examine(body: str, author: str, folder: Path) -> tuple[dict, list[str], list[str], Path]:
    """Download and look at a submission. Returns (facts, problems, warnings, zip)."""
    fields = form_fields(body)
    problems, warnings = [], []
    archive = download(attachment(fields), folder)
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive) as zf:
        files = [(i.filename, i.file_size) for i in zf.infolist() if not i.is_dir()]
    if sum(size for _name, size in files) > MAX_UNPACKED:
        raise PluginError(f"the .zip unpacks to more than {MAX_UNPACKED // (1024 * 1024)} MB")
    info = plugin_install.peek(archive)
    facts = {"sha256": sha, "id": info.id, "version": info.version, "name": info.name,
             "devices": [d.name for d in info.devices], "files": files,
             "author": author, "file": archive.name}

    if not PLUGIN_ID.fullmatch(info.id):
        problems.append(f"the plugin id `{info.id}` must be lower-case letters, digits "
                        "and `_`, starting with a letter")
    if any(name.rsplit("/", 1)[-1] == HARDWARE_LOG for name, _size in files):
        problems.append(f"the .zip holds `{HARDWARE_LOG}`, the plugin creator's log: it has "
                        "your instruments' serial numbers and connections. Leave it out "
                        "(Share → Submit to the online list does) and attach the .zip again")
    if not VERSION.fullmatch(info.version):
        problems.append(f"the version `{info.version}` must start with a digit, like 1.0.0")
    for key in ("plugin id", "version"):
        said = fields.get(key, "").strip()
        if said and said != facts[key.split()[-1]]:
            problems.append(f"the form says {key} `{said}`, plugin.toml says "
                            f"`{facts[key.split()[-1]]}`")
    if not fields.get("licence", "").strip():
        problems.append("say which licence the plugin is under")
    if info.id in built_in_ids():
        problems.append(f"`{info.id}` is the id of a plugin built into Benchloom; "
                        "choose another id")

    listed = [e for e in load_index()["plugins"] if e.get("id") == info.id]
    if listed:
        old = listed[0]
        if plugin_index.version_key(info.version) <= plugin_index.version_key(old["version"]):
            problems.append(f"version {old['version']} is listed already; a new version "
                            "needs a higher number")
        if old.get("submitter") and old["submitter"].lower() != author.lower():
            warnings.append(f"**This updates a plugin first submitted by @{old['submitter']}, "
                            f"but comes from @{author}.** Approve only if "
                            f"@{old['submitter']} agrees.")
        else:
            warnings.append(f"Update of version {old['version']}, from the same person.")
    else:
        warnings.append("A new plugin, not listed before.")
    return facts, problems, warnings, archive


# --- GitHub ------------------------------------------------------------------------
def gh(*args: str, **kwargs) -> str:
    return subprocess.run(["gh", *args], check=True, text=True, capture_output=True,
                          **kwargs).stdout


def comment(number: str, text: str) -> None:
    gh("issue", "comment", number, "--body-file", "-", input=text)


def last_check(number: str) -> dict | None:
    """What the newest check comment on the issue found."""
    repo = os.environ["GITHUB_REPOSITORY"]
    data = json.loads(gh("api", "--paginate", "--slurp",
                         f"repos/{repo}/issues/{number}/comments"))
    found = None
    for page in data:
        for c in page:
            if c["user"]["login"] == "github-actions[bot]":
                match = MARKER.search(c["body"])
                if match:
                    found = json.loads(match.group(1))
    return found


def published_sha(tag: str, name: str) -> str | None:
    """The checksum of the .zip in the release ``tag``: "" if the release has no such
    file, None if there is no release."""
    try:
        assets = json.loads(gh("release", "view", tag, "--json", "assets"))["assets"]
    except subprocess.CalledProcessError as exc:
        if "release not found" in (exc.stderr or ""):
            return None
        raise
    if name not in [a["name"] for a in assets]:
        return ""
    with tempfile.TemporaryDirectory() as tmp:
        gh("release", "download", tag, "--pattern", name, "--dir", tmp)
        return hashlib.sha256((Path(tmp) / name).read_bytes()).hexdigest()


# --- the commands ----------------------------------------------------------------------
def check() -> int:
    number, author = os.environ["ISSUE_NUMBER"], os.environ["ISSUE_AUTHOR"]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            facts, problems, warnings, _ = examine(os.environ["ISSUE_BODY"], author, Path(tmp))
        except (PluginError, OSError, zipfile.BadZipFile, ValueError) as exc:
            comment(number, "### Automatic check: not ready\n\n"
                            f"- {exc}\n\nEdit the issue to fix it; the check runs again.\n\n"
                            '<!-- registry-check {"ok": false} -->')
            return 0
    ok = not problems
    files = "\n".join(f"| `{md(name)}` | {size:,} |" for name, size in facts["files"])
    devices = ", ".join(md(d) for d in facts["devices"]) or "(none)"
    lines = [f"### Automatic check: {'ready for review' if ok else 'not ready'}", "",
             f"**{md(facts['name'])}** {md(facts['version'])} (`{md(facts['id'])}`): "
             f"{devices}", ""]
    lines += [f"- ❌ {p}" for p in problems] + [f"- {w}" for w in warnings]
    lines += ["", "<details><summary>Files in the .zip</summary>", "",
              "| File | Bytes |", "|---|---|", files, "", "</details>", "",
              f"SHA-256: `{facts['sha256']}`"]
    if ok:
        lines += ["", "A maintainer reads the code and, if it is fine, comments:", "",
                  f"    /approve {facts['sha256'][:12]}", "",
                  "That publishes exactly this file. If the issue is edited, the check "
                  "runs again and a new checksum is needed."]
    else:
        lines += ["", "Edit the issue to fix this; the check runs again."]
    marker = {"ok": ok, "sha256": facts["sha256"], "id": facts["id"],
              "version": facts["version"]}
    lines += ["", f"<!-- registry-check {json.dumps(marker)} -->"]
    comment(number, "\n".join(lines))
    return 0


def approve() -> int:
    number = os.environ["ISSUE_NUMBER"]
    author = os.environ["ISSUE_AUTHOR"]
    words = os.environ["COMMENT_BODY"].split()
    approved = words[1].lower() if len(words) > 1 else ""
    checked = last_check(number)
    if not checked or not checked.get("ok"):
        comment(number, "Not published: the newest automatic check did not pass.")
        return 1
    if len(approved) < 12 or not checked["sha256"].startswith(approved):
        comment(number, "Not published: `/approve` needs the checksum from the newest "
                        f"check, `/approve {checked['sha256'][:12]}`.")
        return 1
    fields = form_fields(os.environ["ISSUE_BODY"])
    with tempfile.TemporaryDirectory() as tmp:
        facts, problems, _, archive = examine(os.environ["ISSUE_BODY"], author, Path(tmp))
        if problems or facts["sha256"] != checked["sha256"]:
            comment(number, "Not published: the attached file is no longer the one that "
                            "was checked. Wait for the new check.")
            return 1
        tag = f"{facts['id']}-v{facts['version']}"
        name = archive_name(facts["id"], facts["version"])
        asset = archive.rename(archive.with_name(name))
        repo = os.environ["GITHUB_REPOSITORY"]
        # an approval that failed after this step leaves its release behind; the next
        # one goes on with it, if it holds exactly the approved file
        existing = published_sha(tag, name)
        if existing is None:
            gh("release", "create", tag, str(asset),
               "--title", f"{facts['name']} {facts['version']}",
               "--notes", f"Submitted by @{author} in #{number}.")
        elif existing != facts["sha256"]:
            comment(number, f"Not published: the release `{tag}` exists already, without "
                            "the approved file. Delete that release, then approve again.")
            return 1
        url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
        entry = plugin_index.make_entry(asset, url)
    # make_entry puts the Benchloom version installed here as the oldest one the
    # plugin works with; every Benchloom that reads this list can use it, so none
    entry.update(benchloom="",
                 author=fields.get("author", "").strip() or author,
                 license=fields.get("licence", "").strip(),
                 homepage=fields.get("homepage", "").strip()
                 or f"https://github.com/{repo}/issues/{number}",
                 submitter=author, issue=int(number))
    index = load_index()
    index["plugins"] = sorted([e for e in index["plugins"] if e.get("id") != entry["id"]]
                              + [entry], key=lambda e: e["id"])
    INDEX.write_text(json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    subprocess.run(["git", "add", "index.json"], check=True, cwd=ROOT)
    subprocess.run(["git", "commit", "-m", f"List {entry['name']} {entry['version']} (#{number})"],
                   check=True, cwd=ROOT)
    subprocess.run(["git", "push"], check=True, cwd=ROOT)
    comment(number, f"Published: **{md(entry['name'])}** {md(entry['version'])} is in the online "
                    "list now (Plugins → Browse online). Thank you!")
    gh("issue", "close", number)
    return 0


if __name__ == "__main__":
    sys.exit({"check": check, "approve": approve}[sys.argv[1]]())
