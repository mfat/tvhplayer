# TVHplayer Engineering Rules

1. Before editing code, identify the relevant data flow, state owners, asynchronous operations, platforms, and affected call sites. Explain the failure mechanism. Do not implement speculative fixes.

2. Never execute network requests, blocking filesystem operations, subprocess waits, worker joins, large JSON/XML decoding, or unbounded loops in the Qt GUI thread. Audit indirect calls too.

3. Background threads do not guarantee responsiveness: Python GIL contention, Qt signal storms, and large result application must also be measured. Use bounded batches, GIL-releasing native code, or worker processes where justified.

4. Every asynchronous operation must define its owner, cancellation behavior, stale-result rejection, failure behavior, and shutdown cleanup. Never apply a result to a closed dialog, obsolete server, or superseded selection.

5. No unbounded per-item widget creation or nested linear scans in hot paths. Large channel lists and recording histories require bounded, incremental, or indexed processing.

6. Keep server state, cached state, pending state, and displayed state distinct. UI visibility, filtering, or column configuration must not determine whether underlying data is fetched.

7. Confirm external contracts against TVHeadend, HTSP, HTTP, FFmpeg, mpv, and operating-system behavior. Do not guess protocol fields, URL construction, authentication behavior, thread safety, or native callback lifetimes.

8. Every new feature or fix requires tests of success, failure, timeout, cancellation, repeated invocation, late responses, missing data, and interaction with related features when applicable.

9. For user-visible background operations, progress must distinguish work processed, server changes committed, and final completion. Cancellation must leave persistent state recoverable.

10. Check Linux, Windows, and macOS behavior for paths, case sensitivity, file locking, subprocesses, Qt key sequences, and packaging. For GUI changes, consider GNOME/KDE, X11/Wayland, DPI, resizing, keyboard access, and focus behavior.

11. Tests must be hermetic: no real GitHub update checks, live server dependencies, uncontrolled timers, real user configuration, or external downloads unless explicitly classified as integration tests.

12. Every performance-sensitive change must be tested with representative large datasets, slow servers, burst updates, and measured GUI responsiveness. No unexplained regression of an established budget.

13. Preserve existing settings, user data, server connections, recording state, and unrelated behavior. Before changing a shared method, identify and test its other consumers.

14. Each bug fix must include a regression test that fails before the fix and passes afterward, unless technically impractical. Report any untested assumptions.

15. Before declaring completion, run relevant targeted tests and the available full suite, inspect the diff, and state which platforms and integrations were actually verified. Never describe unexecuted tests as passing.

Overall: Before implementing any feature or bug fix, identify how it behaves under slow execution, cancellation, repeated invocation, large datasets, different operating systems, and concurrent operations. Add tests for the relevant failure scenarios before declaring the work complete.

## Testing TVHplayer

Read [the testing guide](docs/engineering/testing.md) before changing tests or application behavior. It maps the rules above to the available fixtures, commands and CI configurations.

- Reuse the session `qapp` and temporary profiles. For user input bugs, exercise the actual Qt interaction and check the result on the intended source, channel or pane.
- Control worker completion and wait for the corresponding Qt callback. Check that stale replies leave current state intact and that every owned player or recorder shuts down.
- For shared source or backend changes, run both reduced builds with `packaging/test_smaller_build.py`. They run the whole suite: mark a test that needs a server `servers` or `builtin`. Report skips, native playback coverage and any unverified platforms separately.

## CI and releases

- Run affected tests locally before pushing. Review all failed jobs and configurations, fix related failures together and rerun those tests. Report anything you could not verify.
- Code pushes and pull requests run full Linux and Windows tests. Documentation-only edits skip the test matrix. [The platform selection script](.github/test_matrix.py) adds focused Mac tests for native paths and changes to Mac-specific Python lines. Update the paths and selection when adding native behavior.
- For changes that could also affect macOS, open **Actions → Tests → Run workflow** on the working ref. Choose `macos` and enter space-separated files such as `tests/test_main_menu.py tests/test_pyqt6_ui.py`. Blank runs all three Mac configurations. The file selection only narrows macOS.
- The full Mac suite runs nightly. Use **Release** from `main` for releases and prereleases. It tests the version bump on all platforms before pushing the commit and tag together. If main advances, start a new release run from the updated revision. Do not push a release tag by hand.
