# Robitics Control API Integration

## Outcome And Owned Paths

Add a bounded, transport-level Robitics client that the DeskMate runtime can
call for line following, face-assisted pivoting, white-line recentering,
single-card mechanism requests, explicit motor-gate control, configuration and
safe stop.  The matching Pi service change adds a versioned semantic HTTP
facade while preserving every existing browser endpoint and motor owner.

Owned DeskMate paths are:

- `src/poker_dealer/robotics/__init__.py`;
- `src/poker_dealer/robotics/robitics/`;
- `tests/robotics/test_robitics_control.py`;
- `configs/runtime/robitics_control.example.json`;
- this plan.

The containing Robitics repository owns the matching Pi facade and its tests.

## Dirty Read-Only Paths

Game rules, ledger, `DealerCommand`/`DealerAck`, existing face/card models,
camera adapters, physical model assets and all unrelated runtime work remain
read-only.  The existing `DealerPort` is not weakened: current hardware lacks
the homing, interlock, deck-present and exit-pulse evidence required for a
successful physical `DealerAck`.

## External Dependencies

Live use requires the Pi port-5000 service, Arduino Mega, the existing PC face
publisher/heartbeat bridge and operator-controlled motor arming.  Unit tests
use an in-process HTTP fixture and perform no network or hardware motion.

## Validation And Physical Motion

Run the new robotics tests, the existing dealer/runtime tests, the practical
DeskMate suite, Pi service tests, Python compilation and both repositories'
`git diff --check`.  Synchronizing the Pi facade does not start the service,
enable motors, dispense cards or prove physical motion.

## Commit Intent

The user's standing Robitics workflow requires local Git commits before Pi
synchronization.  Commit this independent subrepository first, then commit the
containing repository's Pi facade and updated submodule pointer.  Do not push
either repository unless the user explicitly asks.

## Completed Outcome

Implemented a public `poker_dealer.robotics` semantic client and versioned Pi
facade with explicit gate control, grouped tuning, request correlation and
retry-safe action IDs.  A dispense retry reads the cached/token result and
never issues a second M3/M4 request.  Existing browser endpoints and the
`DealerPort` evidence contract were not changed.

Focused DeskMate robotics tests pass (8/8).  The full DeskMate suite reaches
438 passing tests; its sole failure is the pre-existing missing
`models/assets/hand_landmarker.task` preflight asset.  The full Pi service suite
passes 85 tests with 3 expected environment skips.  No camera, serial port,
service process or motor was opened during validation.
