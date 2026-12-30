# Kindi Commander

An independent Ubuntu desktop app for managing multiple local [Kindi](https://github.com/ahtx/kindi)
inference containers. Use it to see GPU usage and manage separate instances, ports, model folders,
logs, upgrades, and backups. Older NVIDIA cards can be useful when the selected upstream model
supports them; Commander does not guarantee that a model fits a particular GPU.

## What you can do

- Run multiple Kindi instances with separate model folders, ports and GPU assignments.
- Monitor VRAM, temperature, load and the context window each model actually received.
- Set startup policies, check for upgrades and manage local or mounted NAS backups.

![Kindi Commander dashboard with sample data](https://github.com/DGElkton/kindi-commander/releases/download/v0.2.0-beta3/dashboard.png)

## Planner and model selection in 0.3.0 beta 3

**New instance** creates a Commander-managed Docker container. The list starts with 10 model IDs from the Kindi 1.3.5 CUDA catalog. Each time the dialog opens it also checks the stable upstream catalog and asks the locally tagged CUDA image for its model list. It reads literal model names from the release source as text. No upstream Python is imported. Discovery can miss entries when upstream changes its format, the network is offline, or Docker is unavailable. For models beyond the original three Bonsai IDs, installation checks the pulled image's catalog before creating a data directory. A catalog entry does not guarantee hardware compatibility.

**Planner** opens from the menu or New instance. Choose Refresh image if no CUDA image is present or your local image is old. This pulls the current CUDA tag without replacing running containers. Reopen the window to refresh its model list. All GPU numbers refer to this computer.

1. On **Group and ports**, choose a new group name, parent directory, initial port and optional router port. Set the router to 0 to disable it. The first port is a starting point. Kindi can reserve or skip ports, so read the result.
2. Under **Models and GPUs**, Automatic asks Kindi for recommendations. Pick a model and click Add to models for each desired server, or enter IDs such as `9b,2b`. Leave the list empty to let Kindi suggest a setup. Explicit GPU numbers override Kindi's busy-card filter. Click Proposals and enter the number you want.
3. For Placement, select one or more GPU rows and click Add server. For example `27b:0,1` requests a single model split across two cards. `9b:0@8110 2b:1@8111` requests separate models. A plan cannot reuse a GPU. Model names used by the planner differ from container IDs.
4. Plan displays actual assignments. Save plan writes a new JSON file. Load imports just the model, GPU and port selections into Placement, then Kindi recalculates the plan with your current group settings. Check the new router port. Loading never executes commands in a plan file.
5. Preview runs the upstream installer in a temporary directory. Install generates and previews a fresh plan and uses that same plan file for the installation. Inspect the terminal and type INSTALL only if the final placement is right. Available memory can change the proposals. Installer and image versions may differ. Upstream may download source files even during a preview.
6. Installer and Setup number modes go directly through the official installer. Use Installer options for GPU/CPU, model, configuration number, network, Bridge, pairing and drafting choices. Preview the menu before choosing a setup number. The upstream installer may ask additional questions. Help shows its live options.

These are new installer-managed groups. They are separate from the original installer upgrade and Commander-managed containers. They can share a data directory within the group and start automatically at boot. Do not use Upgrade original install for them. Docker containers appear as existing instances. Native services and the router do not have full lifecycle controls. The installer can change system-wide services and Bridge. Review the plan on a test machine first.

This beta applies Docker-mode installations only. Podman, runtime auto-selection, explicit Arc and Vulkan selections and DeepSeek plans are preview only. Custom source overrides, unattended installation and custom API-key entry are omitted. LAN uses the installer's generated credential. Hardware-specific options can be ignored or rejected by upstream.

### Experimental manual GPU sharing

To try two models on one GPU, measure each peak on its own under the intended context and load. Choose **Prepare for shared GPU** in New instance for the additional model. This selects Manual start only and creates it stopped. Start the primary instance, wait for Ready, then select Start on the second one. Enter the additional peak memory in MiB. Commander checks the driver-reported free memory again and requires 512 MiB of headroom. This is a check, not a reservation. A wrong estimate or later growth can still interrupt both servers. Only ready managed containers on a known single GPU can be peers. To change an existing second instance, use Details and set Manual start only. No shared auto-start is enabled.

The official planner and installer are described in [Kindi's installation guide](https://github.com/ahtx/kindi/blob/4a3e4e2cb9f0271c055deef6f2267fd51dcdab8f/docs/INSTALL.md).


## Install and open

**Target:** Ubuntu 24.04 desktop, local Docker Engine, NVIDIA driver and NVIDIA Container Toolkit
for managed GPU instances. Use a trusted local Docker account and a graphical session. The
package installs the GUI and desktop dependencies, not Docker, drivers, or the Container Toolkit.

Download the [0.3.0 Beta 3 installer](https://github.com/DGElkton/kindi-commander/releases/download/v0.3.0-beta3/install-kindi-commander-0.3.0.beta3.py) for Ubuntu 24.04 x86-64 and run it as your desktop user.

    cd ~/Downloads
    python3 install-kindi-commander-0.3.0.beta3.py

GitHub downloads use a period before beta3. Locally built filenames use a tilde instead.

The installer contains the Debian package. APT installs required desktop dependencies. The setup helper
checks local Docker access and compares host GPU UUIDs with a temporary Ubuntu container.
It prompts before optional system changes, including adding the NVIDIA APT source, granting
root-equivalent Docker group access, installing a driver or restarting Docker. Use a maintenance
window. On multi-GPU hosts select compatible drivers manually. Rootless and custom Docker
setups may need manual configuration. Optional Bridge requires a separate pi installation.
If account access changes, log out and back in. After a driver install reboot. Then retry with
`kindi-commander-setup`. Use `kindi-commander-setup --check` for diagnostics without repairs.
The GPU check needs a local ubuntu:24.04 image and runs a temporary container.

Alternatively install only the Debian package with APT if Docker and GPU access already work.
The screenshot above shows the previous dashboard. This beta adds Planner.
For a source build, see [build and test](CONTRIBUTING.md).

    cd ~/Downloads
    sudo apt install ./kindi-commander_0.3.0.beta3_all.deb

Then open **Kindi Commander** from Ubuntu's **Show Apps** menu as your normal user. No terminal
needs to stay open for the GUI. Operations that open a separate maintenance terminal should
be left running until they finish. Closing the GUI does not stop running Docker containers.

## Scope and license

Commander is a separate project, not an official Kindi release. The package does not bundle
Kindi, model weights, or upstream installer scripts. It fetches upstream components separately
when requested; those components have their own terms, including Kindi's
[GNU AGPL v3 license](https://github.com/ahtx/kindi/blob/main/LICENSE).
Commander is released under the [MIT License](LICENSE) by DGElkton. See [changes](CHANGELOG.md),
[security](SECURITY.md) and the [GitHub setup and release checklist](docs/RELEASE.md).

## Check the server

    nvidia-smi -L
    docker ps -a
    docker run --rm --gpus all ubuntu nvidia-smi

The last command may download Ubuntu. Verify the expected cards appear in the first and last output.
If docker ps needs sudo, configure normal user access before using Commander. Docker daemon
access can grant root-equivalent privileges. Use a trusted local Docker Engine and account.
See https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html
and https://docs.docker.com/engine/install/ubuntu/ for host setup.

## First run

1. Check the GPU names and existing container list. The display refreshes every five seconds.
   A dash means telemetry is unavailable. GPU use includes desktop and other workloads.
   Other PCI graphics controllers are monitor-only, with readings dependent on driver support.
   Existing Kindi containers are identified by image or name and Kindi environment variables.
   They may expose every card, use host networking or have no discoverable published port.
   Check Details before controlling them. Native processes outside Docker are not managed.
2. Choose New instance. Commander preserves capitalization. For example, `Hindsight-9B` creates the container `kindi-Hindsight-9B`. Use 1-40 ASCII letters, digits, hyphens or underscores, starting with a letter or digit. Select a GPU and an upstream-supported model that fits it.
   For example, try a small model on one GPU on port 8094 and a second instance on another
   GPU on port 8095, if those ports are free. Check actual VRAM and context under Details.
   Stop the active model before starting another on the same card. An existing container with
   unknown placement can block a start until its assignment is verified.
3. Review the plan and open the terminal. The official ghcr.io/ahtx/kindi:cuda image is shared.
   Each container has its own GPU UUID, port and private /data bind mount under ~/Kindi by default.
   Allow space for model, pack and cache. A stopped instance downloads its model on first Start.
   Closing the desktop app does not stop Docker containers. New instances use Remember previous state.
4. Wait for Ready. Details shows the local API URL, logs, data directory and upgrade button.
   Ready requires an affirmative /health response. If unavailable, check logs and curl your
   local /health endpoint. API clients use http://127.0.0.1:PORT/v1 on the same machine.
   For a remote API client choose LAN under Network access, copy the API key under Details
   and use the Ubuntu host address in the client. Docker stores this key in container configuration.
   HTTP is unencrypted. Restrict access to a trusted private network. Do not expose it publicly.

## Storage Management

New folders carry a hidden .kindi-commander-owner marker. Commander checks its path,
device and inode before offering folder cleanup. Older installations still work.
Unmarked, moved, restored or copied directories may require manual file management.
Use Delete instance only to retain their data. Never copy a marker to enable cleanup.


Open Storage in the top menu to scan ~/Kindi, known container mounts and configured
backup locations. Use **Scan another parent…** to opt in to one additional dedicated model
parent for the current window. Known container mounts are still included and checked for
shared use even if their parent was not selected. No items are preselected. Choose a filter
and use Ctrl or Shift to select items. Review the paths and type DELETE to
enable Clean selected. Cleanup runs once and stops on error. Earlier removals
cannot be undone by Commander. Rescan after changes outside Commander.

- Folder shows model directories and Docker references. Unreferenced means no
  local container mounts that path, its parent or a subdirectory. Other programs
  may still use it. Check for unrelated files before moving an entire directory
  to Ubuntu Trash. Unrecognized directories are protected.
- Recovery lists parked containers. Removing a stopped recovery container
  permanently removes its Docker settings and rollback option. Its bind-mounted
  files remain. If the folder still has an instance attached, use Details to
  delete that instance. Otherwise rescan and review the released folder.
- Image lists recognized Kindi images. Active, stopped and recovery containers
  all protect the images they use. Multiple tags block removal. An unused
  image may have to be downloaded again. The app never runs a global prune.
- Backup shows saved snapshots, including protected copies. Review individual
  backups carefully. Deleting a backup permanently removes those files.
  Backup history also supports verification and protection.

The estimate covers all eligible items, including unprotected backups. It is
not a recommendation to remove everything. Selected estimates exclude hard
links with remaining references. Docker image sizes include shared layers.
Recovery container layers are not estimated. Sizes can span separate disks
and NAS shares. Trash still occupies space until emptied.

## Delete an instance

In Details choose Delete instance and review the terminal preview. Type DELETE
to proceed. Any other response cancels. Deletion stops the server and removes
the selected container by ID, including its writable layer, settings and logs.

1. Instance only retains model data and backups. This is the default.
2. Instance and model files moves the unshared model directory to Ubuntu Trash.
   The first two choices offer a verified backup, enabled by default.
3. Instance, model files and associated backups also permanently deletes the
   listed unprotected backups without making a new one. Commander checks the
   saved container record against the exact container ID, name, data path, model and installation
   type. Protected, inaccessible and unmatched copies stay in place. Review
   every listed backup, especially after reusing an instance name and path.

Commander checks for overlapping mounts before moving data. Even a parked
recovery container can block a move. Resolve that dependency under Storage.
If a move fails after container removal, check the original folder and Trash.
Bridge, scheduled jobs, other containers and images stay in place. Check your
clients and scheduled jobs before reusing the port or name.

The original single-server installation supports container removal only after its
installer profile is verified. Its installer files remain. Use the deployment's own
tools for Compose, custom and multi-server original installations.

## Dashboard recovery

The desktop checks the local GPU and Docker status every five seconds while visible.
Minimizing the main window pauses scheduled checks. Restoring the window requests
fresh data if the previous reading is old. Changing temperature, utilization and
memory readings updates the existing GPU widgets.

A separate read-only inspection process has a 20-second deadline. If it stalls,
the dashboard marks the previous readings stale and retries. Refresh can interrupt
an inspection older than three seconds. Start and Stop take priority. This timeout
does not stop servers or cancel backups, installations or upgrades.

If the window stops responding, note the time and whether the screen was locked
or the system suspended. After reopening, use Logs > Copy logs. The local event log
at ~/.local/state/kindi-commander/commander.log records inspection timeouts and
UI heartbeat delays of 15 seconds or more. The heartbeat records code locations
without local variable values. A delayed heartbeat can also reflect system load.

## Startup behavior

Existing containers retain their Docker restart policy. In Details select Startup and
Save startup on each instance you want to change. Docker applies the policy without
replacing the container. Enable the Docker service at boot. Commander can stay closed.

- Remember previous state (unless-stopped) is the new default. Stop one model
  explicitly before starting another. Docker may restart a crashed service.
- Manual start only (no) leaves the server off at boot.
- Always start on boot (always) can bring back even a manually stopped server.
  All other instances sharing that card must be manual. First start a newly created
  container at least once. Always and Remember cannot share a card.

Commander normally blocks simultaneous starts on overlapping GPUs and treats unknown
assignments conservatively. It checks detected local Kindi containers, not unrelated
GPU programs. External Docker changes can bypass these checks. Existing conflicts
are flagged on the dashboard. Resolve them before rebooting. Commander sets parked
recovery containers to manual during replacements. The original installer applies
its own default during the upgrade and Commander restores the policy on success.
After an interrupted upgrade, review Docker restart settings before rebooting.

## Network access and Kindi Bridge

New instances default to Local only. For another machine, select LAN. Commander
automatically generates a 256-bit random API key when needed. After creation or
replacement, refresh and reopen Details > Copy API key. This copies only the key
from the selected container, even when stopped. Paste it into the client within
60 seconds. While Commander is open it tries to clear the clipboard if it still
holds the same key. Clipboard managers may retain copies. Save it in your password manager. LAN publishes on
all IPv4 interfaces. Check your router and firewall before enabling access.
Keep the key private. The client address is http://SERVER-IP:PORT/v1.

For an existing Commander instance use Details > Upgrade / LAN / Bridge.
To change settings without pulling a new image, clear Upgrade Kindi image too.
Changing the binding requires a backup and container replacement. Review the target
port and enter UPDATE in the terminal. The model folder stays in place.
LAN to LAN keeps the current key. Switching a managed instance to local only
removes the key from the new container. Older snapshots and parked containers
may retain credentials. Switching a managed instance back to LAN generates a new key.
If the image tag has moved, review an image upgrade before changing bindings.

Install or update Kindi Bridge is optional. Leaving it unchecked skips installation.
On the single original installation, Commander passes --with-bridge or --no-bridge
to install.sh during the targeted upgrade. When first enabling LAN on that installation,
Commander reuses a valid saved key or writes new private key files after backup,
then checks the plan again. Existing original Bridge uses the kindi-bridge command.

For a Commander instance the experimental Bridge integration installs the base
Bridge package from the matching local Kindi source when available or from a
stable Kindi release. Install pi on the host first. The Debian package depends on
tmux and python3-venv. Each dedicated Bridge uses a separate virtual environment,
home, tmux directory and pi profile under ~/.local/share/kindi-commander/bridges/NAME.
These host files are outside the instance backup. The dedicated profile's pi-agent/models.json
is regenerated on launch. Keep custom profiles elsewhere. No separate background scheduler
service or document search extra is installed. Open Details again after setup and click
Open Bridge once the instance is Ready. Check the model and port before using agents.
The launcher supplies the local endpoint and current key at runtime. This workspace
separation does not restrict host permissions. Only run trusted agents.

If Bridge fails, inspect Logs before retrying. A new container can already exist
in the stopped state. Start it when ready. For a Bridge-only retry, reopen Details,
keep the current network, select Bridge and clear the image upgrade checkbox.

## Context windows

New instance offers Default (24,576 tokens), Maximum (262,144) and Custom (512 to
262,144). Maximum requests the published Bonsai 2 model limit. The server fits the
allocation to free GPU memory. Check the active size returned by /health after
startup and try a representative prompt. The fitted result is specific to that run.
It does not guarantee reliable output at every depth. VRAM figures in the dialog
reflect the time it opened. Concurrent models and the desktop use VRAM too.

For an existing standard Bonsai container use Details > Adjust context. Confirm
with APPLY in the terminal. This reuses the current image tag after confirming its
image ID and uses --pull=never. It does not invoke the installer or download a model.
A running instance is interrupted and restarted. If startup or the health check
fails, Commander tries to restore the prior container. A stopped instance remains
stopped and needs a manual Start to test its new setting. The old container remains
stopped under a kc-backup-context- name. These containers share data, so do not start
both. This is a container configuration change, not a full data backup. Keep your
verified backup. Compose and customized Docker layouts are outside this workflow.
For original installs the change applies to Docker and does not rewrite install.json.
Future Commander upgrade plans read the current Docker settings.

## Retrying the 1.0.0 build

First check docker ps and the local /health endpoint. Verify your previous backup.
A confirmed original upgrade runs the same backup and configuration checks as before.
For the matching Kindi source build, Commander temporarily places a Docker command
helper in the installer's PATH. It supplies Docker a copy of the build instructions
through stdin, setting UV_HTTP_TIMEOUT=300, UV_HTTP_RETRIES=5 and
UV_CONCURRENT_DOWNLOADS=2 for the uv installation step. The original Dockerfile
and system Docker settings stay unchanged. Check for the Commander timeout message.
A different build layout or an installer that invokes Docker by absolute path can
bypass this adjustment. A continuing network outage can still cause failure.
See https://docs.astral.sh/uv/reference/environment/ for the uv variables.

## Backup history, storage and NAS shares

Open Backups > Backup history and files to see completed backups in the selected
location, including those made with Commander 0.1.8. Use the location list to switch
between saved folders. The time shown is local. Full size counts shared data in each
snapshot. Free space reflects the actual destination filesystem.

- Verify reads all three files, recalculates SHA-256 and compares the results with
  the saved manifest. Not checked means no verification during this window's session.
- Protect places a KEEP marker in a backup. It is excluded from automatic cleanup
  and manual deletion until you click Unprotect. Protection is local to that copy.
- Copy to makes an independent copy at another saved location. It checks hashes
  before publishing the copy and leaves the original in place. It never overwrites
  or triggers cleanup. A protected source produces a protected copy.
- Open folder opens the selected snapshot in Ubuntu Files. Delete permanently removes
  only the selected recognized backup after confirmation. It cannot undo an upgrade.
  Unknown, incomplete and damaged folders may not appear. There is no automatic restore.

Open Backups > Backup settings. Use a dedicated existing folder. Browse to the folder
or enter its absolute path. Use Test destination to check writing, reading, renaming,
disk space and hard links. Save settings tests again before making this folder the
default for future manual and automatic backups. Earlier backups are not moved.
The settings file is ~/.config/kindi-commander/backups.json and contains no NAS password.

### Example with a NAS

1. Mount your SMB/CIFS or NFS share in Ubuntu using your normal user access. Ask
   Ubuntu to mount it persistently if it will be your default. Create a private
   folder such as /mnt/nas/Kindi-Backups. Use the local mount path, not a URL.
   Commander does not store network credentials or mount the share itself.
2. Select that folder and check Require a mounted NAS / network share. Test and save.
   The mount must still be present for backups. A missing or changed mount blocks
   the operation. After intentionally remounting at a new path, test and save again.
3. To transfer an existing backup, select its earlier location in History, select the
   backup, click Copy to and choose the NAS. Verify the copy at the destination.
4. Optional. Return to Backup settings and use Use local default to make future
   backups locally while keeping the NAS as an available copy destination.

Snapshots contain unencrypted keys. Restrict access on the NAS itself, including its
share permissions and server-side snapshots. Some shares cannot support all filesystem
operations. The destination test is a small probe. A real backup is the full test.
Network speed can extend the pause while Kindi data is archived and compared.

Retention settings apply separately in each location and for each instance. Keep
1–100 unprotected copies plus any protected copies. The default is two. Automatic
cleanup can be disabled. Changes do not delete anything immediately. Cleanup runs in
the active location after a successful backup or upgrade. Old destinations are left
alone. Set the free-space reserve in GiB. Image sharing can be disabled. When hard
links are unavailable Commander plans space for a full image.

## Running backups



Use Logs > Run original installer dry run for the original kindi container. Commander
inspects the image and data, tests temporary storage, estimates required space and
lists any backups scheduled for retirement. No service is stopped and no snapshot is
saved or retired. This is not an end-to-end Docker export or restore test.

Details > Back up now runs an independent backup after you type BACKUP. A confirmed
Update automatically takes the same backup before replacement. For managed containers,
Docker may download a new image first. The backup uses the exact image ID still in the
old container. Finish requests first. Keep the terminal open until completion.

By default, each private snapshot in ~/.local/share/kindi-commander/backups/<container>/ includes
container.json, image.tar, data.tar and manifest.json. The files contain credentials.
Do not share them. A backup covers the mounted /data folder (normally ~/.kindi for
install.sh), including models and configuration, not external symlink targets,
separate mounts, or the container writable layer. The service is stopped to archive
and compare its files. Commander restarts it if it was running, except when proceeding
directly to a managed container swap. If the machine loses power or a terminal closes
abruptly, check docker ps -a and inspect the backup directory for incomplete .pending-
folders. An interrupted operation may require manual restart.

By default the preflight allows 10% plus 64 MiB margin and reserves 10 GiB on the backup filesystem.
The backup stops if space runs low. The separate installer and Docker downloads can still
consume space. Identical images are reused by hard link after SHA-256 comparison. Keep
snapshots read-only in practice. Editing a linked file would affect both backups.
Data archives are independent. By default retention keeps two standard snapshots per instance
after a successful update or successful Back up now. A new backup must fit before the
oldest is removed. Failed upgrades skip retirement, so more than two can remain.
Only recognized Commander snapshots participate. User-created backups elsewhere,
extra files, Docker images and old Docker containers are never pruned by this policy.

Recovery is manual. Before restoring, verify the hashes in manifest.json, extract the
data archive into a fresh directory and review container.json locally for the image ID,
launch arguments, user, environment, restart policy, GPU, mounts and ports. docker image
load -i image.tar restores the image, which may require tagging using its original ID.
Stop conflicting services before recreating a server. These local snapshots do not
protect against drive failure. Keep an independent copy for that risk.

## Single-server original installer upgrade

For an original install.sh server named kindi, Commander reads Docker settings and
checks ~/.kindi/install.json. It looks up the single-GPU Bonsai choice dynamically
from a discovery dry run. A second dry run explicitly selects that setup and checks
the proposed Docker command before offering any changes. Unknown formats can stop
an upgrade. The plan is checked against the model, pack, GPU index, exact head,
context, port, network binding and data directory. For LAN upgrades Commander checks
the running container against ~/.kindi/api-key and validates the planned Docker
--env-file against ~/.kindi/api-key.env. A missing, conflicting or unexpected file
blocks the update. Commander checks again after confirmation, then compares the
replacement container and saved key with the original after installation. A failure
after installation is reported without automatically rolling back. Test a client request
afterward. Never paste the key files or raw Docker environment in a support request.
The original installer may rebuild packs and replace the container. Commander saves a local snapshot first. This route has no automatic rollback.

## Installer download

The title bar and dashboard header show the Commander build. The original installation
workflow uses curl over HTTPS. If the primary download fails, Commander tries install.sh
from the exact stable GitHub release tag in ahtx/kindi. It checks script structure and
Bash syntax before invoking the dry run. These checks do not authenticate a file signature.
Both downloads failing stops the operation. Review the source and plan before proceeding.

## Logs and trial upgrade

Logs > Run original installer dry run downloads the official script and invokes it
with --dry-run only. Review the matched settings before choosing Update.

Logs > View logs previews recent events and installer output. Click Refresh after
a terminal operation. Copy logs puts the preview on the clipboard. The Logs menu
also offers a quick copy without Docker output. Details > View logs includes recent
Docker output for that instance. Keep Commander open until you paste.

The local directory ~/.local/state/kindi-commander holds rotating commander.log
and maintenance.log files. Terminal operations started by this version mirror their
output, including stderr, but do not record keyboard input. Output from a failed
Commander replacement may include the last 30 lines from its container. Common
credential and prompt patterns are filtered. Review the text before sharing.
No logs are submitted automatically. Logs are limited excerpts, not backups.
The viewer shows 30 events and 180 maintenance lines plus up to 80 optional Docker
lines, limited to the last 26,000 characters.

## Startup check

On startup and manual Refresh, Commander queries GitHub for the latest stable ahtx/kindi
release. Automatic five-second dashboard refreshes do not query GitHub. No local instance
information is sent. Network errors leave the local controls available. Update appears
before Details only when a newer stable version is known. Docker tags, image metadata
and the Kindi health response provide installed versions. The local versions.json file
under ~/.local/share/kindi-commander remembers observed versions by immutable image ID.
A stopped unversioned instance may need to run once to identify its version.
The Update button uses the existing upgrade paths below. The CUDA registry tag can lag
a release. The updater compares image IDs before making changes. Compose and custom
deployments receive guidance to use their original deployment tool.

## Upgrades

Finish requests before upgrading. Avoid other Docker changes during maintenance.
Details > Upgrade / LAN / Bridge with image upgrade selected pulls the current CUDA image, compares image IDs and asks before replacement.
An active replacement must pass /health or Commander attempts to restore the prior container.
Stopped instances remain stopped and are untested until started. Keep the terminal open.
The old container is retained as kc-backup-... and hidden from the GUI. Inspect with docker ps -a.
This is not a data snapshot. Both versions mount the same folder. If interrupted, inspect the
container names and logs before restarting anything. Do not start both against the same data.

For an original install.sh installation only, use Upgrade original install. This downloads
https://amirhusain.com/kindi/install.sh and runs its dry run. Review the installer and its plan.
Review the detected settings before confirming. This process
can replace the whole installer-managed setup. It does not import it into Commander.
For standalone Compose installations, use docker compose pull and docker compose up -d in
the original project directory instead.

## Source and removal

Run python3 -m unittest in a graphical session. Build with python3 build.py using Python 3.12+.
Remove the desktop application with sudo apt remove kindi-commander. Containers, images, backups
and model data remain.

Reference: Kindi in Practice, chapter 4, especially section 4.7, and https://github.com/ahtx/kindi.
This is an independent beta. Verify backups before upgrading or removing instances. The new installer still needs testing on physical Ubuntu GPU hosts.
