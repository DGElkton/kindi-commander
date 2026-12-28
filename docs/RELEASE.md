# Release checklist

Review the Ubuntu package job under Actions. The dashboard screenshot uses sample data. Check the source archive and installer checksums.

## Test on disposable Ubuntu 24.04 hardware

- Install on a fresh desktop using the README. Launch from Show Apps without a terminal. Check offline and missing Docker behavior, then connect local Docker and compare reported GPUs with nvidia-smi.
- On a dedicated test host, create two small instances on different ports. Check UUID assignments, requested and active context, conflicting startup settings and restart after reboot. Leave the UI idle and verify refresh after resume.
- Confirm LAN requests require the generated key. Inspect copied logs for leaks. Check Bridge and dry-run upgrades before applying an update on disposable data.
- Verify a backup, protect it, and check retention. Test unavailable NAS storage. Check that a stopped recovery container sharing the model folder blocks moving it. Remove only the disposable recovery container and rescan.
- Verify that a foreign folder containing a GGUF and an older unmarked install stay protected. Reuse a disposable container name and path and verify earlier backups survive combined deletion. Verify Trash contents before emptying anything.
- Remove the package and confirm Docker data still exists. Record machine, date, results and known failures.

## Preparing a release

Update VERSION, installation commands and the changelog together. Verify the license and maintainer information. Run the Ubuntu package workflow and review the results before publishing. Mark beta releases as prereleases.
