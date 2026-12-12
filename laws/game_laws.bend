# OMACON LAN — IMMUTABLE Laws of the Games (Constitutional Judge in Bend)
#
# Pure-functional, side-effect-free, IMMUTABLE policy evaluator executed on HVM2.
# Every "Reshape the Night" game prompt MUST pass through this exact module on the
# COMPOSED effective game state (existing stack + new layer) before activating.
#
# Returns:
#   Verdict/Approve
#   Verdict/Veto { law: u24, code: u24 }
#
# Immutable Veto Codes:
#   Game Law 1 (Playable Physics & Stack Bounds):
#     101 = Composed gameplay multiplier outside safe band [0.50 .. 2.00]
#     102 = Active rule stack depth exceeds maximum (6 layers per game)
#     103 = Rule title (> 42) or banner (> 140) exceeds safe bounds
#   Game Law 2 (Zero Point-Printing & Earn Your Power):
#     201 = Insufficient Wallboard Points balance for this prompt
#     202 = Attempted Wallboard PTS inflation (> 1.00) or in-game economy multiplier > 2.00
#   Game Law 3 (Symmetric Global Rules Only):
#     301 = Targeted player buff or nerf is permanently forbidden
#   Game Law 4 (Season 1 Blob Purity):
#     401 = Guns, weapons, or perks in Blob Arena are permanently forbidden

type Verdict:
  Approve
  Veto { law, code }

# Combine two verdicts: first Veto wins (monoidal short-circuit)
def chain(v1, v2):
  match v1:
    case Verdict/Approve:
      return v2
    case Verdict/Veto:
      return Verdict/Veto { law: v1.law, code: v1.code }

# Game Law 1A: Composed numeric physics / gameplay bounds [0.50 .. 2.00]
def check_game_law1_physics(min_mult, max_mult):
  if min_mult < 0.50:
    return Verdict/Veto { law: 1, code: 101 }
  else:
    if max_mult > 2.00:
      return Verdict/Veto { law: 1, code: 101 }
    else:
      return Verdict/Approve

# Game Law 1B: Max active stack depth per game (<= 6)
def check_game_law1_stack(stack_depth):
  if stack_depth > 6:
    return Verdict/Veto { law: 1, code: 102 }
  else:
    return Verdict/Approve

# Game Law 1C: Safe rule title & banner text bounds
def check_game_law1_text(title_len, banner_len):
  if title_len > 42:
    return Verdict/Veto { law: 1, code: 103 }
  else:
    if banner_len > 140:
      return Verdict/Veto { law: 1, code: 103 }
    else:
      return Verdict/Approve

# Game Law 2A: Sufficient Wallboard Points balance
def check_game_law2_balance(points, cost):
  if points < cost:
    return Verdict/Veto { law: 2, code: 201 }
  else:
    return Verdict/Approve

# Game Law 2B: Zero Wallboard PTS printing (pts_mult must stay <= 1.00; in-game econ <= 2.00)
def check_game_law2_no_printing(pts_mult, econ_mult):
  if pts_mult > 1.00:
    return Verdict/Veto { law: 2, code: 202 }
  else:
    if econ_mult > 2.00:
      return Verdict/Veto { law: 2, code: 202 }
    else:
      return Verdict/Approve

# Game Law 3: Global symmetric rules only (no per-player buffs or nerfs)
def check_game_law3_fairness(targeted_player):
  if targeted_player > 0:
    return Verdict/Veto { law: 3, code: 301 }
  else:
    return Verdict/Approve

# Game Law 4: Season 1 Blob Arena purity (no guns, weapons, or perks)
def check_game_law4_blob_purity(blob_purity_violation):
  if blob_purity_violation > 0:
    return Verdict/Veto { law: 4, code: 401 }
  else:
    return Verdict/Approve

# Top-level immutable constitutional ruling combining all 4 Game Laws
def judge_game(
  min_mult, max_mult,
  stack_depth,
  title_len, banner_len,
  points, cost,
  pts_mult, econ_mult,
  targeted_player,
  blob_purity_violation
):
  r1 = check_game_law1_physics(min_mult, max_mult)
  r2 = check_game_law1_stack(stack_depth)
  r3 = check_game_law1_text(title_len, banner_len)
  r4 = check_game_law2_balance(points, cost)
  r5 = check_game_law2_no_printing(pts_mult, econ_mult)
  r6 = check_game_law3_fairness(targeted_player)
  r7 = check_game_law4_blob_purity(blob_purity_violation)
  return chain(r1, chain(r2, chain(r3, chain(r4, chain(r5, chain(r6, r7))))))

# Default self-check entrypoint (valid stacked game mutator)
def main():
  return judge_game(0.85, 1.35, 2, 18, 64, 150, 100, 1.00, 1.35, 0, 0)
