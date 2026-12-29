"""Pure Ludo rules. No networking, no I/O, no randomness (dice are passed in).

Token position is its *progress* along its own route:
    -1        in the yard
    0..50     on the shared 52-square track (0 = the colour's start square)
    51..55    in the colour's private home column
    56        finished
"""
from __future__ import annotations

COLORS = ("red", "green", "yellow", "blue")          # clockwise turn order
START = {"red": 0, "green": 13, "yellow": 26, "blue": 39}
SAFE_SQUARES = frozenset({0, 8, 13, 21, 26, 34, 39, 47})
PARTNER = {"red": "yellow", "yellow": "red", "green": "blue", "blue": "green"}

YARD = -1
LAST_TRACK = 50
HOME = 56
TOKENS = 4


class IllegalMove(Exception):
    pass


def square_of(color: str, progress: int) -> int | None:
    """Shared-track square index for a token, or None if it is off the track."""
    if 0 <= progress <= LAST_TRACK:
        return (START[color] + progress) % 52
    return None


class Game:
    def __init__(self, colors, team_mode=False, blockades=True, bonus_rolls=True):
        chosen = [c for c in COLORS if c in set(colors)]
        if len(chosen) != len(list(colors)) or len(chosen) < 2:
            raise ValueError("need 2-4 distinct valid colours")
        if team_mode and len(chosen) != 4:
            raise ValueError("team mode needs all four colours")
        self.colors = chosen
        self.team_mode = team_mode
        self.blockades = blockades
        self.bonus_rolls = bonus_rolls
        self.tokens = {c: [YARD] * TOKENS for c in chosen}
        self.turn = chosen[0]
        self.phase = "roll"            # roll | move | over
        self.dice: int | None = None
        self.sixes = 0                 # consecutive sixes in the current turn
        self.ranking: list[str] = []   # colours in finishing order (solo modes)
        self.winners: list[str] = []   # winning colour(s)

    # ---------- queries ----------
    def is_done(self, color: str) -> bool:
        return all(p == HOME for p in self.tokens[color])

    def mover(self) -> str:
        """Whose tokens the current player moves (the partner's once finished)."""
        if self.team_mode and self.is_done(self.turn):
            return PARTNER[self.turn]
        return self.turn

    def _allied(self, a: str, b: str) -> bool:
        return a == b or (self.team_mode and PARTNER[a] == b)

    def occupants(self, square: int) -> list[tuple[str, int]]:
        return [
            (c, i)
            for c in self.colors
            for i, p in enumerate(self.tokens[c])
            if square_of(c, p) == square
        ]

    def _blocked(self, color: str, square: int) -> bool:
        """True if opponents hold this square with two or more same-colour tokens."""
        counts: dict[str, int] = {}
        for c, _ in self.occupants(square):
            if not self._allied(c, color):
                counts[c] = counts.get(c, 0) + 1
        return any(n >= 2 for n in counts.values())

    def destination(self, color: str, index: int, die: int) -> int | None:
        """New progress for this token with this roll, or None if not allowed."""
        p = self.tokens[color][index]
        if p == HOME:
            return None
        if p == YARD:
            return 0 if die == 6 else None
        target = p + die
        if target > HOME:              # exact number needed to finish
            return None
        if self.blockades:
            for step in range(p + 1, min(target, LAST_TRACK) + 1):
                if self._blocked(color, square_of(color, step)):
                    return None
        return target

    def legal_moves(self) -> list[int]:
        if self.phase != "move":
            return []
        color = self.mover()
        return [i for i in range(TOKENS) if self.destination(color, i, self.dice) is not None]

    # ---------- actions ----------
    def roll(self, value: int) -> list[dict]:
        if self.phase != "roll":
            raise IllegalMove("It is not time to roll.")
        if value not in range(1, 7):
            raise ValueError("die must be 1-6")
        self.dice = value
        self.sixes = self.sixes + 1 if value == 6 else 0
        events = [{"type": "roll", "color": self.turn, "value": value}]
        if self.sixes == 3:
            events.append({"type": "forfeit", "color": self.turn})
            self._next_turn()
            return events
        self.phase = "move"
        if not self.legal_moves():
            events.append({"type": "nomove", "color": self.turn, "value": value})
            if value == 6:
                self.phase = "roll"
            else:
                self._next_turn()
        return events

    def move(self, index: int) -> list[dict]:
        if self.phase != "move":
            raise IllegalMove("Roll the dice first.")
        if index not in self.legal_moves():
            raise IllegalMove("That token cannot move.")
        color = self.mover()
        start = self.tokens[color][index]
        target = self.destination(color, index, self.dice)
        self.tokens[color][index] = target
        events = [{"type": "move", "color": color, "token": index, "from": start, "to": target}]

        captured = False
        square = square_of(color, target)
        if square is not None and square not in SAFE_SQUARES:
            for victim, i in self.occupants(square):
                if self._allied(victim, color):
                    continue
                events.append({
                    "type": "capture", "color": victim, "token": i,
                    "from": self.tokens[victim][i], "by": color,
                })
                self.tokens[victim][i] = YARD
                captured = True

        reached_home = target == HOME
        if reached_home:
            events.append({"type": "home", "color": color, "token": index})
            if self.is_done(color):
                events += self._color_finished(color)
        if self.phase == "over":
            return events

        extra = self.dice == 6 or (self.bonus_rolls and (captured or reached_home))
        if extra and self.turn not in self.ranking:
            self.phase = "roll"
            events.append({"type": "again", "color": self.turn})
        else:
            self._next_turn()
        return events

    def _color_finished(self, color: str) -> list[dict]:
        events = [{"type": "finished", "color": color}]
        if self.team_mode:
            if self.is_done(PARTNER[color]):
                self.winners = [c for c in self.colors if c in (color, PARTNER[color])]
                self.phase = "over"
                events.append({"type": "win", "colors": self.winners})
            return events
        self.ranking.append(color)
        if len(self.ranking) == 1:
            self.winners = [color]
            events.append({"type": "win", "colors": [color]})
        remaining = [c for c in self.colors if c not in self.ranking]
        if len(remaining) == 1:
            self.ranking.append(remaining[0])
            self.phase = "over"
        return events

    def _next_turn(self) -> None:
        i = self.colors.index(self.turn)
        for step in range(1, len(self.colors) + 1):
            candidate = self.colors[(i + step) % len(self.colors)]
            if candidate not in self.ranking:
                self.turn = candidate
                break
        self.phase = "roll"
        self.sixes = 0

    def to_dict(self) -> dict:
        return {
            "colors": self.colors,
            "tokens": self.tokens,
            "turn": self.turn,
            "mover": self.mover(),
            "phase": self.phase,
            "dice": self.dice,
            "legal": self.legal_moves(),
            "ranking": self.ranking,
            "winners": self.winners,
            "teamMode": self.team_mode,
        }
