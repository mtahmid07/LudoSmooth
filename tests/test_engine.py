import random

import pytest

from app.engine import COLORS, HOME, SAFE_SQUARES, YARD, Game, IllegalMove, square_of


def game(colors=("red", "green", "yellow", "blue"), **kw):
    return Game(colors, **kw)


def place(g, color, *positions):
    g.tokens[color] = list(positions) + [YARD] * (4 - len(positions))


def progress_for(color, square):
    return next(p for p in range(51) if square_of(color, p) == square)


def types(events):
    return [e["type"] for e in events]


# ---------- leaving the yard ----------
@pytest.mark.parametrize("value", [1, 2, 3, 4, 5])
def test_cannot_leave_yard_without_six(value):
    g = game()
    events = g.roll(value)
    assert "nomove" in types(events)
    assert g.turn == "green" and g.phase == "roll"


def test_six_brings_token_out_and_rolls_again():
    g = game()
    g.roll(6)
    assert g.legal_moves() == [0, 1, 2, 3]
    g.move(0)
    assert g.tokens["red"][0] == 0
    assert g.turn == "red" and g.phase == "roll"


def test_turn_passes_after_normal_move():
    g = game()
    place(g, "red", 3)
    g.roll(4)
    g.move(0)
    assert g.tokens["red"][0] == 7 and g.turn == "green"


def test_turn_order_is_clockwise_and_skips_absent_colours():
    g = game(("yellow", "red"))
    assert g.colors == ["red", "yellow"]
    g.roll(2)
    assert g.turn == "yellow"
    g.roll(2)
    assert g.turn == "red"


# ---------- sixes ----------
def test_third_consecutive_six_is_forfeited():
    g = game()
    g.roll(6)
    g.move(0)
    g.roll(6)
    g.move(0)
    before = list(g.tokens["red"])
    events = g.roll(6)
    assert "forfeit" in types(events)
    assert g.tokens["red"] == before and g.turn == "green"


def test_six_counter_resets_on_other_number():
    g = game()
    place(g, "red", 10)
    g.roll(6); g.move(0)
    g.roll(6); g.move(0)
    g.roll(2); g.move(0)
    assert g.turn == "green" and g.sixes == 0


def test_six_with_no_legal_move_still_rolls_again():
    g = game()
    place(g, "red", 53, HOME, HOME, HOME)
    g.roll(6)
    assert g.turn == "red" and g.phase == "roll"


# ---------- captures and safe squares ----------
@pytest.mark.parametrize("victim", ["green", "yellow", "blue"])
def test_capture_sends_token_to_yard_and_gives_bonus(victim):
    g = game()
    place(g, "red", 2)
    place(g, victim, progress_for(victim, 5))
    g.roll(3)
    events = g.move(0)
    assert "capture" in types(events)
    assert g.tokens[victim][0] == YARD
    assert g.turn == "red" and g.phase == "roll"


def test_no_capture_bonus_when_disabled():
    g = game(bonus_rolls=False)
    place(g, "red", 2)
    place(g, "green", progress_for("green", 5))
    g.roll(3)
    g.move(0)
    assert g.tokens["green"][0] == YARD and g.turn == "green"


@pytest.mark.parametrize("square", sorted(SAFE_SQUARES))
def test_no_capture_on_safe_squares(square):
    mover = "red" if square != 0 else "blue"
    victim = "green"
    g = game()
    g.turn = mover
    place(g, mover, progress_for(mover, (square - 2) % 52))
    place(g, victim, progress_for(victim, square))
    g.roll(2)
    events = g.move(0)
    assert "capture" not in types(events)
    assert square_of(victim, g.tokens[victim][0]) == square


def test_passing_over_an_opponent_does_not_capture():
    g = game()
    place(g, "red", 2)
    place(g, "green", progress_for("green", 4))
    g.roll(5)
    g.move(0)
    assert g.tokens["green"][0] != YARD


def test_without_blockades_landing_on_a_pair_captures_both():
    g = game(blockades=False)
    place(g, "red", 2)
    gp = progress_for("green", 5)
    place(g, "green", gp, gp)
    g.roll(3)
    g.move(0)
    assert g.tokens["green"] == [YARD] * 4


# ---------- blockades ----------
def test_blockade_stops_passing_and_landing():
    g = game()
    place(g, "red", 2, 20)
    gp = progress_for("green", 5)
    place(g, "green", gp, gp)
    g.roll(3)
    assert g.legal_moves() == [1]
    g2 = game()
    place(g2, "red", 2, 20)
    place(g2, "green", gp, gp)
    g2.roll(5)
    assert g2.legal_moves() == [1]
    with pytest.raises(IllegalMove):
        g2.move(0)


def test_own_blockade_does_not_stop_you():
    g = game()
    place(g, "red", 2, 5, 5)
    g.roll(5)
    assert 0 in g.legal_moves()


