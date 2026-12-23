# Glowforge Pro without Glowforge

How to keep a Glowforge Pro usable if Glowforge's cloud service goes away. The stock machine has no
local mode: its app and job preparation run on Glowforge's servers, so without them the hardware
works but takes no jobs.

**Status:** a contingency plan. The machine runs factory firmware, and nothing here has been tried
on it. What follows about ForgeFIRM comes from its documentation (commit `05b038b`) and its v0.0.14
release, not from testing.

## The way out: ForgeFIRM

[ForgeFIRM](https://github.com/openglow-org/forgefirm) is open-source replacement firmware for the
stock Glowforge Basic, Plus and Pro control board. It serves a web control panel from the machine
and accepts jobs over the network from Grbl senders such as LightBurn (TCP port 23). It isn't
affiliated with Glowforge.

It suits this purpose because the whole path works without Glowforge:

- The installer can run from local files, with no download.
- It archives the factory firmware to the machine's own `/data` partition before writing anything,
  and the factory firmware can be restored from there with no account.
- Cutting uses no Glowforge service. Only cloud mode (off by default) and the `gfcloud` homing
  method do; `manual` homing against the gantry stops replaces the latter.

What it costs, as of v0.0.14:

- **It is a beta**, as is every release below 0.1.0. Its own safety page says that use "could
  seriously maim or kill you or others".
- **The Pro is the least-measured model.** Its speed and power scale is an estimate, its
  thermoelectric cooler thresholds are chosen rather than measured, and the 8 MP camera path has
  not run on a factory 8 MP machine. The docs don't mention the passthrough slot.
- **Coolant flow is not verified**, only coolant temperature. Watch the machine while it cuts.
- **Focus follows the Z height in the job.** The docs describe no automatic measurement of the
  material.

## Prepare while the service still works

1. **Cut the gantry stops.** Two stops in 6 mm (0.25") acrylic and one spacer in 3 mm or 6 mm, from
   the [gantry stops page](https://docs.forgefirm.org/install/gantry-stops/). Manual homing needs
   them, and a machine with no service and no ForgeFIRM can't cut them.
2. **Get console access.** The install runs over the control board's serial console. Boards made
   before early 2018 may have a Micro-USB port; the others need the
   [OpenGlow adapter](https://docs.forgefirm.org/install/serial-access/openglow-adapter/) or a
   soldered 1.8 V FTDI cable.

   > **1.8 V only.** A 3.3 V or 5 V adapter permanently destroys the control board.

3. **Test the console.** Log in as `root` with no password, at 115200 8N1. Logging in changes
   nothing, and it proves the one step that everything else depends on.
4. **Write down material settings.** The app's presets go away with the service, and its Pro power
   and speed numbers have no measured equivalent in ForgeFIRM.
5. **Keep an offline copy** of the [materials below](#materials-not-in-this-repository). Refresh it
   when a newer release is worth trusting, and update the hashes here with it.

A factory update could close the console route, so steps 2 and 3 are worth repeating after one.

## If the service goes away

Read ForgeFIRM's [safety](https://docs.forgefirm.org/safety/) and
[install](https://docs.forgefirm.org/install/install/) pages first; they are the authority on the
procedure, and the offline documentation copy holds both.

1. [Verify the offline copy](#verifying-a-copy) and fit the gantry stops.
2. Put the machine on a 2.4 GHz network. If it isn't on one already, the factory firmware can join
   from the console, with no account:

   ```sh
   PYTHONPATH=/glowforge/python python -m glowforge.devicesetup.wifi_creds 'Network name' 'passphrase'
   ```

3. Copy `install-forgefirm.sh` and `forgefirm.fw` to `/data`. The network needs no internet access:
   run `python3 -m http.server` in the folder that holds them, then at the console:

   ```sh
   cd /data
   curl -fO http://<computer-ip>:8000/install-forgefirm.sh
   curl -fO http://<computer-ip>:8000/forgefirm.fw
   ```

   This transfer is our suggestion, not part of ForgeFIRM's documentation.

4. Install:

   ```sh
   sh /data/install-forgefirm.sh /data/forgefirm.fw
   ```

   It prints its release key before writing anything. Continue only if the key matches the one
   [below](#verifying-a-copy).

5. Open `https://<machine-ip>/`, complete the setup, and set `homing_mode` to `manual`.

If it doesn't start, or the factory firmware is wanted back, see
[recovery](https://docs.forgefirm.org/install/recovery/) and
[factory restore](https://docs.forgefirm.org/install/factory-restore/). Both work from what is
already on the machine.

## Materials not in this repository

This repository holds no firmware. These are the files to keep a copy of, from the
[v0.0.14 release](https://github.com/openglow-org/forgefirm/releases/tag/v0.0.14) (2026-12-22)
unless noted, with their SHA-256:

- **`forgefirm.fw`** (37.5 MB), the signed firmware image:
  `0b105cf23b4ccd9dbafd928c5f23cd0cfbeb9af7fc6998d9953e84893db660b2`
- **`install-forgefirm.sh`**, the installer. It accepts only its own release's `forgefirm.fw`:
  `3e0801092515e9aa40608c0108b25d3f7da8da5bd1eb36685dd1bb35e51db109`
- **`forgefirm-source-v0.0.14.tar.gz`** (390 MB), the release's source. Installing doesn't need it;
  it is what a fix would start from if the project disappeared too:
  `63310e827b96547f85dc83557b0adf9e30b2d7c1b180925c6643859e9e9a5299`
- **`sha256sums.txt`** and **`sha256sums.txt.sig`**, the release's signed checksums, and
  **`allowed_signers`**, the key that signs them, from the ForgeFIRM repository at tag `v0.0.14`.
- **The documentation**, from
  [openglow-org/forgefirm-docs](https://github.com/openglow-org/forgefirm-docs) at commit
  `05b038baf0c8c1bdb633b0218e4283dbf0db0045`. It includes the gantry stop drawings.

### Verifying a copy

In the folder that holds the files:

```sh
ssh-keygen -Y verify -f allowed_signers -I forgefirm-sums -n forgefirm-sums \
  -s sha256sums.txt.sig < sha256sums.txt
shasum -a 256 --ignore-missing -c sha256sums.txt
```

The signing key comes from the same GitHub project as the files, so this catches a damaged or
altered copy but not a compromise of the project itself. The hashes above are an independent record
of what was published when these notes were written.

The installer checks the firmware's signature against this release key, which it prints as it
starts:

```text
7c7c3f37 91ffe6db 81c63441 4b6fabed 1465fb29 25b6b163 b21d38cb fb859175
```
