# Initial agent campaign failures (KVM)

| Revision | Result and resolution |
|---|---|
| `d7e42c5` | The disposable guest reported `Forge client fixture exited 1`. A diagnostic copy exposed the test timeout: it required `Manifest:` in the visible viewport immediately after `/run ID`. The final fixture scrolls the actual viewport to find the manifest. |
| `fa49848` | The fixture stopped before Hello Forge with `UnboundLocalError` while constructing the scripted request sequence. The subsequent revision initializes both the Hello and correction sequences before adding the privacy follow-up. |
| `2f67e44` | The test still expected the manifest in the initial viewport, and timed out. The app ran with the real local link; this attempt is not a qualification pass. |

These attempts also exposed a reporting problem: after a blocked report, the
agent lab unit could restart instead of powering off; the host then timed out
waiting for QEMU. The agent-only drop-in now treats the reported exit status 1
as a clean guest exit, leaving the host's qualification verdict nonzero. A
supervisor `SIGKILL` during the separate loss fixture still triggers restart.
