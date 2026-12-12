# OMACON LAN — IMMUTABLE Laws of the Wallboard (Constitutional Judge in Bend)
#
# Pure-functional, side-effect-free, IMMUTABLE policy evaluator executed on HVM2.
# Every LLM Wallboard prompt MUST pass through this exact module before touching the TV.
# None of these laws can be toggled, weakened, or repealed at runtime.
#
# Returns:
#   Verdict/Approve
#   Verdict/Veto { law: u24, code: u24 }
#
# Immutable Veto Codes:
#   Law 1 (Keep the Board Readable):
#     101 = Forbidden CSS directive (display:none, url(), javascript:, position:fixed, etc.)
#     102 = Text/Background luminance contrast too low (unreadable on TV)
#     103 = Accent/Background luminance contrast too low (invisible UI borders)
#     104 = Headline, banner, or spotlight length exceeds safe TV bounds
#   Law 2 (Earn Your Power):
#     201 = Insufficient Wallboard Points for this mutation
#   Law 3 (Strict No-Raw-CSS):
#     301 = Raw customCss overrides are permanently forbidden
#   Law 4 (Preserve OMACON LAN Identity):
#     401 = Modifying the "OMACON LAN" title or header bar is permanently forbidden

type Verdict:
  Approve
  Veto { law, code }

# Relative luminance (0.0 .. 1.0) from normalized RGB channels (f24)
def luminance(r, g, b):
  return (0.2126 * r) + (0.7152 * g) + (0.0722 * b)

def abs_diff(a, b):
  if a > b:
    return a - b
  else:
    return b - a

# Combine two verdicts: first Veto wins (monoidal short-circuit)
def chain(v1, v2):
  match v1:
    case Verdict/Approve:
      return v2
    case Verdict/Veto:
      return Verdict/Veto { law: v1.law, code: v1.code }

# Law 1A: Permanently forbid dangerous or board-hiding CSS directives
def check_law1_css(forbidden_css):
  if forbidden_css > 0:
    return Verdict/Veto { law: 1, code: 101 }
  else:
    return Verdict/Approve

# Law 1B: Permanently enforce high-contrast TV readability via RGB luminance
def check_law1_contrast(bg_r, bg_g, bg_b, tx_r, tx_g, tx_b, ac_r, ac_g, ac_b):
  bg_l = luminance(bg_r, bg_g, bg_b)
  tx_l = luminance(tx_r, tx_g, tx_b)
  ac_l = luminance(ac_r, ac_g, ac_b)
  if abs_diff(tx_l, bg_l) < 0.28:
    return Verdict/Veto { law: 1, code: 102 }
  else:
    if abs_diff(ac_l, bg_l) < 0.16:
      return Verdict/Veto { law: 1, code: 103 }
    else:
      return Verdict/Approve

# Law 1C: Permanently enforce safe TV text length bounds
def check_law1_bounds(headline_len, banner_len, spot_len):
  if headline_len > 28:
    return Verdict/Veto { law: 1, code: 104 }
  else:
    if banner_len > 140:
      return Verdict/Veto { law: 1, code: 104 }
    else:
      if spot_len > 100:
        return Verdict/Veto { law: 1, code: 104 }
      else:
        return Verdict/Approve

# Law 2: Permanently enforce Wallboard Points balance >= mutation cost
def check_law2_economy(points, cost):
  if points < cost:
    return Verdict/Veto { law: 2, code: 201 }
  else:
    return Verdict/Approve

# Law 3: Permanently forbid arbitrary raw customCss injection
def check_law3_no_raw_css(has_raw_css):
  if has_raw_css > 0:
    return Verdict/Veto { law: 3, code: 301 }
  else:
    return Verdict/Approve

# Law 4: Permanently lock the "OMACON LAN" title and header bar
def check_law4_identity(modifies_identity):
  if modifies_identity > 0:
    return Verdict/Veto { law: 4, code: 401 }
  else:
    return Verdict/Approve

# Top-level immutable constitutional ruling combining all 4 Laws
def judge(
  forbidden_css,
  bg_r, bg_g, bg_b,
  tx_r, tx_g, tx_b,
  ac_r, ac_g, ac_b,
  headline_len, banner_len, spot_len,
  points, cost,
  has_raw_css,
  modifies_identity
):
  r1 = check_law1_css(forbidden_css)
  r2 = check_law1_contrast(bg_r, bg_g, bg_b, tx_r, tx_g, tx_b, ac_r, ac_g, ac_b)
  r3 = check_law1_bounds(headline_len, banner_len, spot_len)
  r4 = check_law2_economy(points, cost)
  r5 = check_law3_no_raw_css(has_raw_css)
  r6 = check_law4_identity(modifies_identity)
  return chain(r1, chain(r2, chain(r3, chain(r4, chain(r5, r6)))))

# Default self-check entrypoint (valid high-contrast Synthwave mutation preserving OMACON LAN)
def main():
  return judge(0, 0.08, 0.02, 0.17, 0.98, 0.92, 1.0, 0.15, 0.91, 1.0, 0, 42, 24, 100, 75, 0, 0)
