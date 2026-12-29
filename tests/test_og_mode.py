"""OG Mode: climbable blocks, moving two tokens together, pair-only captures."""
import random

import pytest

from app.engine import COLORS, HOME, SAFE_SQUARES, YARD, Game, IllegalMove, square_of


def game(colors=("red", "blue"), **kw):
    return Game(colors, og=True, **kw)


def place(g, color, *positions):
    g.tokens[color] = list(positions) + [YARD] * (4 - len(positions))


def at(color, square):
    return next(p for p in range(51) if square_of(color, p) == square)


def turn(g, color, die):
    g.turn, g.phase, g.sixes = color, "roll", 0
    return g.roll(die)


def types(events):
    return [e["type"] for e in events]


RED_BLOCK = 5          # an ordinary (non-safe) square


def blocked_setup(distance=2):
    """Red block on square 5, one blue token `distance` squares behind it."""
    g = game()
    place(g, "red", RED_BLOCK, RED_BLOCK)
    place(g, "blue", at("blue", (RED_BLOCK - distance) % 52), at("blue", 30))
    return g


@pytest.mark.parametrize("die", [3, 4, 5, 6])
def test_cannot_jump_over_a_block(die):
    g = blocked_setup(2)
    turn(g, "blue", die)
    assert g.phase != "move" or 0 not in g.legal_moves()


def test_exact_roll_climbs_without_capturing_then_passes_next_turn():
    g = blocked_setup(2)
    turn(g, "blue", 2)
    events = g.move(0) if g.phase == "move" else []
    assert "capture" not in types(events)
    assert square_of("blue", g.tokens["blue"][0]) == RED_BLOCK
    assert g.tokens["red"][:2] == [RED_BLOCK, RED_BLOCK]
    turn(g, "blue", 3)
    assert 0 in g.legal_moves()
    g.move(0)
    assert square_of("blue", g.tokens["blue"][0]) == RED_BLOCK + 3


def test_smaller_roll_may_move_up_behind_the_block():
    g = blocked_setup(2)
    turn(g, "blue", 1)
    assert 0 in g.legal_moves()


def test_block_that_moves_on_must_be_climbed_again():
    g = blocked_setup(2)
    turn(g, "blue", 2)
    g.move(0)
    turn(g, "red", 2)
    g.move(0, pair=True)                      # both red tokens one square on
    assert g.tokens["red"][:2] == [RED_BLOCK + 1] * 2
    turn(g, "blue", 3)
    assert 0 not in g.legal_moves()           # can't jump it
    turn(g, "blue", 1)
    assert 0 in g.legal_moves()               # can climb it again


@pytest.mark.parametrize("die", [2, 4, 6])
def test_even_roll_offers_pair_and_solo(die):
    g = game()
    place(g, "red", 2, 2, 20)
    turn(g, "red", die)
    assert g.legal_pairs() == [0, 1]
    assert set(g.legal_moves()) >= {0, 1, 2}
    g.move(0, pair=True)
    assert g.tokens["red"][:3] == [2 + die // 2, 2 + die // 2, 20]


def test_solo_move_from_a_pair_uses_the_whole_roll():
    g = game()
    place(g, "red", 2, 2)
    turn(g, "red", 4)
    g.move(0)
    assert g.tokens["red"][:2] == [6, 2]


@pytest.mark.parametrize("die", [1, 3, 5])
def test_odd_roll_has_no_pair_move(die):
    g = game()
    place(g, "red", 2, 2)
    turn(g, "red", die)
    assert g.legal_pairs() == []
    with pytest.raises(IllegalMove):
        g.move(0, pair=True)


def test_single_token_cannot_capture_a_pair():
    g = blocked_setup(4)
    turn(g, "blue", 4)
    assert "capture" not in types(g.move(0))


def test_pair_captures_pair():
    g = game()
    place(g, "red", RED_BLOCK, RED_BLOCK)
    blue = at("blue", RED_BLOCK - 2)
    place(g, "blue", blue, blue, at("blue", 30))
    turn(g, "blue", 4)                        # both move two squares together
    events = g.move(0, pair=True)
    assert types(events).count("capture") == 2
    assert g.tokens["red"] == [YARD] * 4


def test_second_token_arriving_captures_the_pair():
    g = blocked_setup(2)
    g.tokens["blue"][1] = at("blue", RED_BLOCK - 3)
    turn(g, "blue", 2)
    g.move(0)
    turn(g, "blue", 3)
    events = g.move(1)
    assert types(events).count("capture") == 2
    assert g.tokens["red"] == [YARD] * 4


def test_lone_token_is_still_captured_normally():
    g = game()
    place(g, "red", RED_BLOCK)
    place(g, "blue", at("blue", RED_BLOCK - 3), at("blue", 30))
    turn(g, "blue", 3)
    assert "capture" in types(g.move(0))


@pytest.mark.parametrize("square", sorted(SAFE_SQUARES - {0}))
def test_no_block_on_safe_squares(square):
    g = game(("red", "green"))
    pair = at("green", square)
    place(g, "green", pair, pair)
    place(g, "red", at("red", (square - 1) % 52), 40)
    turn(g, "red", 4)
    assert 0 in g.legal_moves()


def test_pair_cannot_jump_another_block():
    g = game()
    place(g, "red", 2, 2, 30)
    blue = at("blue", 4)
    place(g, "blue", blue, blue)
    turn(g, "red", 6)                         # together: three squares, over square 4
    assert g.legal_pairs() == []
    turn(g, "red", 4)                         # together: exactly onto square 4
    events = g.move(0, pair=True)
    assert types(events).count("capture") == 2


def test_partners_do_not_block_each_other():
    g = game(COLORS, team_mode=True)
    place(g, "red", 2, 30)
    yellow = at("yellow", 5)
    place(g, "yellow", yellow, yellow)
    turn(g, "red", 5)
    assert 0 in g.legal_moves()


def test_classic_mode_is_unchanged():
    g = Game(("red", "blue"))
    place(g, "red", 2, 2)
    turn(g, "red", 4)
    assert g.legal_pairs() == []


@pytest.mark.parametrize("seed", range(400))
def test_random_og_games_always_finish(seed):
    rng = random.Random(seed)
    team = seed % 4 == 3
    n = 4 if team else 2 + seed % 3
    g = game(rng.sample(COLORS, n), team_mode=team, bonus_rolls=bool(seed % 2))
    for _ in range(30000):
        if g.phase == "over":
            break
        if g.phase == "roll":
            g.roll(rng.randint(1, 6))
        else:
            g.move(*rng.choice(g.options()))
        assert all(YARD <= p <= HOME for t in g.tokens.values() for p in t)
        for square in set(range(52)) - SAFE_SQUARES:
            colours = [c for c, _ in g.occupants(square)]
            pairs = {c for c in colours if colours.count(c) >= 2}
            assert len(pairs) <= 1 or (team and len(pairs) == 2)
    assert g.phase == "over" and g.winners
