"""Regression test for the "chat won't let me scroll up until reload" defect.

Live probe (scripts/scroll_trace_probe.mjs against the prod WebUI on a 4158-msg
session, phone viewport 393x873): after a genuine upward read gesture the pane
sets _messageUserUnpinned=true, but the next renderMessages() microtask runs
_reanchorPinnedTailAfterRender(_preWipeNearTail=true) which force-writes
scrollTop to the bottom and re-pins — the reader is dragged back down (~5897px
in the probe) and auto-follow stays latched until page reload.

Fix: _reanchorPinnedTailAfterRender must bail out when _messageUserUnpinned is
set (the reader left the tail between the pre-wipe capture and the microtask).
The behavioral tests run the REAL extracted helper body in a node sandbox with
a fake scroller; the mutation check proves they are not vacuous.
"""
import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

ROOT = pathlib.Path(__file__).parent.parent
UI_JS_PATH = ROOT / "static" / "ui.js"
UI_JS = UI_JS_PATH.read_text(encoding="utf-8")
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node not on PATH")
assert NODE is not None  # for type checkers; pytest skip above handles runtime


def _function_body(src: str, name: str) -> str:
    start = src.index(f"function {name}")
    brace = src.index("{", start)
    depth = 0
    for i in range(brace, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
    raise AssertionError(f"function {name} body not found")


def _run_node(source: str) -> str:
    with tempfile.NamedTemporaryFile(
        "w", suffix=".cjs", encoding="utf-8", dir=ROOT, delete=False
    ) as script:
        script.write(source)
        script_path = pathlib.Path(script.name)
    try:
        result = subprocess.run(
            [NODE, str(script_path)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
    finally:
        script_path.unlink(missing_ok=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def _harness(helper_body: str, scenario_js: str, mutate=None) -> str:
    body = helper_body
    if mutate:
        old, new = mutate
        assert old in body, "mutation target not found in extracted helper"
        body = body.replace(old, new)
    return (
        r"""
'use strict';
const el = { scrollTop: 0, scrollHeight: 9235, clientHeight: 626 };
function $(id){ return id === 'messages' ? el : null; }
let _programmaticScroll = false;
let _programmaticScrollSetAt = 0;
let _lastScrollTop = 0;
let _lastMessageClientHeight = 0;
let _nearBottomCount = 0;
let _scrollPinned = false;
let _messageUserUnpinned = false;
const performance = { now: () => 0 };
"""
        + body
        + "\n"
        + scenario_js
    )


HELPER = _function_body(UI_JS, "_reanchorPinnedTailAfterRender")


def test_unpinned_reader_scrolled_up_after_prewipe_is_never_dragged_down():
    """The exact live-probe event: pre-wipe the reader was at the tail
    (wasNearTail=true), then scrolled up into history before the render microtask
    (_messageUserUnpinned=true, scrollTop parked mid-history, far below max).
    The helper must NOT write scrollTop and must NOT re-pin."""
    scenario = r"""
el.scrollTop = 1200;            // reader parked mid-history after scrolling up
_messageUserUnpinned = true;    // sticky-unpin set by the scroll listener
_scrollPinned = false;
_reanchorPinnedTailAfterRender(true);   // pre-wipe capture still says near-tail
console.log(JSON.stringify({ top: el.scrollTop, prog: _programmaticScroll, pinned: _scrollPinned }));
"""
    m = json.loads(_run_node(_harness(HELPER, scenario)))
    assert m["top"] == 1200, (
        "an unpinned reader must keep their position; the re-anchor dragged them "
        f"to the bottom (top={m['top']}) — this is the 'cannot scroll up until "
        "reload' defect"
    )
    assert m["prog"] is False, "no programmatic scroll write for an unpinned reader"
    assert m["pinned"] is False, "an unpinned reader must not be re-pinned"


def test_pinned_tailfollower_still_reanchored_when_not_unpinned():
    """Fidelity anchor: a genuine tail-follower (not unpinned) left clamped short
    by the transient layout must still be snapped to the settled max."""
    scenario = r"""
el.scrollTop = 8527;            // clamped short of settled max 8609
_messageUserUnpinned = false;
_scrollPinned = true;
_reanchorPinnedTailAfterRender(true);
console.log(JSON.stringify({ top: el.scrollTop, pinned: _scrollPinned }));
"""
    m = json.loads(_run_node(_harness(HELPER, scenario)))
    assert m["top"] == 8609, f"tail-follower must still be re-anchored to max; got {m['top']}"
    assert m["pinned"] is True


def test_mutation_removing_unpin_guard_fails_the_regression():
    """MUTATION CHECK: deleting the unpin guard must make the regression test's
    scenario drag the reader down again — proves the test exercises the fix."""
    scenario = r"""
el.scrollTop = 1200;
_messageUserUnpinned = true;
_reanchorPinnedTailAfterRender(true);
console.log(JSON.stringify({ top: el.scrollTop }));
"""
    guard = "if(typeof _messageUserUnpinned!=='undefined'&&_messageUserUnpinned) return;"
    assert guard in HELPER, "unpin guard missing from extracted helper"
    mutated = _harness(HELPER, scenario, mutate=(guard, "if(false) return;"))
    m = json.loads(_run_node(mutated))
    assert m["top"] == 8609, (
        "with the guard removed the helper must drag the unpinned reader to the "
        "bottom (8609) — if it still reports 1200 the behavioral test is vacuous"
    )


def test_source_locks_unpin_guard_in_reanchor_helper():
    helper = _function_body(UI_JS, "_reanchorPinnedTailAfterRender")
    assert (
        "if(typeof _messageUserUnpinned!=='undefined'&&_messageUserUnpinned) return;" in helper
    ), "_reanchorPinnedTailAfterRender must bail out for a sticky-unpinned reader"
