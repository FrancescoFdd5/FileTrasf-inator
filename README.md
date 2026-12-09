# FileTrasf-inator

[Italiano](README.it.md) · **English**

Copies files between your PC and network devices over **SCP on SSH**: IOS
images, configurations, licenses. To a single device or to a list of devices in
a queue, one after the other.

It is a desktop program with a graphical interface, written in Python and
shipped as a single Windows executable that needs no installation.

**[⬇ Download the latest version](https://github.com/FrancescoFdd5/FileTrasf-inator/releases/latest)**

---

## Contents

- [What it does](#what-it-does)
- [Download and launch](#download-and-launch)
- [Supported platforms](#supported-platforms)
- [How to use it](#how-to-use-it)
  - [The window and the fields](#the-window-and-the-fields)
  - [A single device](#a-single-device)
  - [Several devices in a queue](#several-devices-in-a-queue)
  - [Checksum verification](#checksum-verification)
  - [Profiles](#profiles)
  - [Language](#language)
- [What changes on the device](#what-changes-on-the-device)
- [Transfer speed](#transfer-speed)
- [Where profiles and logs are kept](#where-profiles-and-logs-are-kept)
- [Security](#security)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
  - [Running from source](#running-from-source)
  - [Tests](#tests)
  - [Building the executable](#building-the-executable)
  - [Architecture](#architecture)
  - [Repository layout](#repository-layout)
  - [New version](#new-version)
- [Documentation](#documentation)
- [Author](#author)

---

## What it does

- **SCP upload and download** to switches, routers, firewalls and Linux servers.
- **Two modes**: a single device, or a queue of devices sharing the same
  credentials and the same file.
- **Connection test** before touching anything: it opens the SSH session,
  enters enable mode, checks that the SCP server is running and, on Cisco IOS
  and IOS-XE, that AAA authorization is in place. At the end it lists the files
  on the device.
- **No change without confirmation**: if the SCP server or AAA authorization is
  missing, the program asks before configuring it. When the work is done it can
  remove what it added.
- **Free space check** before an upload, on the file system where the file will
  actually end up.
- **Checksum verification** (md5 or sha512) against the hash published by the
  vendor: on upload the device computes it, on download the program computes it
  on the saved copy.
- **Safe downloads**: the file is downloaded as `<name>.part` and gets its real
  name only once the transfer has succeeded, so an existing file with the same
  name survives an error.
- **Interrupted upload**: where the platform allows it, the program offers to
  delete the incomplete file from the device; elsewhere the log says which file
  to remove by hand.
- **Works with single-SSH-session devices** (Catalyst C1000, for example): the
  CLI session and the SCP session are never open at the same time.
- **Connection profiles**, so host and settings need not be typed every time.
  Passwords are never saved.
- **Log** on screen and to file, one file per day, never deleted by the program.
- **Italian or English**: it starts in the language of Windows, and the
  language can be changed.
- **Progress on the taskbar icon** in Windows: it fills up as the transfer
  goes, turns yellow if something needs checking and red if something failed.

---

## Download and launch

1. From the [Releases](https://github.com/FrancescoFdd5/FileTrasf-inator/releases)
   page, download `FileTrasf-inator-v<version>.exe`.
2. Double-click it.

It needs no installation, no administrator rights and no Python. It leaves
nothing on the PC apart from its own profiles, settings and logs.

The executable is not digitally signed: on first launch Windows SmartScreen may
show a warning. Every release lists the file's SHA256; to check that you have
exactly the published file:

```powershell
Get-FileHash .\FileTrasf-inator-v*.exe -Algorithm SHA256
```

### What the device needs

- reachable over SSH from the PC, on port 22
- a user with enough privileges, usually privilege 15

Nothing else needs preparing: on Cisco platforms the program checks by itself
whether the SCP server is running and offers to enable it.

---

## Supported platforms

The SCP transfer is the same on every platform. What changes is what the
program can do with the device's CLI:

| Device type | Platform | Enables the SCP server | AAA authorization | File list | Deletes incomplete file | Upload checksum | Proposed file systems |
|---|---|:---:|:---:|:---:|:---:|:---:|---|
| `cisco_ios` | Cisco IOS / IOS-XE | ✓ | ✓ | ✓ | ✓ | ✓ | `flash:` `bootflash:` `slot0:` `disk0:` `system:` |
| `cisco_xe` | Cisco IOS-XE | ✓ | ✓ | ✓ | ✓ | ✓ | `flash:` `bootflash:` `slot0:` `disk0:` `system:` |
| `cisco_nxos` | Cisco NX-OS | ✓ | — | ✓ | ✓ | ✓ | `bootflash:` `volatile:` `logflash:` |
| `cisco_asa` | Cisco ASA | ✓ | — | ✓ | ✓ | ✓ | `disk0:` `disk1:` `flash:` |
| `huawei` | Huawei VRP | — | — | ✓ | — | — | `flash:` `cfcard:` |
| `huawei_vrpv8` | Huawei VRP v8 | — | — | ✓ | — | — | `flash:` `cfcard:` |
| `hp_procurve` | HP ProCurve | — | — | ✓ | — | — | `flash:` `/` |
| `hp_comware` | HP Comware | — | — | ✓ | — | — | `flash:/` `cf:/` |
| `aruba_osswitch` | Aruba OS-Switch | — | — | ✓ | — | — | `flash:` `/` |
| `juniper_junos` | Juniper Junos | — | — | ✓ | — | — | `/var/tmp/` `/var/home/` `/config/` |
| `linux` | Linux | — | — | ✓ | ✓ | ✓ | `/tmp/` `/var/tmp/` `/home/` |
| `generic` | any SCP server | — | — | — | — | — | `flash:` `/tmp/` |

- On platforms without a ✓ in the "Enables the SCP server" column the program
  **sends no configuration command at all**: the SCP server must already be
  running. This is deliberate: sending an unverified command to a production
  device costs more than a skipped check.
- In `generic` mode there is no CLI session: only the SCP transfer, with no
  file list (the remote name is typed by hand).
- The Device type field also accepts the other
  [netmiko](https://github.com/ktbyers/netmiko/blob/develop/PLATFORMS.md) device
  types, but those not listed in the table are handled as `generic`.
- Checksum verification on **download** works on every platform, because the
  program computes the hash on the copy saved on the PC.

---

## How to use it

The full guide is in [GUIDE.txt](GUIDE.txt) ([GUIDA.txt](GUIDA.txt) in
Italian), the same text the program shows with the **Info** button.

### The window and the fields

- **Top**: credentials and settings, shared by both tabs.
- **Middle**: the *Single device* and *Multi-device* tabs.
- **Bottom**: the log, showing what the program is doing. The divider between
  tabs and log can be dragged with the mouse.

| Field | Meaning | Default |
|---|---|---|
| Profile | recalls a saved set of settings | — |
| Username | SSH user on the device | — |
| Password | its password, never saved to disk | — |
| Enable PW | enable password, if different from the login password | empty = login password |
| Device type | what kind of device it is, i.e. how the program must talk to it | `cisco_ios` |
| File system | where the files are on the device (required) | depends on the device type |
| SCP buffer | how many KB to send at a time, from 8 to 8192 | 128 |
| Timeout | seconds to wait before declaring the connection failed, from 5 to 300 | 30 |

The **i** buttons next to Device type and SCP buffer open detailed
explanations.

### A single device

1. Type the **Host** (DNS name or IP address) and press **Test connection**.
   The transfer section is enabled only after a successful test; changing a
   connection setting means testing again.
2. Choose **Upload** or **Download**.
   - *Upload*: "Local file" is the file on the PC; "Remote name" is what it
     will be called on the device (empty = same name). It can also point to
     another file system, for example `usbflash0:image.bin`.
   - *Download*: the device's file list is already there, just select a file
     ("Refresh list" reads it again). "Save to" is the folder on the PC.
3. Press **Start**. The bar shows the progress; **Cancel** stops everything,
   even when pressed before the actual transfer has started.

After the transfer the session stays open: several transfers can be done in a
row without testing again. **Disconnect** closes the session and puts back the
configuration that was changed.

### Several devices in a queue

1. List the hosts in the box on the left, one per line, or press
   **Import from file...**. **Clear** empties the list.
2. Choose the options:
   - *Enable the SCP server if missing* and *Apply AAA authorization if
     missing*: no confirmation windows appear in queue mode, these checkboxes
     **are** the answer. If they are unchecked, a device without SCP running is
     skipped with an error.
   - *Restore the configuration after the transfer*: removes from the device
     what the program added.
   - *Carry on with the other devices on error*: if unchecked, the first error
     stops the queue.
   - *Verify the checksum*: see the section below.
3. Choose Upload or Download, fill in the fields and press **Start queue**.
   **Stop** cancels the transfer in progress and skips the remaining devices.

The **Summary** shows one row per device:

| Status | Color | Meaning |
|---|---|---|
| OK | green | all good |
| WARNING | yellow | the file went through, but something is left to check: checksum not verified, configuration restore failed, or the device closed the session before confirming it had written the file |
| ERROR | red | it failed, with the reason next to it |

On download the files are saved as `<host>_<filename>`, so different devices do
not overwrite each other. If files with those names are already in the folder,
the program asks before starting whether to overwrite them.

#### Format of the host list file

Plain text, one host per line:

```text
# site A
10.0.0.1
10.0.0.2
sw-core-01.company.local

# site B
192.168.10.5
```

- empty lines and lines starting with `#` are ignored
- spaces at the start and end of a line are removed
- a repeated host is taken only once
- the **whole** line is read: a file with several columns will not work
- no user or password in the file: the fields at the top apply
- what is imported is added to the list already there

### Checksum verification

SCP reports transport errors, but not everything else: a file truncated by a
full flash, badly written or wrong to begin with reaches the end of the
transfer without anyone complaining, and the problem shows up at reload.

Checking **Verify the checksum** and pasting into the **Expected hash** field
the hash the vendor publishes next to the file (usually md5, sha512 if that is
what the vendor gives), the program checks at the end of the transfer that the
file is the right one. Paste the hash as it is: the program takes care of
spaces, line breaks and upper case.

- **On upload** the device computes the hash on the file it actually has:

  | Platform | Command |
  |---|---|
  | Cisco IOS / IOS-XE, ASA | `verify /md5 flash:image.bin <hash>` |
  | Cisco NX-OS | `show file bootflash:image.bin md5sum` |
  | Linux | `md5sum /tmp/image.bin` |

  On other platforms the checkbox cannot be used for an upload: the program
  says so before starting.
- **On download** the program computes the hash on the copy saved on the PC:
  that is the copy that will be used, and the one that matters.

The result goes on the status line: "Completed — md5 checksum OK", or in red
"Transferred, but the checksum does NOT match". If the verification could not
be done, or the device's answer cannot be understood, the program does not
pass it off as verified: the line starts with ⚠ and the icon turns yellow.

With the checkbox on and the field empty, or holding something that is not a
hash, the program says so and does not start: better to notice now than after
ten minutes of upload. Verification takes time, because the device has to read
the whole file back: for an image of a few hundred MB it can take minutes.

### Profiles

**Save** stores host, user, device type, file system, buffer and timeout. The
name is that of the profile chosen in the drop-down, or the host if none is
chosen; if the profile already exists, the program asks for confirmation before
overwriting it. Passwords are not saved: they must be typed again at every
launch. **Delete** removes the chosen profile, after a confirmation.

### Language

The program speaks Italian or English. Unless a language has been chosen by
hand, it starts in the language of Windows: Italian if Windows is in Italian,
English with any other language.

The **Language** drop-down at the bottom of the window, next to **Info**,
changes it: *Automatic* follows the language of Windows, *Italiano* and
*English* fix it. The choice is saved and takes effect the next time the
program starts. The guide also comes in both languages: **Info** shows the one
for the language in use.

---

## What changes on the device

On Cisco, and **only if the operator agrees**, the program can add the command
that turns on the SCP server:

| Platform | Command added | Restore command |
|---|---|---|
| Cisco IOS / IOS-XE | `ip scp server enable` | `no ip scp server enable` |
| Cisco NX-OS | `feature scp-server` | `no feature scp-server` |
| Cisco ASA | `ssh scopy enable` | `no ssh scopy enable` |

and, on IOS / IOS-XE only, the line `aaa authorization exec default local`,
which is the other requirement for SCP to work. `aaa new-model` is never
configured by the program: if it is missing, the log says what to type by hand.

- If the device rejects one of these commands (usually because the user lacks
  the privileges), the program writes it in the log and does not count it as
  applied.
- With restore on, only what was added is removed on disconnect: a line that
  was already there stays. If the restore fails, the log says what was left on
  the device.
- The program **never saves the configuration**: no `write memory`. What it
  adds lives until the device reboots.
- Closing the window during a transfer asks for confirmation; on exit the
  program cancels the transfer, restores the configuration and only then
  closes.

---

## Transfer speed

A very slow transfer is almost always down to the device's TCP/SSH window, not
to the program. The rule is: **SCP buffer <= switch window**. When in doubt,
128 KB is fine in most cases.

On the Cisco switch side:

```text
! IOS-XE 17.2.1 and later (C9200, C9300, ...): a single command
switch(config)# ip ssh bulk-mode 131072

! IOS-XE 16.6.1 - 17.2.0 and classic IOS 15.x: two paired commands
switch(config)# ip ssh window-size 65535
switch(config)# ip tcp window-size 65535

! to see the current configuration
switch# show run all | include tcp window
switch# show run all | include ssh window
switch# show run all | include ssh bulk
```

From IOS-XE 17.10.1 `ip ssh bulk-mode` is enabled by default at 128 KB. The
**i** button next to the SCP buffer field gives the same details.

---

## Where profiles and logs are kept

| What | Where |
|---|---|
| Downloaded files | the folder given in "Save to" |
| Profiles | `%USERPROFILE%\.filetrasf-inator\profili.json` |
| Log files | `%USERPROFILE%\.filetrasf-inator\log\filetrasf-inator-YYYYMMDD.log` |
| Chosen language | `%USERPROFILE%\.filetrasf-inator\impostazioni.json` |

There is one log file per day, and all sessions of the same day go into the
same file. The **Open log folder** button opens it directly. **Clear** empties
the on-screen log, not the file. Logs are never deleted by the program: they
are the record of what was done to the devices.

---

## Security

- **Passwords**: never saved, neither in profiles nor in logs. An automated
  test checks that the password never ends up in the log.
- **SSH host key**: the program accepts the device's key without verifying it
  (Paramiko's `AutoAddPolicy`). This is a design choice: it is meant for
  trusted management networks.
- **Authentication**: user and password only, no SSH keys.
- **Configuration**: no configuration command without confirmation, no
  `write memory`, configuration commands only on platforms where the syntax is
  certain.
- **Linux**: names and paths passed to the shell are quoted, so a file called
  `x;reboot` does not become a second command.

---

## Known limitations

- SSH on port 22 only.
- User and password authentication only.
- The device's host key is not verified.
- Automatic SCP server activation on Cisco only; on other platforms it must
  already be running.
- The SCP buffer does not tune itself: the operator chooses it.
- The executable is Windows only. From source the code avoids the
  Windows-specific parts (taskbar progress, opening the log folder), but it is
  tested on Windows only.

---

## Troubleshooting

| Message or symptom | Cause and fix |
|---|---|
| "Authentication failed" | wrong user or password, or the user is not allowed SSH access on the device |
| "Privilege denied" during the transfer | AAA authorization is missing: run the connection test again and accept when the program offers to fix it. The device refuses before receiving the file: nothing changes on board, and an existing file with that name stays as it was |
| The connection test times out | the device does not answer over SSH: check reachability, ACLs on the vty and that SSH is enabled. Raising the Timeout only helps with slow devices |
| Very slow transfer | the device's TCP/SSH window: see [Transfer speed](#transfer-speed) |
| Not enough space | delete something from the flash and try again |
| Transfer interrupted halfway | on download no truncated file is left on the PC; on upload the program offers to delete the incomplete file, or the log says which one to remove by hand |
| "The device refused to enable the SCP server" | usually the user lacks configuration privileges (privilege 15 is needed); the log shows the device's answer |
| "Completed without the device's final confirmation" | the device closed the session as soon as it received the last byte. The file is usually fine, but checksum verification is the way to be sure |
| "md5 checksum does NOT match" | the file on the device does not have the expected hash: transfer it again. First check that you pasted the hash of the right version |
| "verification result not recognized" | usually the device does not know the chosen algorithm: try again with md5 |
| The transfer section stays gray | it is enabled only after a successful connection test |

The log file is the first place to look when a transfer did not go as it
should.

---

## Development

Code comments and the developer notes ([LEGGIMI.txt](LEGGIMI.txt),
[CLAUDE.md](CLAUDE.md)) are in Italian.

### Running from source

Requirements:

- Windows with Python 3.10 or later
  ([python.org](https://www.python.org/downloads/), ticking "Add python.exe to
  PATH")
- the `netmiko`, `scp` and `paramiko` libraries: the tests pass with netmiko
  4.7.0, scp 0.15.0, paramiko 4.0.0

```powershell
git clone https://github.com/FrancescoFdd5/FileTrasf-inator.git
cd FileTrasf-inator
py -3 -m pip install netmiko==4.7.0 scp==0.15.0 paramiko==4.0.0
py -3 FileTrasf-inator.py
```

Alternatively, double-click `FileTrasf-inator.bat`, which finds Python,
installs the libraries only if they are missing and starts the program. Behind
a corporate proxy you may need `pip install --proxy http://proxy:port ...`.

### Tests

No test needs a network device:

```powershell
py -3 FileTrasf-inator.py --selftest
py -3 test-logica.py
py -3 test-gui.py
py -3 test-layout.py
py -3 test-scp.py
```

| Test | What it checks |
|---|---|
| `--selftest` | internal functions: parsing the `dir` output of the various devices, recognizing CLI rejections, checksum verification results, Windows reserved names, consistency of the command table, version shown in both guides, in LEGGIMI and in the launcher, CRLF line endings of the `.bat` files |
| `test-logica.py` | CLI logic on a simulated session, including a full queue with fake SCP worker and restore; that the password never ends up in the log; that every on-screen text has its English translation and no Italian sentence escapes `tr()` |
| `test-gui.py` | building the interface, links between the widgets of the two tabs, transfer flows with stand-ins, the window built in English with no Italian text left, the language drop-down |
| `test-layout.py` | window resizing and the draggable divider, in both languages |
| `test-scp.py` | real SCP transfers against a local test SSH server (`127.0.0.1`), including truncated and cancelled downloads and empty files |

`Esegui-test.bat` runs all five. `test-gui.py` and `test-layout.py` need a
graphical session (Tk). The four `test-*.py` take as argument the path of the
source to examine: you can break a copy on purpose and check that the suite
notices. When copying the source to another folder, copy `GUIDA.txt`,
`GUIDE.txt` and `scp.ico` next to it.

### Building the executable

Double-click `Crea-build.bat`, from the project's main folder. The script:

1. reads the version number from `version.txt`
2. checks that it matches `__version__` in `FileTrasf-inator.py`
3. checks that `GUIDA.txt`, `GUIDE.txt` and `scp.ico` are there
4. runs the five tests and stops if one fails
5. installs PyInstaller 6.22.0 if missing and prints the versions of the
   libraries that go into the exe
6. builds `build\FileTrasf-inator-v<version>.exe` with the guides and the icon
   inside, leaving out the libraries the program does not use (about 4 MB out
   of 20: the list and the reasons are commented in the script)

PyInstaller's working files go to `%TEMP%` and are removed after the build.
The script refuses to run from a copy inside `build\` or
`archivio_versioni\`. Executables are not kept in the repository: they are
published under [Releases](https://github.com/FrancescoFdd5/FileTrasf-inator/releases),
with the SHA256 in the notes.

### Architecture

The program is a single source file, `FileTrasf-inator.py`:

- **Netmiko** handles the CLI session: connection test, enable, checking and
  enabling the SCP server, AAA check, file list, configuration restore,
  checksum verification.
- **Paramiko + scp** handle the bare transfer, with no interactive shell, on a
  single SSH channel.
- The two sessions are **never open at the same time**: the CLI is closed
  before the SCP session is opened and reopened right after. That is what makes
  the program work with single-session devices.
- Per-platform commands live in a single table, `DEVICE_COMMANDS`: where the
  syntax is not certain the entry stays empty and the program sends nothing.
- All communication from the worker threads to the interface goes through a
  queue bridge (`UIBridge`): no Tk widget is touched outside the main thread.
- Every SSH session the program opens, the program closes, even when something
  goes wrong: on a single-session device a dangling SSH session would take the
  only vty.
- On-screen texts go through `tr()`, which looks them up in the `INGLESE`
  dictionary: the key is the Italian sentence, so the code still reads as
  before. The language is decided once, at startup.

The details and the reasons behind the less obvious choices are in
[LEGGIMI.txt](LEGGIMI.txt).

### Repository layout

| File | Content |
|---|---|
| `FileTrasf-inator.py` | the program |
| `FileTrasf-inator.bat` | launch from source |
| `GUIDA.txt` | user guide in Italian, built into the exe and shown by the Info button |
| `GUIDE.txt` | the same guide in English, built into the exe |
| `LEGGIMI.txt` | project notes: tests, build, technical choices |
| `scp.ico` | icon of the exe and of the windows (seven sizes, from 16 to 256 px) |
| `version.txt` | current version number |
| `Esegui-test.bat` | runs the five tests |
| `Crea-build.bat` | builds the executable |
| `test-*.py` | tests |
| `CLAUDE.md` | working rules for changing the code with Claude Code |
| `README.md`, `README.it.md` | this page, in English and in Italian |

### New version

The version number is written in six places: `version.txt`, the `__version__`
line of the source, the header of `GUIDA.txt`, `GUIDE.txt` and `LEGGIMI.txt`,
and the title of `FileTrasf-inator.bat`. `Crea-build.bat` stops if the first two
differ and the selftest fails if any of the other four falls behind. The full
procedure is in the NUOVA VERSIONE section of [LEGGIMI.txt](LEGGIMI.txt).

---

## Documentation

- [GUIDE.txt](GUIDE.txt): user guide, the same as the Info button.
- [GUIDA.txt](GUIDA.txt): the user guide in Italian.
- [LEGGIMI.txt](LEGGIMI.txt): project notes for whoever changes the code (Italian).
- [CLAUDE.md](CLAUDE.md): working rules for changes made with Claude Code (Italian).

---

## Author

**Console di Spilamberto**