def test_two_different_colours_are_not_a_blockade():
    g = game()
    place(g, "red", 2)
    place(g, "green", progress_for("green", 8))
    place(g, "blue", progress_for("blue", 8))
    g.roll(6)
    assert 0 in g.legal_moves()


def test_entering_from_yard_is_never_blocked():
    g = game()
    gp = progress_for("green", 0)
    place(g, "green", gp, gp)
    g.roll(6)
    assert g.legal_moves() == [0, 1, 2, 3]
    g.move(0)
    assert g.tokens["green"][:2] == [gp, gp]


# ---------- home column and finishing ----------
def test_home_column_is_private_and_turn_off_is_correct():
    g = game()
    place(g, "red", 49)
    g.roll(4)
    g.move(0)
    assert g.tokens["red"][0] == 53
    assert square_of("red", 53) is None


def test_exact_roll_needed_to_finish():
    g = game()
    place(g, "red", 53)
    g.roll(4)                      # would overshoot
    assert g.turn == "green"
    g.turn = "red"
    g.roll(3)
    events = g.move(0)
    assert g.tokens["red"][0] == HOME
    assert "home" in types(events) and g.turn == "red"   # bonus roll


def test_first_finisher_wins_and_others_play_for_places():
    g = game(("red", "green", "yellow"))
    place(g, "red", HOME, HOME, HOME, 55)
    g.roll(1)
    events = g.move(3)
    assert {"type": "win", "colors": ["red"]} in events
    assert g.winners == ["red"] and g.phase == "roll" and g.turn == "green"
    g.roll(1)
    g.roll(1)
    assert g.turn == "green"       # red is skipped
    place(g, "green", HOME, HOME, HOME, 55)
    g.roll(1)
    g.move(3)
    assert g.phase == "over" and g.ranking == ["red", "green", "yellow"]


def test_two_player_game_ends_at_first_finisher():
    g = game(("red", "yellow"))
    place(g, "red", HOME, HOME, HOME, 55)
    g.roll(1)
    g.move(3)
    assert g.phase == "over" and g.winners == ["red"]
    with pytest.raises(IllegalMove):
        g.roll(3)


# ---------- team mode ----------
def test_partners_do_not_capture_or_block_each_other():
    g = game(team_mode=True)
    place(g, "red", 2)
    yp = progress_for("yellow", 5)
    place(g, "yellow", yp, yp)
    g.roll(3)
    events = g.move(0)
    assert "capture" not in types(events)
    assert g.tokens["yellow"][:2] == [yp, yp]


def test_finished_player_moves_partner_tokens():
    g = game(team_mode=True)
    place(g, "red", HOME, HOME, HOME, HOME)
    place(g, "yellow", 4)
    assert g.mover() == "yellow"
    g.roll(2)
    g.move(0)
    assert g.tokens["yellow"][0] == 6


def test_team_wins_only_when_both_colours_finish():
    g = game(team_mode=True)
    place(g, "red", HOME, HOME, HOME, 55)
    g.roll(1)
    events = g.move(3)
    assert "win" not in types(events) and g.phase == "roll"
    place(g, "yellow", HOME, HOME, HOME, 55)
    g.roll(1)                       # red (finished) moves yellow
    events = g.move(3)
    assert {"type": "win", "colors": ["red", "yellow"]} in events
    assert g.phase == "over"


def test_invalid_setups_and_actions():
    with pytest.raises(ValueError):
        Game(["red"])
    with pytest.raises(ValueError):
        Game(["red", "red"])
    with pytest.raises(ValueError):
        Game(["red", "green", "yellow"], team_mode=True)
    g = game()
    with pytest.raises(IllegalMove):
        g.move(0)
    g.roll(6)
    with pytest.raises(IllegalMove):
        g.roll(6)


# ---------- thousands of random complete games ----------
@pytest.mark.parametrize("seed", range(300))
def test_random_games_always_finish_and_keep_invariants(seed):
    rng = random.Random(seed)
    team = seed % 4 == 3
    n = 4 if team else 2 + seed % 3
    g = Game(rng.sample(COLORS, n), team_mode=team,
             blockades=bool(seed % 2), bonus_rolls=bool((seed // 2) % 2))
    for _ in range(20000):
        if g.phase == "over":
            break
        if g.phase == "roll":
            g.roll(rng.randint(1, 6))
        else:
            g.move(rng.choice(g.legal_moves()))
        assert all(YARD <= p <= HOME for t in g.tokens.values() for p in t)
        for square in range(52):
            if square not in SAFE_SQUARES:
                owners = {c for c, _ in g.occupants(square)}
                assert len(owners) <= 1 or (team and len(owners) == 2)
    assert g.phase == "over" and g.winners
