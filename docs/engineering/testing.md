# Testing TVHplayer

Start with the action that failed, the object that owns the result and the state a user should see. For a regression, run the smallest test that fails on the old behavior, then run it unchanged with the fix. Use the [engineering rules](../../AGENTS.md) and [defect prevention guide](defect-prevention.md) for the broader review.

## Run the tests

Use the repository root and the same Python environment for building and testing. The [Tests workflow](../../.github/workflows/tests.yml) lists system libraries and Python dependencies by platform. It uses PyQt6, pytest and pytest-timeout. Build the native HTSMSG decoder before the full run. A missing decoder can leave the application using the Python fallback.

These are POSIX shell examples. In PowerShell, set `$env:QT_QPA_PLATFORM = 'offscreen'` and `$env:PYTHONFAULTHANDLER = '1'` before running the same Python commands.

```sh
export QT_QPA_PLATFORM=offscreen PYTHONFAULTHANDLER=1
python packaging/build-native.py
python -m pytest -q -ra tests/test_source_window.py::test_changing_source_drops_an_address_still_on_its_way
python -m pytest -q -ra tests/test_split_player.py tests/test_video_widget.py tests/test_mpv_player.py
python -m pytest -q -s -ra tests/test_responsiveness.py
```

Select the relevant examples first. Then run the standard suite and both reduced builds as CI does. Run each command even if a previous one failed so the report identifies which configurations are affected.

```sh
python -m pytest tests -q -p no:cacheprovider --timeout=300 -ra
python packaging/test_smaller_build.py tvheadend --timeout=300 -ra
python packaging/test_smaller_build.py server --timeout=300 -ra
```

| Argument | What the temporary copy contains | What to verify |
| --- | --- | --- |
| `tvheadend` | Direct playlists without the Tvheadend client or built-in server | Import, reopen offline, play, use the guide and record without loading server code. |
| `server` | Direct playlists and remote Tvheadend support without the built-in server | Remote requests still work without setup, download or local supervisor dependencies. |

[The reduced-build runner](../../packaging/test_smaller_build.py) copies the tracked and new files, leaves out those of the build and runs every test. Use the runner for these checks. Calling `leave_out.py` directly deletes files from its target.

- A new test runs in every build. Mark one that needs a Tvheadend server `@pytest.mark.servers`, and one that needs the built-in server `@pytest.mark.builtin`.
- Collection imports the test module before applying the skip. A whole file that needs a part calls `needs_servers()` or `needs_builtin()` from [builds.py](../../tests/builds.py) before its imports. A file with tests of both imports with `optional()`.
- A test without a marker fails when the app uses a part that the build does not have, also when the app only reports it. Mark the test only if it really is about a server; otherwise the app needs a check. See [builds](../sources.md#builds) and check [the import boundary](../../tests/test_import_boundary.py) in a fresh process and [the reduced-build tests](../../tests/test_smaller_builds.py) when moving modules.
- Inspect skip reasons in each run. `--run-slow` enables slow cases where prerequisites exist. Run those separately with disposable resources. The [Flatpak portal checks](../../tests/integration/README.md) have their own setup.

## Choose evidence for the change

| Area | Examples | What to assert |
| --- | --- | --- |
| Source switching and persistence | [Source window](../../tests/test_source_window.py), [source isolation](../../tests/test_source_isolation.py), [direct window](../../tests/test_direct_window.py) | Selected source, channel identity, URL and headers belong together. Reopen the temporary store to check persistence. A failed refresh preserves the last usable list. |
| Guide and catalog | [Guide isolation](../../tests/test_guide_isolation.py), [IPTV catalog](../../tests/test_iptv_catalog.py) | Distinguish accounts sharing a URL and channels sharing a name. Verify the correct revision, event and page after a refresh. |
| Multiple channels and playback | [Split player](../../tests/test_split_player.py), [mpv](../../tests/test_mpv_player.py), [video widget](../../tests/test_video_widget.py) | Identify the target pane, selected controls and audible player separately. Check late events, retry cancellation, renderer lifetime and unaffected panes. |
| Recording and shutdown | [Recording threads](../../tests/test_recording_threads.py), [direct recordings](../../tests/test_direct_recordings.py) | Control when work runs and when the answer arrives. Cancel before, during and after start. Check the recorder, file and durable state after reopening. |
| UI behavior and layout | [Channel view](../../tests/test_channel_view.py), [menus](../../tests/test_main_menu.py), [sharp drawing](../../tests/test_sharp_drawing.py) | Use QTest for the actual key or pointer path. Assert focus, selected item and action count. Check fractional scale and platform-specific menu behavior without assuming one font width. |

## Make delayed results deterministic

Use the shared `qapp`, Qt exception guard and window cleanup in [conftest.py](../../tests/conftest.py). [The main-window helper](../../tests/test_pyqt6_ui.py) provides `_make_player` with a temporary configuration and fake player. It disables automatic update checks on the instance so delayed timers cannot contact GitHub after monkeypatch cleanup. Keep these protections intact.

For a source switch, follow `test_changing_source_drops_an_address_still_on_its_way` in the source-window tests.

1. Load A and hold its address lookup behind a test-controlled event. Start playback and observe that the lookup actually began.
2. Select B and wait for its list to load. Record which source and channel are now active.
3. Release A and wait until its reply has been processed. Verify that A never starts playing, changes B’s list or clears B’s current selection. Repeat for a failed reply and for a closed window where relevant.
4. Release all held work in fixture cleanup, even after an assertion fails. Close the window, drain queued callbacks and verify that owned jobs have stopped.

Use `_wait_until(app, predicate, description)` for conditions that require Qt dispatch. A call to `_settle(app)` processes a few rounds of events. It cannot establish that a worker replied. For precise ordering, use the [Steps helper](../../tests/test_recording_threads.py) to separate work from delivery. Keep widget operations on the Qt thread.

## Prove that every player shuts down

Capture the original player and every newly created player before closing the window. Assert the expected count first. Record lifecycle calls by identity, including the selected player. [Split panes](../../tvhplayer/split_player.py) release their graphics before closing players in workers. [The main window](../../tvhplayer/tvhplayer.py) handles the selected player separately.

On normal shutdown, verify that each player closes exactly once, that detached panes release graphics before worker-side close and that no closer remains active. Deliver a late callback and check that playback stays stopped. As a negative control, omit the final player's close in a fake and verify that the test fails. An empty set of active closer threads cannot prove that a closer started for each player.

## Report what ran

- For performance-sensitive work, use [StallMeter](../../tests/test_responsiveness.py) with the existing 60,000-channel workload and slow server fixtures. Verify that the operation completed as well as measuring pauses and busy time. Report the workload, worst pause and applicable budget.
- Distinguish fake player assertions, real libmpv or FFmpeg tests, and native display checks. Offscreen Qt tests cannot establish GPU presentation quality, native window-manager behavior or real tuner access.
- Report the revision, platform, exact commands, results and skip reasons separately for each build. Keep provider addresses, tokens and credentials out of shared logs.
