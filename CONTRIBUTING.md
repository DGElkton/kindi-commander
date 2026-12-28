# Contributing

Contributions are welcome under the [MIT License](LICENSE). Discuss large changes in an issue first.

On a disposable Ubuntu 24.04 desktop, install the test dependencies and run from the project root.

```sh
sudo apt install python3-tk python3-venv libglib2.0-bin xvfb xauth python3-pil
xvfb-run -a python3 -m unittest -v
python3 build.py
(cd outputs && sha256sum -c SHA256SUMS)
xvfb-run -a python3 -m tests.dashboard
```

The screenshot uses fictional records. Use a dedicated test account without personal credentials. Keep Docker operations mocked in automated tests. Add regression coverage for failures and cancellation before changing destructive operations. Include the Ubuntu version, test results and any hardware checks with each change. See [release checks](docs/RELEASE.md).
