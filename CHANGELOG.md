# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.7.1] - 2026-12-30
### Changed
- The emoji button is now a clean white smiley icon on a pink-to-purple circle.

## [1.7.0] - 2026-12-30
### Added
- A star burst and vibration when a token reaches home.
- A confetti celebration and a bouncing trophy when the game is won.

### Changed
- The emoji button has a new glossy 3D-style face.

## [1.6.1] - 2026-12-30
### Fixed
- A 6 that no token can use (for example, when the last token needs 4 to get home) no longer gives another roll; the turn passes.

## [1.6.0] - 2026-12-30
### Added
- Voice messages (up to 15 seconds).
- Reply to a particular message by swiping it to the right.

### Changed
- Emojis have their own button at the bottom left and no longer appear in the chat list.
- Smaller, see-through chat panel with round chat and emoji buttons.

## [1.5.0] - 2026-12-30
### Added
- In-match chat with animated emoji stickers, quick messages and typed messages.
- Message bubbles beside the sender's court and an unread counter.

## [1.4.0] - 2026-12-30
### Added
- Sound effects for dice, token steps, captures, reaching home, your turn and winning.
- Vibration on supported phones for your turn, captures, reaching home and winning.
- Buttons to switch sound and vibration off, remembered on each device.

## [1.3.0] - 2026-12-30
### Changed
- Each player sees the board turned so their own court is at the bottom left.
- Every player has a panel beside their court, and a smaller dice moves to whoever is playing.

## [1.2.0] - 2026-12-30
### Removed
- The optional classic blockade. Classic games have no blocks; use OG Mode for blocks.

### Fixed
- Classic blockades stopped tokens from passing safe squares (fixed by the removal).
- A page left open across an update now reloads itself, instead of running old code.

### Added
- A message when a stacked pair cannot move together on an even roll.

## [1.1.0] - 2026-12-29
### Added
- OG Mode rule set: climbable two-token blocks, moving a pair together, pair-only capture.
- A note explaining OG Mode, outlines around active blocks and a "move both or one" choice.
- Project documentation, version number and continuous integration.

### Fixed
- A very large focus circle could cover the board after tapping a token.

## [1.0.0] - 2026-12-29
First release.

### Added
- Private rooms with invitation links, a lobby and host controls.
- 2, 3 and 4 player games, and 2 vs 2 team mode.
- Server-side rules engine: captures, safe squares, home columns, three-sixes rule, optional blockades and bonus rolls.
- Reconnection, auto-play for absent players and host handover.
- Responsive web client for desktop and mobile browsers.
- Rule, server and browser tests.
